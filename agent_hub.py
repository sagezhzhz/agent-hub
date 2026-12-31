#!/usr/bin/env python3
"""Agent Hub: one local page listing AI agent conversations from your desktop apps.

Reads each app's local data read-only, serves a dashboard on 127.0.0.1,
and jumps back into the right app via its URL scheme when a card is clicked.
It writes agent_hub_state.json next to this script, which remembers which
finished conversations you have already looked at, agent_hub_cat/ with your cat
if you change it, and caches each app's icon as a PNG in ~/Library/Caches/agent-hub.
Python 3.8+ standard library only.

    python3 agent_hub.py            start and open the browser
    python3 agent_hub.py --check    report what was found for each app, then exit
    python3 agent_hub.py --demo     show made-up conversations instead of your apps
    python3 agent_hub.py --no-open  don't open the browser
    python3 agent_hub.py --no-island  don't show the notch island (agent_hub_island.swift)

To support another app, write a reader that returns session dicts (see
CONTRIBUTING.md) and add an entry to APPS at the bottom of the readers.
"""

import atexit
import sys

if sys.version_info < (3, 8):
    sys.exit("Agent Hub needs Python 3.8 or newer (found %d.%d)." % sys.version_info[:2])

import base64
import glob
import json
import os
import platform
import plistlib
import re
import sqlite3
import struct
import subprocess
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import agent_hub_pet

HOST = "127.0.0.1"
DEFAULT_PORT = int(os.environ.get("AGENT_HUB_PORT", "47321"))
PORT = DEFAULT_PORT  # the port actually bound, set in main()
DESKTOP = False  # set by desktop/server_entry.py
HOME = Path.home()
APP_SUPPORT = HOME / "Library" / "Application Support"
PAGE = Path(__file__).with_name("agent_hub.html")
DATA_DIR = Path(os.environ["AGENT_HUB_DATA_DIR"]) if os.environ.get("AGENT_HUB_DATA_DIR") else Path(__file__).parent
STATE_FILE = DATA_DIR / "agent_hub_state.json"
PET_DIR = DATA_DIR / "agent_hub_cat"
MEOWS = sorted(Path(__file__).with_name("agent_hub_sounds").glob("meow-*.m4a"))
ICON_CACHE = HOME / "Library" / "Caches" / "agent-hub"
ISLAND_SRC = Path(__file__).with_name("agent_hub_island.swift")
ISLAND_BIN = ICON_CACHE / "agent-hub-island"

LIMIT_PER_APP = 80
RUNNING_STALE_SEC = 30 * 60   # a "started" turn older than this is treated as stale, not running
FIRST_RUN_LOOKBACK_SEC = 6 * 3600  # on first launch, only the last few hours count as "unseen"

DEMO = "--demo" in sys.argv


class FormatError(Exception):
    """The app's data is there but not in a shape this version understands."""


class SignedOut(Exception):
    """The app is installed but no account is signed in, so it has no conversations to read."""


def now_ms():
    return int(time.time() * 1000)


# ---------------------------------------------------------------- seen state

class SeenState:
    """Which finished conversations the user has opened from the hub."""

    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            data = {}
        self.baseline = data.get("baselineAt") or now_ms() - FIRST_RUN_LOOKBACK_SEC * 1000
        self.seen = data.get("seen") or {}
        # "Current projects": folder path -> {"name", "app"}
        self.pinned = data.get("pinned") if isinstance(data.get("pinned"), dict) else {}
        if "baselineAt" not in data and not DEMO:
            self._save()

    def seen_at(self, app, sid):
        return max(self.seen.get(f"{app}:{sid}", 0), self.baseline)

    def mark(self, app, sid):
        with self.lock:
            self.seen[f"{app}:{sid}"] = now_ms()
            self._save()

    def pin(self, folder, entry):
        with self.lock:
            if entry is None:
                self.pinned.pop(folder, None)
            else:
                self.pinned[folder] = entry
            self._save()

    def _save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"baselineAt": self.baseline, "seen": self.seen, "pinned": self.pinned},
                                      ensure_ascii=False))
            tmp.replace(self.path)
        except OSError:
            pass  # a read-only checkout still works; "viewed" just isn't remembered


STATE = SeenState(STATE_FILE)


# ---------------------------------------------------------------- the cat

class Pet:
    """Which cat acts out the statuses: a built-in coat, one made from the user's pictures, or none."""

    MODES = ("off", "builtin", "custom")

    def __init__(self, folder):
        self.folder = folder  # None keeps everything in memory (demo)
        self.lock = threading.Lock()
        self.mode, self.coat, self.rev, self.recipe = "builtin", "orange", 0, None
        self.custom = {}  # status -> {"png": bytes, "frames": n, "fps": n}
        self.sound = True  # meow when a conversation needs you
        if folder:
            self._load()

    def _load(self):
        try:
            data = json.loads((self.folder / "pet.json").read_text())
            custom = {st: self.check_strip((self.folder / f"{st}.png").read_bytes(), v["frames"], v["fps"])
                      for st, v in (data.get("custom") or {}).items() if st in agent_hub_pet.STATUSES}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return  # nothing saved yet, or damaged: the built-in cat
        if len(custom) == len(agent_hub_pet.STATUSES):
            self.custom = custom
        if data.get("coat") in agent_hub_pet.COATS:
            self.coat = data["coat"]
        if data.get("mode") in self.MODES and (data["mode"] != "custom" or self.custom):
            self.mode = data["mode"]
        self.sound = data.get("sound") is not False
        self.rev, self.recipe = data.get("rev") or 0, agent_hub_pet.upgrade(data.get("recipe"))

    @staticmethod
    def check_strip(png, frames, fps):
        """A strip is a PNG of `frames` square frames in a row; anything else is a ValueError."""
        if not png.startswith(b"\x89PNG\r\n\x1a\n") or len(png) < 33:
            raise ValueError("not a PNG")
        width, height = struct.unpack(">II", png[16:24])
        if type(frames) is not int or not 1 <= frames <= 96 or not 8 <= height <= 256 or width != height * frames:
            raise ValueError("bad strip size")
        if type(fps) not in (int, float) or not 0.5 <= fps <= 20:
            raise ValueError("bad speed")
        return {"png": png, "frames": frames, "fps": fps}

    def save(self, body):
        """Apply {"mode", "coat", "custom", "recipe", "sound"} from the page; ValueError if any of it is wrong."""
        mode, coat, custom, recipe = body.get("mode"), body.get("coat", self.coat), body.get("custom"), body.get("recipe")
        sound = body.get("sound", self.sound)
        if mode not in self.MODES or coat not in agent_hub_pet.COATS:
            raise ValueError("bad cat")
        if type(sound) is not bool:
            raise ValueError("bad sound")
        if recipe is not None and not agent_hub_pet.is_coat(recipe):
            raise ValueError("bad colours")
        strips = None
        if custom is not None:
            try:
                strips = {st: self.check_strip(base64.b64decode(custom[st]["png"], validate=True), custom[st]["frames"], custom[st]["fps"])
                          for st in agent_hub_pet.STATUSES}
            except (KeyError, TypeError) as e:
                raise ValueError("incomplete cat") from e
        if mode == "custom" and not (strips or self.custom):
            raise ValueError("no custom cat yet")
        with self.lock:
            if strips:
                self.custom, self.recipe = strips, recipe
            self.mode, self.coat, self.sound, self.rev = mode, coat, sound, now_ms()
            if self.folder:
                self._write(strips)

    def _write(self, strips):
        self.folder.mkdir(parents=True, exist_ok=True)
        files = {f"{st}.png": s["png"] for st, s in (strips or {}).items()}
        files["pet.json"] = json.dumps({
            "mode": self.mode, "coat": self.coat, "rev": self.rev, "recipe": self.recipe, "sound": self.sound,
            "custom": {st: {"frames": s["frames"], "fps": s["fps"]} for st, s in self.custom.items()}}).encode()
        for name, content in files.items():
            tmp = self.folder / (name + ".tmp")
            tmp.write_bytes(content)
            tmp.replace(self.folder / name)

    def strip(self, status):
        if self.mode == "custom":
            return self.custom[status]["png"]
        return agent_hub_pet.strip(status, agent_hub_pet.COATS[self.coat])

    def meta(self):
        """What the page and the island need to play the current cat; rev changes whenever the cat does."""
        source = self.custom if self.mode == "custom" else agent_hub_pet.meta()
        return {"mode": self.mode, "rev": self.rev, "meows": len(MEOWS) if self.sound and self.mode != "off" else 0,
                "states": {st: {"frames": source[st]["frames"], "fps": source[st]["fps"]} for st in agent_hub_pet.STATUSES}}

    def editor(self):
        """Everything the cat dialog needs."""
        return {**self.meta(), "coat": self.coat, "coats": agent_hub_pet.COATS, "drawn": agent_hub_pet.meta(), "recipe": self.recipe,
                "sound": self.sound, "sounds": len(MEOWS),
                "custom": {st: {"png": base64.b64encode(s["png"]).decode(), "frames": s["frames"], "fps": s["fps"]}
                           for st, s in self.custom.items()} or None}


PET = Pet(None if DEMO else PET_DIR)


def read_photo(data):
    """Decode a picture with the island helper: its frames as one PNG, cut out from the background when
    macOS can (14+), and where the cat's head is. Nothing leaves the Mac. None if it can't be read."""
    binary = island_binary()
    if not binary:
        return None
    with tempfile.TemporaryDirectory() as folder:
        source, out = Path(folder) / "in", Path(folder) / "out.png"
        source.write_bytes(data)
        try:
            done = subprocess.run([str(binary), "--read-photo", str(source), str(out)], capture_output=True, timeout=60)
            if done.returncode != 0:
                return None
            return {**json.loads(done.stdout), "png": base64.b64encode(out.read_bytes()).decode()}
        except (OSError, ValueError, subprocess.SubprocessError):
            return None


def finish(status, updated_at, seen_after, app, sid):
    """Turn an idle conversation into "unseen" when it changed after you last looked."""
    if status == "idle" and updated_at > max(seen_after, STATE.seen_at(app, sid)):
        return "unseen"
    return status


# ---------------------------------------------------------------- shared helpers

def open_db(path):
    """Open an app's SQLite file without ever writing to it.

    Some apps hold their database in a way that makes a plain read-only open fail;
    immutable=1 still reads it (possibly a moment out of date).
    """
    for mode in ("mode=ro", "immutable=1"):
        try:
            con = sqlite3.connect(f"file:{path}?{mode}", uri=True, timeout=2)
            con.execute("select 1 from sqlite_master limit 1")
            return con
        except sqlite3.Error:
            continue
    raise FormatError(f"can't open {path}")


def columns(con, table):
    cols = {row[1] for row in con.execute(f"pragma table_info({table})")}
    if not cols:
        raise FormatError(f"no '{table}' table")
    return cols


def first_of(cols, *names, default="''"):
    """SQL expression for the first of `names` that exists, skipping empty strings."""
    present = [f"nullif({n},'')" for n in names if n in cols]
    return f"coalesce({', '.join(present)})" if len(present) > 1 else (present[0] if present else default)


def folder_project(cwd):
    if not cwd or "/scratch-workspaces/" in cwd:
        return {"source": "", "sourceType": "nofolder", "projectKey": "folder:none", "projectName": "", "projectKind": "nofolder"}
    name = Path(cwd).name or cwd
    return {"source": name, "sourceType": "folder", "projectKey": f"folder:{cwd}", "projectName": name, "projectKind": "folder"}


def first_line(text):
    lines = (text or "").strip().splitlines()
    return lines[0][:120] if lines else ""


def strip_md_links(text):
    return re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)


def iso_ms(ts):
    try:
        return int(datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp() * 1000)
    except ValueError:
        return 0


# ---------------------------------------------------------------- Codex

CODEX_HOME = Path(os.environ.get("CODEX_HOME") or HOME / ".codex")
CODEX_HIDDEN_SOURCES = ("guardian_review", "subagent")
TURN_EVENT = re.compile(r'"timestamp":"([^"]+)".*"payload":\{"type":"(task_started|task_complete|turn_aborted)"')
TURN_ID = re.compile(r'"turn_id":"([^"]+)"')


def codex_db():
    """Newest state_<n>.sqlite: the number goes up when Codex changes its schema."""
    found = []
    for p in CODEX_HOME.glob("state_*.sqlite"):
        m = re.fullmatch(r"state_(\d+)\.sqlite", p.name)
        if m:
            found.append((int(m.group(1)), p))
    return max(found)[1] if found else None


def codex_turn_state(rollout_path, chunk=256 * 1024, max_scan=16 * 1024 * 1024):
    """Last turn lifecycle event in the rollout file: (type, when, turn id).

    Reads backwards in chunks: a busy turn can write megabytes of tool output after
    its task_started line, so a fixed-size tail would miss it.
    """
    try:
        f = open(rollout_path, "rb")
    except (OSError, TypeError):
        return None, 0, None
    with f:
        end = f.seek(0, os.SEEK_END)
        pos, carry = end, b""
        while pos > 0 and end - pos < max_scan:
            start = max(0, pos - chunk)
            f.seek(start)
            block = f.read(pos - start) + carry
            lines = block.split(b"\n")
            carry = lines[0] if start > 0 else b""  # may be cut mid-line; finish it next round
            for raw in reversed(lines[1:] if start > 0 else lines):
                if b'"event_msg"' not in raw:
                    continue
                m = TURN_EVENT.search(raw.decode("utf-8", "replace"))
                if m:
                    line = raw.decode("utf-8", "replace")
                    t = TURN_ID.search(line)
                    return m.group(2), iso_ms(m.group(1)), t and t.group(1)
            pos = start
    return None, 0, None


def mtime_ms(path):
    try:
        return int(os.path.getmtime(path) * 1000)
    except (OSError, TypeError):
        return 0


def codex_sessions():
    db = codex_db()
    if not db:
        return []
    con = open_db(db)
    try:
        cols = columns(con, "threads")
        if not {"id", "cwd"} <= cols:
            raise FormatError(f"{db.name}: threads table has no id/cwd")
        updated = "coalesce(updated_at_ms, updated_at*1000)" if "updated_at_ms" in cols else "updated_at*1000"
        recency = f"coalesce(nullif(recency_at_ms,0), {updated})" if "recency_at_ms" in cols else updated
        where = ["archived = 0"] if "archived" in cols else []
        params = []
        if "thread_source" in cols:
            where.append(f"coalesce(thread_source,'') not in ({','.join('?' * len(CODEX_HIDDEN_SOURCES))})")
            params += CODEX_HIDDEN_SOURCES
        rows = con.execute(
            f"""select id, {first_of(cols, 'name', 'title', 'first_user_message')}, cwd, {updated},
                       {'rollout_path' if 'rollout_path' in cols else 'null'},
                       {'preview' if 'preview' in cols else "''"}
                from threads {('where ' + ' and '.join(where)) if where else ''}
                order by {recency} desc limit ?""",
            (*params, LIMIT_PER_APP),
        ).fetchall()
        # The Codex app keeps a read receipt per thread: first_unread_turn is cleared once
        # you've looked at the thread, and last_published_turn says how far that receipt goes.
        receipts = {}
        if con.execute("select 1 from sqlite_master where name = 'thread_read_receipts'").fetchone():
            receipts = {tid: (unread, published) for tid, unread, published in con.execute(
                "select thread_id, first_unread_turn, last_published_turn from thread_read_receipts")}
    finally:
        con.close()

    out = []
    for tid, title, cwd, updated_ms, rollout, preview in rows:
        updated_ms = updated_ms or 0
        state, state_at, turn_id = codex_turn_state(rollout)
        # The rollout file is written all through a turn; the threads row may not be.
        last_write = max(mtime_ms(rollout), updated_ms)
        running_since = 0
        if state == "task_started" and now_ms() - last_write < RUNNING_STALE_SEC * 1000:
            status, running_since = "running", state_at or updated_ms
        else:
            status = "idle"
            if state == "task_complete":
                unread, published = receipts.get(tid, ("?", None))
                # Turn ids are UUIDv7, so they sort by time. Read only counts if the receipt
                # already covers this turn (a CLI turn can finish while the app is closed).
                read = unread is None and turn_id and published and published >= turn_id
                status = finish("idle", state_at or updated_ms, state_at if read else 0, "codex", tid)
        out.append({
            "app": "codex", "id": tid, "title": first_line(title), **folder_project(cwd),
            "preview": (preview or "").strip()[:240], "updatedAt": updated_ms,
            "runningSince": running_since, "status": status,
        })
    return out


# ---------------------------------------------------------------- Claude (Code tab)

CLAUDE_SESSIONS = APP_SUPPORT / "Claude" / "claude-code-sessions"
CLAUDE_PROJECTS = Path(os.environ.get("CLAUDE_CONFIG_DIR") or HOME / ".claude") / "projects"
TURN_OVER = ("end_turn", "stop_sequence", "max_tokens", "refusal")


def tail_lines(path, size=512 * 1024):
    try:
        with open(path, "rb") as f:
            end = f.seek(0, os.SEEK_END)
            f.seek(max(0, end - size))
            data = f.read()
    except OSError:
        return []
    lines = data.split(b"\n")
    return lines[1:] if end > size else lines  # the first line may be cut


_file_cache = {}  # (reader, path) -> (file stamp, what the reader returned)


def cached_read(reader, path):
    """reader(path), run again only once the file has changed. Raises OSError if the file is gone."""
    st = os.stat(path)
    stamp = (st.st_mtime_ns, st.st_size, st.st_ino)
    hit = _file_cache.get((reader, path))
    if hit and hit[0] == stamp:
        return hit[1]
    value = reader(path)
    _file_cache[(reader, path)] = (stamp, value)
    return value


CLAUDE_FIELDS = ("sessionId", "isArchived", "latestUserFrameAt", "lastTurnEdgeAt", "postTurnSummary", "lastActivityAt",
                 "cliSessionId", "lastFocusedAt", "interruptedAwaitingPerson", "title", "cwd")


def read_claude_session(path):
    """The fields used here from one session file (they run to megabytes), or {} if it can't be read."""
    try:
        d = json.loads(Path(path).read_text())
    except ValueError:
        return {}
    return {k: d[k] for k in CLAUDE_FIELDS if k in d} if isinstance(d, dict) else {}


_claude_transcripts = {}  # CLI session id -> its transcript's path


def claude_turn_open(cli_session_id):
    """Whether the session's own transcript ends mid-turn: True / False, or None if there's no transcript.

    The desktop app's session file moves its timestamps and summary during a turn too, but
    the Claude Code transcript only gets an assistant message with a final stop_reason once
    the turn is over. Anything after that (a prompt, a tool call, a tool result) means it's busy.
    """
    if not cli_session_id:
        return None
    path = _claude_transcripts.get(cli_session_id)
    if not path or not os.path.exists(path):
        path = next((str(p) for p in CLAUDE_PROJECTS.glob(f"*/{cli_session_id}.jsonl")), None)
        if not path:
            return None
        _claude_transcripts[cli_session_id] = path
    try:
        return cached_read(read_turn_open, path)
    except OSError:
        return None


def read_turn_open(path):
    for raw in reversed(tail_lines(path)):
        try:
            e = json.loads(raw)
        except ValueError:
            continue
        kind = e.get("type")
        msg = e.get("message") if isinstance(e.get("message"), dict) else {}
        if kind == "assistant":
            return msg.get("stop_reason") not in TURN_OVER
        if kind == "user":
            content = msg.get("content")
            text = content if isinstance(content, str) else " ".join(
                c.get("text", "") for c in content or [] if isinstance(c, dict))
            return not text.lstrip().startswith("[Request interrupted")
        # system notes, summaries, snapshots and the like say nothing about the turn
    return None


def claude_pending_send(waiting_dir, sid):
    """When a prompt you just sent is still on its way into the transcript, its timestamp in ms; else 0.

    Despite its name, waiting-input/<session>.json is the desktop app's outbox: it holds a
    message you sent until Claude Code writes it to the transcript (cause "awaits_transcript"),
    usually for about a second. It means a turn is starting, not that the session needs you.
    """
    try:
        d = json.loads((waiting_dir / f"{sid}.json").read_text())
    except (OSError, ValueError):
        return 0
    sent = 0
    for e in d.get("entries") or [] if isinstance(d, dict) else []:
        msg = e.get("msg") if isinstance(e, dict) and isinstance(e.get("msg"), dict) else {}
        if e.get("initiator") == "user" and msg.get("type") == "user":
            sent = max(sent, iso_ms(msg.get("timestamp") or "") or d.get("savedAt") or 1)
    return sent


def claude_sessions():
    out = []
    for path in glob.glob(str(CLAUDE_SESSIONS / "*" / "*" / "local_*.json")):
        try:
            d = cached_read(read_claude_session, path)
        except OSError:
            continue
        sid = d.get("sessionId")
        if not sid or d.get("isArchived"):
            continue
        waiting_dir = Path(path).parent / "waiting-input"
        user_at = d.get("latestUserFrameAt") or 0
        edge_at = d.get("lastTurnEdgeAt") or 0
        summary = d.get("postTurnSummary") if isinstance(d.get("postTurnSummary"), dict) else {}
        last_write = max(mtime_ms(path), d.get("lastActivityAt") or 0, edge_at, user_at)
        sent_at = claude_pending_send(waiting_dir, sid)
        mid_turn = claude_turn_open(d.get("cliSessionId"))
        if mid_turn is None:  # no transcript to go by: a message sent after the last turn edge
            mid_turn = user_at > edge_at
        running_since = 0
        seen_at = max(d.get("lastFocusedAt") or 0, STATE.seen_at("claude", sid))
        if d.get("interruptedAwaitingPerson"):
            status = "waiting"  # paused mid-turn on a question or a permission prompt
        elif sent_at:  # just sent, not in the transcript yet
            status, running_since = "running", sent_at
            last_write = max(last_write, sent_at)
        elif mid_turn and now_ms() - last_write < RUNNING_STALE_SEC * 1000:
            status, running_since = "running", user_at or last_write
        elif summary.get("needs_action") and edge_at > seen_at:
            # The app's summary asks something of you. Once you've opened the session after
            # that turn, you've read it: a to-do you put off ("I'll push tonight") isn't news.
            status = "waiting"
        else:
            # Claude records when you last looked at the session; finished after that = unseen.
            status = finish("idle", edge_at, seen_at, "claude", sid)
        out.append({
            "app": "claude", "id": sid, "title": first_line(d.get("title")), **folder_project(d.get("cwd", "")),
            "preview": (summary.get("needs_action") or summary.get("status_detail") or "")[:240],
            "updatedAt": max(d.get("lastActivityAt") or 0, user_at, edge_at),
            "runningSince": running_since, "status": status,
        })
    out.sort(key=lambda s: s["updatedAt"], reverse=True)
    return out[:LIMIT_PER_APP]


# ---------------------------------------------------------------- Grok Bot

GROK_STORE = APP_SUPPORT / "Grok Bot" / "sand-client-persistence"
GROK_TASK_SEC = 50 * 60  # Grok Bot stops a background task after 50 minutes ("so it would not hang")

# Grok bots answer a request at once ("on it, I'll send it when it's done") and keep working
# in the background, reporting later in a turn of their own. The store has no running flag,
# so a last message that promises more work, and doesn't hand the next step to you, counts as running.
GROK_PROMISE = re.compile(
    r"[:：]\s*$"
    r"|我?正在(写|做|改|跑|查|看|对|翻|整理|处理|生成|画|核|测)|稍等|稍后|这就|(已经|正)?在(写|做|改|跑|查|画|整理|处理|生成)了"
    r"|我(现在|先|这就|马上|已经)(就)?(开始|着手|去|动手|在)|已经(开始|动手|着手)"
    r"|我(会|再|就).{0,60}?(发你|发给你|给你|告诉你|回报|汇报|开 ?PR)"
    r"|(好|完|齐)(了|之后|以后|后)?[，,]?\s*(我)?(就|再|会)?.{0,4}?(把|发|交|附|回|推|贴|同步|告诉|通知|汇报)"
    r"|\bI['’]ll (send|share|post|report|let you know|get back|ping|follow up)|\bI['’]ve (started|begun)"
    r"|\bI['’]m (now |still )?(working|starting|looking into|checking|writing|running|building)"
    r"|\b(working on it|on it now|hang tight|in a (moment|minute|few minutes))",
    re.I,
)
# ...unless the next step is yours: a question, or something to approve, connect, decide or try.
GROK_YOUR_TURN = re.compile(
    r"[?？]\s*$|跟我说|告诉我|你(来)?定|等你|请你|你决定|你确认|你在手机上|你试|你回|你看|(可以|没问题|同意)的话"
    r"|connect card|approve|let me know|tell me|your call|you decide",
    re.I,
)


def grok_promises_more(text):
    """True when the bot's last message says it is still working rather than handing back to you."""
    text = (text or "").strip()
    return bool(GROK_PROMISE.search(text)) and not GROK_YOUR_TURN.search(text)


def b32key(name):
    s = name.upper()
    return base64.b32decode(s + "=" * (-len(s) % 8)).decode()


def grok_read(suffix):
    """Find the persisted slice whose decoded key ends with `suffix` (any signed-in account)."""
    for f in GROK_STORE.glob("*.blob"):
        try:
            key = b32key(f.stem)
        except (ValueError, UnicodeDecodeError):
            continue
        if key.startswith("sand.client.slice.account.") and key.endswith(suffix):
            try:
                data = json.loads(f.read_text())
            except (OSError, ValueError):
                return None
            return data.get("value") if isinstance(data, dict) else None
    return None


def grok_signed_out():
    """Grok Bot keeps the signed-in account in client-meta.account-slot; signing out sets it to null
    and drops every account slice, the conversation list included."""
    for f in GROK_STORE.glob("*.blob"):
        try:
            key = b32key(f.stem)
        except (ValueError, UnicodeDecodeError):
            continue
        if key == "sand.client.slice.client-meta.account-slot":
            try:
                data = json.loads(f.read_text())
            except (OSError, ValueError):
                return False
            return isinstance(data, dict) and data.get("value") is None
    return False


def grok_still_working(bot_id, preview, activity):
    """The roster's preview is only the first line of the last message ("交接总结：" heading a finished
    handoff), so confirm a promise against the full last entry of the bot's transcript when one is stored.
    A stop notice ("A background task was stopped after 50 minutes") or a user turn means it isn't working."""
    if now_ms() - activity >= GROK_TASK_SEC * 1000 or not grok_promises_more(preview):
        return False
    replica = grok_read(f".transcript.replicas.{bot_id}")
    entries = replica.get("entries") if isinstance(replica, dict) else None
    if not entries or not isinstance(entries[-1], dict):
        return True
    last = entries[-1]
    if (last.get("timestampMs") or 0) < activity - 5000:
        return True  # transcript copy is older than the roster; trust the preview
    if last.get("kind") != "send-message":
        return False  # a stop notice, or the user spoke last
    msg = last.get("message") if isinstance(last.get("message"), dict) else {}
    return grok_promises_more(msg.get("content") if isinstance(msg.get("content"), str) else preview)


def grok_sessions():
    if not GROK_STORE.is_dir():
        return []
    roster = grok_read(".roster.last-roster")
    if roster is None:
        if grok_signed_out():
            raise SignedOut()
        if any(GROK_STORE.glob("*.blob")):
            raise FormatError("no conversation list found in Grok Bot's local storage")
        return []
    rows = [r for r in (roster.get("rows") or []) if isinstance(r, dict) and r.get("id")]
    # A bot that belongs to a group is filed under that group's project.
    parent = {}
    for r in rows:
        if r.get("isGroup"):
            for m in r.get("memberIds") or []:
                parent.setdefault(m, r)
    out = []
    for r in rows:
        if r.get("isHiddenFromSidebar"):
            continue
        entry = r.get("lastEntry") if isinstance(r.get("lastEntry"), dict) else {}
        activity = max(r.get("lastActivityAt") or 0, r.get("updatedAt") or 0)
        text = (entry.get("sessionPreview") or {}).get("text") or entry.get("text") or ""
        running_since = 0
        if r.get("awaitingUserResponse"):
            status = "waiting"
        elif grok_still_working(r["id"], text, activity):
            status, running_since = "running", activity
        elif r.get("hasUnread"):
            status = finish("idle", activity, 0, "grok", r["id"])
        else:
            status = finish("idle", r.get("lastActivityAt") or 0, r.get("lastViewedAt") or 0, "grok", r["id"])
        if r.get("isGroup"):
            project = {"source": "", "sourceType": "members", "memberCount": len(r.get("memberIds") or []),
                       "projectKey": f"grok:{r['id']}", "projectName": r.get("name") or "", "projectKind": "group"}
        elif r["id"] in parent:
            g = parent[r["id"]]
            project = {"source": g.get("name") or "", "sourceType": "group",
                       "projectKey": f"grok:{g['id']}", "projectName": g.get("name") or "", "projectKind": "group"}
        else:
            project = {"source": "", "sourceType": "bot", "projectKey": "grok:bots", "projectName": "", "projectKind": "bots"}
        out.append({
            "app": "grok", "id": r["id"], "title": first_line(r.get("name")), **project,
            "preview": strip_md_links(entry.get("text") or "")[:240], "updatedAt": activity,
            "runningSince": running_since, "status": status, "unreadCount": r.get("unreadCount") or 0,
        })
    out.sort(key=lambda s: s["updatedAt"], reverse=True)
    return out[:LIMIT_PER_APP]


# ---------------------------------------------------------------- WorkBuddy

# The overseas build keeps its data in ~/.workbuddy-ai, the China build in ~/.workbuddy.
WORKBUDDY_HOMES = [HOME / ".workbuddy-ai", HOME / ".workbuddy"]


def workbuddy_status(raw):
    """Same buckets as WorkBuddy's own normalizeTaskStatus."""
    s = re.sub(r"[\s-]+", "_", (raw or "").strip().lower())
    if s in ("planning", "preparing", "connecting", "working", "running", "tool_start", "tool_end", "handoff",
             "summarizing", "waiting_team_members", "model_requesting", "model_streaming", "model_done",
             "tool_executing"):
        return "working"
    if s in ("completed", "cancelled", "canceled", "done"):
        return "completed"
    if s in ("failed", "error", "terminated", "archived"):
        return s
    return "pending"  # pending, idle, await_input, waiting_input, … and anything unknown


def workbuddy_sessions():
    out = []
    for home in WORKBUDDY_HOMES:
        db = home / "workbuddy.db"
        if not db.exists():
            continue
        con = open_db(db)
        try:
            cols = columns(con, "sessions")
            if not {"id", "status"} <= cols:
                raise FormatError("sessions table has no id/status")
            activity = first_of(cols, "last_activity_at", "updated_at", "created_at", default="0")
            where = [w for c, w in (("deleted_at", "deleted_at is null"),) if c in cols]
            where.append("lower(status) != 'archived'")
            rows = con.execute(
                f"""select id, {first_of(cols, 'custom_title', 'title')}, {'cwd' if 'cwd' in cols else "''"}, status,
                           {activity}, {'is_playground' if 'is_playground' in cols else 0},
                           {'unread' if 'unread' in cols else 'null'}
                    from sessions where {' and '.join(where)}
                    order by {activity} desc limit ?""",
                (LIMIT_PER_APP,),
            ).fetchall()
        finally:
            con.close()
        for sid, title, cwd, raw_status, activity_ms, playground, unread in rows:
            activity_ms = activity_ms or 0
            status, running_since = "idle", 0
            state = workbuddy_status(raw_status)
            if state == "working" and now_ms() - activity_ms < RUNNING_STALE_SEC * 1000:
                status, running_since = "running", activity_ms
            elif state == "pending" and activity_ms:
                status = "waiting"  # a turn has happened and the task is waiting for your input
            elif state == "completed":
                # WorkBuddy clears its own unread flag once you open the task there.
                status = finish("idle", activity_ms, activity_ms if unread == 0 else 0, "workbuddy", sid)
            out.append({
                "app": "workbuddy", "id": sid, "title": first_line(title),
                # Playground tasks run in a generated timestamp folder that means nothing to the user.
                **folder_project("" if playground else cwd),
                "preview": "", "updatedAt": activity_ms, "runningSince": running_since, "status": status,
            })
    out.sort(key=lambda s: s["updatedAt"], reverse=True)
    return out[:LIMIT_PER_APP]


# ---------------------------------------------------------------- Cursor (cloud agents)

# Cursor caches the cloud agents shown in its Agents window in the global VS Code state database.
CURSOR_STATE = APP_SUPPORT / "Cursor" / "User" / "globalStorage" / "state.vscdb"
# aiserver.v1.BackgroundComposerStatus: 1 RUNNING, 2 FINISHED, 3 ERROR, 4 CREATING, 5 EXPIRED
CURSOR_RUNNING = (1, 4)


def cursor_sessions():
    if not CURSOR_STATE.exists():
        return []
    con = open_db(CURSOR_STATE)
    try:
        columns(con, "ItemTable")
        blobs = [v for (v,) in con.execute(
            "select value from ItemTable where key like 'cloudAgentRepository.agents.%'")]
    finally:
        con.close()

    out = []
    for blob in blobs:
        try:
            agents = json.loads(blob)
        except (TypeError, ValueError):
            continue
        for a in agents if isinstance(agents, list) else []:
            bc_id = a.get("bcId") if isinstance(a, dict) else None
            if not bc_id or a.get("isArchived") or a.get("isOwnedByDifferentTeamMember"):
                continue
            activity = a.get("lastMessageActivityAtMs") or a.get("updatedAt") or 0
            running_since = 0
            if a.get("hasPendingInteraction"):
                status = "waiting"
            elif a.get("status") in CURSOR_RUNNING and not a.get("isKilled"):
                status, running_since = "running", a.get("updatedAt") or activity
            elif a.get("isUnread"):
                status = finish("idle", activity, 0, "cursor", bc_id)
            else:
                status = finish("idle", activity, a.get("lastReadAtMs") or activity, "cursor", bc_id)
            repo = a.get("repoUrl") or ""
            name = repo.rstrip("/").split("/")[-1] if repo else ""
            out.append({
                "app": "cursor", "id": bc_id, "title": first_line(a.get("name")),
                "source": name, "sourceType": "folder" if name else "nofolder",
                "projectKey": f"repo:{repo}" if repo else "folder:none",
                "projectName": name, "projectKind": "folder" if name else "nofolder",
                "preview": "", "updatedAt": activity, "runningSince": running_since, "status": status,
            })
    out.sort(key=lambda s: s["updatedAt"], reverse=True)
    return out[:LIMIT_PER_APP]


# ---------------------------------------------------------------- Antigravity

# The Antigravity desktop app (Agent Manager) keeps a summary row per conversation, one SQLite file
# of steps per conversation, and your per-conversation view state as small text protos.
ANTIGRAVITY_HOME = HOME / ".gemini" / "antigravity"
ANTIGRAVITY_BUSY = ("CASCADE_RUN_STATUS_RUNNING", "CASCADE_RUN_STATUS_BUSY", "CASCADE_RUN_STATUS_CANCELING")
ANTIGRAVITY_TIME = re.compile(r"(\d{4}-\d\d-\d\d)[ T](\d\d:\d\d:\d\d)(?:\.(\d+))?(Z|[+-]\d\d:?\d\d)?")


def antigravity_ms(ts):
    """Go's sqlite timestamps ("2026-12-22 05:11:16.0736+00:00"); 0001-01-01 means never."""
    m = ANTIGRAVITY_TIME.match(ts or "")
    if not m or m.group(1).startswith("0001"):
        return 0
    frac = (m.group(3) or "0")[:6].ljust(6, "0")
    tz = (m.group(4) or "+00:00").replace("Z", "+00:00")
    if ":" not in tz:
        tz = tz[:3] + ":" + tz[3:]
    return iso_ms(f"{m.group(1)}T{m.group(2)}.{frac}{tz}")


def antigravity_annotations(cid):
    """(title you gave it, ms you last viewed it, marked unread, archived) from annotations/<id>.pbtxt."""
    try:
        text = (ANTIGRAVITY_HOME / "annotations" / f"{cid}.pbtxt").read_text(errors="replace")
    except OSError:
        return "", 0, False, False
    title = re.search(r'(?:^|\s)title:\s*"((?:[^"\\]|\\.)*)"', text)
    viewed = re.search(r"last_user_view_time:\s*\{\s*seconds:\s*(\d+)(?:\s+nanos:\s*(\d+))?", text)
    viewed_ms = int(viewed.group(1)) * 1000 + int(viewed.group(2) or 0) // 1_000_000 if viewed else 0
    flag = lambda name: re.search(rf"(?:^|\s){name}:\s*true", text) is not None
    title = re.sub(r"\\(.)", r"\1", title.group(1)) if title else ""
    return title, viewed_ms, flag("marked_as_unread"), flag("archived")


# Antigravity keeps protobufs in its SQLite rows. These read just the few fields below, by number
# (CascadeTrajectorySummary, gemini_coder.Step and the interaction specs in the app's own schema).
def pb_fields(buf):
    """[(field number, value)] of one protobuf message; [] if it isn't one."""
    out, i, n = [], 0, len(buf or b"")
    try:
        while i < n:
            key, i = _pb_varint(buf, i)
            num, wire = key >> 3, key & 7
            if wire == 0:
                val, i = _pb_varint(buf, i)
            elif wire == 2:
                size, i = _pb_varint(buf, i)
                val, i = buf[i:i + size], i + size
            elif wire in (1, 5):
                size = 8 if wire == 1 else 4
                val, i = buf[i:i + size], i + size
            else:
                return []
            out.append((num, val))
    except IndexError:
        return []
    return out


def _pb_varint(buf, i):
    val = shift = 0
    while True:
        byte = buf[i]
        i += 1
        val |= (byte & 0x7F) << shift
        shift += 7
        if byte < 0x80:
            return val, i


def pb_all(buf, num):
    return [v for n, v in pb_fields(buf) if n == num]


def pb_get(buf, *path):
    """The first value at a path of field numbers, or None."""
    for num in path:
        vals = pb_all(buf, num) if isinstance(buf, bytes) else []
        if not vals:
            return None
        buf = vals[0]
    return buf


def pb_text(buf, *path):
    val = pb_get(buf, *path)
    return val.decode("utf-8", "replace").strip() if isinstance(val, bytes) else ""


def antigravity_questions(spec):
    """'Question? (option / option)' lines from an AskQuestionEntry list."""
    lines = []
    for entry in pb_all(spec, 1):
        question = pb_text(entry, 1)
        options = [pb_text(o, 2) for o in pb_all(entry, 2)]
        options = [o for o in options if o]
        if question:
            lines.append(question + (f"（{' / '.join(options[:4])}）" if options else ""))
    return "\n".join(lines)


def antigravity_asks(raw):
    """What the conversation is waiting on you for, from its summary: (kind, text) or None.

    kind is "question" (it asked you something), "approval" (a command, file or permission to allow)
    or "review" (it stopped for you to review its plan or work)."""
    for waiting in pb_all(raw, 8):  # waiting_steps: what the app itself flags as needing you
        step = pb_get(waiting, 1) or b""
        asked = pb_get(step, 154)  # ask_question step
        if asked is not None:
            return "question", antigravity_questions(asked)
        interaction = pb_get(step, 56) or b""
        if pb_get(interaction, 22) is not None:  # ask_question
            return "question", antigravity_questions(pb_get(interaction, 22))
        if pb_get(interaction, 20) is not None:  # elicitation from an MCP server
            return "question", pb_text(interaction, 20, 3)
        permission = pb_get(interaction, 21)
        if permission is not None:
            text = (pb_text(permission, 5) or pb_text(permission, 4)
                    or " ".join(t for t in (pb_text(permission, 1, 1), pb_text(permission, 1, 2)) if t))
            return "approval", text
        if pb_get(interaction, 19) is not None:  # file outside the workspace
            return "approval", urllib.parse.unquote(pb_text(interaction, 19, 1).replace("file://", ""))
        return "approval", ""
    notify = pb_get(raw, 12)  # latest_notify_user_step
    if notify is not None and pb_get(notify, 1, 94, 3) == 1:  # is_blocking
        answered_at = pb_get(raw, 16) or 0  # last_user_input_step_index
        if (pb_get(notify, 2) or 0) > answered_at:
            return "review", first_line(pb_text(notify, 1, 94, 2))
    return None


ANTIGRAVITY_PLANNER_RESPONSE = 15  # CortexStepType.PLANNER_RESPONSE
ANTIGRAVITY_QUESTION_SEC = 24 * 3600  # a question in a reply you haven't looked at counts this long
QUESTION_MARK = re.compile(r"[?？]")
ASK_INTRO = re.compile(r"(告诉我|请(你)?(确认|选择|决定|回复|提供)|需要你(确认|提供|决定|选择))[^。.!！]*[:：]\s*$"
                       r"|\b(let me know|tell me|please (confirm|choose|pick|decide))\b[^.!]*:\s*$", re.I)


def antigravity_reply_question(cid):
    """The question(s) the agent ended its last reply with, or "" if it didn't end on one."""
    db = ANTIGRAVITY_HOME / "conversations" / f"{cid}.db"
    if not db.exists():
        return ""
    try:
        con = open_db(db)
    except FormatError:
        return ""
    try:
        row = con.execute("select step_type, step_payload from steps order by idx desc limit 1").fetchone()
    except sqlite3.Error:
        row = None
    finally:
        con.close()
    if not row or row[0] != ANTIGRAVITY_PLANNER_RESPONSE or not isinstance(row[1], bytes):
        return ""
    text = pb_text(row[1], 20, 8) or pb_text(row[1], 20, 1)
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"\(\S+?\)|https?://\S+|\*\*", " ", strip_md_links(text)).replace("`", "")
    # The closing part: the last paragraph, or the last list with the line that introduces it.
    blocks = [b for b in re.split(r"\n\s*\n", text.strip()) if b.strip()]
    tail = blocks[-1] if blocks else ""
    if len(blocks) > 1 and re.match(r"\s*(\d+[.、)]|[-*•])\s", tail):
        tail = blocks[-2] + "\n" + tail
    lines = [re.sub(r"\s+", " ", re.sub(r"^\s*(\d+[.、)]|[-*•])\s*", "", line)).strip() for line in tail.splitlines()]
    lines = [line for line in lines if line]
    asked = [line for line in lines if QUESTION_MARK.search(line)]
    # "Please tell me:" followed by a list asks for each item, question marks or not.
    intro = next((i for i, line in enumerate(lines) if ASK_INTRO.search(line)), None)
    if not asked and intro is not None and intro + 1 < len(lines):
        asked = lines[intro:]
    return "\n".join(a for a in asked if a)


def antigravity_folder(uris):
    try:
        first = (json.loads(uris or "[]") or [""])[0]
    except (ValueError, TypeError):
        first = ""
    if not first.startswith("file://"):
        return ""
    return urllib.parse.unquote(urllib.parse.urlparse(first).path)


def antigravity_sessions():
    db = ANTIGRAVITY_HOME / "conversation_summaries.db"
    if not db.exists():
        return []
    con = open_db(db)
    try:
        cols = columns(con, "conversation_summaries")
        need = {"conversation_id", "title", "last_modified_time", "status"}
        if not need <= cols:
            raise FormatError(f"conversation_summaries has no {', '.join(sorted(need - cols))}")
        opt = lambda c, default="''": c if c in cols else default
        # Subagents and side questions are nested under a parent conversation; the app doesn't list them.
        where = [w for c, w in (("parent_conversation_id", "parent_conversation_id = ''"),
                                ("nesting_depth", "nesting_depth = 0")) if c in cols]
        rows = con.execute(
            f"""select conversation_id, title, {opt('preview')}, last_modified_time, status,
                       {opt('workspace_uris')}, {opt('project_id')}, {opt('not_fully_idle', '0')},
                       {opt('killed', '0')}, {opt('last_user_input_time')}, {opt('raw_summary', 'null')}
                from conversation_summaries {'where ' + ' and '.join(where) if where else ''}
                order by last_modified_time desc limit ?""",
            (LIMIT_PER_APP * 2,),  # some turn out archived
        ).fetchall()
        # A subagent waiting on you holds up its parent, so its question belongs on the parent's card.
        child_asks = {}
        if {"parent_conversation_id", "raw_summary"} <= cols:
            parents = dict(con.execute(
                "select conversation_id, parent_conversation_id from conversation_summaries"
                " where parent_conversation_id != ''").fetchall())
            for child, raw, child_killed in con.execute(
                    f"select conversation_id, raw_summary, {opt('killed', '0')} from conversation_summaries"
                    " where parent_conversation_id != '' and raw_summary is not null"):
                asks = None if child_killed else antigravity_asks(raw)
                if not asks:
                    continue
                root, hops = child, 0
                while root in parents and hops < 8:
                    root, hops = parents[root], hops + 1
                child_asks.setdefault(root, asks)
    finally:
        con.close()

    out = []
    for cid, title, preview, modified, run_status, uris, project, not_idle, killed, last_input, raw in rows:
        own_title, viewed_ms, marked_unread, archived = antigravity_annotations(cid)
        if archived:
            continue
        updated = antigravity_ms(modified)
        busy = not killed and (run_status in ANTIGRAVITY_BUSY or bool(not_idle))
        title = first_line(own_title or title or preview)
        preview = (preview or "").strip()
        preview = "" if preview == title else preview[:400]
        status, running_since, waiting_for = "idle", 0, ""
        asks = None if killed else (antigravity_asks(raw) if isinstance(raw, bytes) else None) or child_asks.get(cid)
        # A question in a reply is only a guess at "your turn": once you've looked (in Antigravity or by
        # opening it from here), it's yours to answer or leave, so it stops counting.
        looked = max(viewed_ms, STATE.seen_at("antigravity", cid))
        if (not asks and not busy and not killed and updated > looked
                and now_ms() - updated < ANTIGRAVITY_QUESTION_SEC * 1000):
            question = antigravity_reply_question(cid)
            asks = ("question", question) if question else None
        if asks:
            status, (waiting_for, asked) = "waiting", asks
            preview = asked[:400] if asked else preview
        elif busy and now_ms() - updated < RUNNING_STALE_SEC * 1000:
            status, running_since = "running", antigravity_ms(last_input) or updated
        else:
            # Same rule as the app's own unread dot: changed after you last viewed it, or marked unread.
            status = finish("idle", updated, 0 if marked_unread else (viewed_ms or updated), "antigravity", cid)
        folder = antigravity_folder(uris)
        if folder:
            antigravity_folder_of[cid] = folder
        out.append({
            "app": "antigravity", "id": cid, "title": title,
            **folder_project(antigravity_folder(uris)),
            "preview": preview, "waitingFor": waiting_for,
            "updatedAt": updated, "runningSince": running_since, "status": status,
            "_project": project or "",
        })
        if len(out) >= LIMIT_PER_APP:
            break
    _antigravity_projects.update({s["id"]: s.pop("_project") for s in out})
    return out


# Antigravity's deep links can open a project but not one conversation, so remember each one's project,
# and its folder for "current projects".
_antigravity_projects = {}
antigravity_folder_of = {}  # conversation id -> its folder


def antigravity_link(sid):
    project = _antigravity_projects.get(sid, "")
    if re.fullmatch(r"[0-9a-f-]{36}", project):
        return f"antigravity://open?project={project}"
    return "antigravity://open"


# ---------------------------------------------------------------- entering a project ("current projects")

# Each returns (url to open, optional (bundle id, in-app link path to press)) for a folder, or None if it can't.
def enter_claude(folder, pin):
    return f"claude://code/new?folder={urllib.parse.quote(folder, safe='')}", None


def enter_codex(folder, pin):
    return "codex://threads/new", None  # Codex's links can't name a folder: a new thread where Codex last was


def enter_antigravity(folder, pin):
    # Its link ignores the project, and the sidebar's project row only folds the list, so open the
    # project's newest conversation by pressing its sidebar link, as a card click does.
    try:
        newest = next((s for s in antigravity_sessions() if antigravity_folder_of.get(s["id"]) == folder), None)
    except Exception:
        newest = None
    if not newest:
        return "antigravity://open", None
    return link_for("antigravity", newest["id"]), ("com.google.antigravity", f"/c/{newest['id']}")


def enter_cursor(folder, pin):
    return None  # opened with `open -b`, see enter_project


def enter_project(folder):
    pin = STATE.pinned.get(folder)
    if not pin or not os.path.isdir(folder):
        return None
    app = pin.get("app")
    if app == "cursor":
        path, _ = find_bundle("cursor")
        subprocess.run(["open", "-a", str(path) if path else "Cursor", folder], check=False)
        return f"cursor:{folder}"
    spec = APPS.get(app) or {}
    entered = spec["enter"](folder, pin) if "enter" in spec else None
    if not entered:
        return None
    url, press = entered
    subprocess.run(["open", url], check=False)
    if press:
        threading.Thread(target=press_in_app, args=press, daemon=True).start()
    return url


# ---------------------------------------------------------------- the apps

# Everything Agent Hub knows about each app, in the order they're shown.
#   reader   returns this app's sessions (or raises FormatError)
#   id       ids that may be put into a link; anything else is refused
#   link     deep link to one conversation; {scheme} is the first of `schemes` the installed app registers.
#            Or a function of the id, for apps whose link needs more than the id
#   bundles  where to find the installed app: bundle ids (found anywhere via Spotlight) and .app names,
#            plus an icon file inside Resources when the bundle's own icon isn't the right one
#   press    optional (bundle id, path): after the link, press the in-app link to this path (see press_link)
#   enter    optional: how to open a folder there, for "current projects" (see enter_project)
#   letter, color   badge shown when the app's icon can't be read
APPS = {
    "codex": {
        "name": "Codex", "reader": codex_sessions, "id": r"[0-9a-f-]{36}",
        "link": "codex://threads/{id}", "enter": enter_codex,
        # Codex ships inside the ChatGPT desktop app; its own icon is app.icns there.
        "bundles": [{"ids": ["com.openai.codex"], "names": ["Codex.app", "ChatGPT.app"], "icon": "app.icns"}],
        "letter": "C", "color": "#0f8a6a",
    },
    "claude": {
        "name": "Claude", "reader": claude_sessions, "id": r"local_[A-Za-z0-9-]{1,64}",
        "link": "claude://code/continue?session={id}", "enter": enter_claude,
        "bundles": [{"ids": ["com.anthropic.claudefordesktop"], "names": ["Claude.app"]}],
        "letter": "A", "color": "#c4623f",
    },
    "grok": {
        "name": "Grok Bot", "reader": grok_sessions, "id": r"[A-Za-z0-9_-]{1,128}",
        "link": "grokbot://app/v1/agent?id={id}",
        "bundles": [{"ids": ["com.anysphere.sand"], "names": ["Grok Bot.app"]}],
        "letter": "G", "color": "#4f4fc9",
    },
    "workbuddy": {
        "name": "WorkBuddy", "reader": workbuddy_sessions, "id": r"[0-9a-f-]{36}",
        "link": "{scheme}://chat/{id}", "schemes": ["workbuddy-ai", "workbuddy"],
        "bundles": [{"ids": ["com.workbuddy.workbuddy-ai", "com.workbuddy.workbuddy"],
                     "names": ["WorkBuddy AI.app", "WorkBuddy.app"]}],
        "letter": "W", "color": "#2f6fe4",
    },
    "cursor": {
        "name": "Cursor", "reader": cursor_sessions, "id": r"bc-[0-9a-f-]{36}",
        "link": "cursor://anysphere.cursor-deeplink/background-agent?bcId={id}", "enter": enter_cursor,
        "bundles": [{"ids": ["com.todesktop.230313mzl4w4u92"], "names": ["Cursor.app"]}],
        "letter": "Cu", "color": "#26251e",
    },
    "antigravity": {
        "name": "Antigravity", "reader": antigravity_sessions, "id": r"[0-9a-f-]{36}",
        "link": antigravity_link,  # brings Antigravity forward; no link reaches one conversation yet,
        "press": ("com.google.antigravity", "/c/{id}"),  # so then its sidebar link to the conversation is pressed
        "enter": enter_antigravity,
        "bundles": [{"ids": ["com.google.antigravity"], "names": ["Antigravity.app"]}],
        "letter": "Ag", "color": "#3c6fd8",
    },
}


# ---------------------------------------------------------------- installed apps: location, icon, link scheme

_bundle_cache = {}


def find_bundle(app):
    """(path to the installed .app, icon file override) or (None, None)."""
    if app in _bundle_cache:
        return _bundle_cache[app]
    found = (None, None)
    for b in APPS[app]["bundles"]:
        for name in b.get("names", []):
            for root in (Path("/Applications"), HOME / "Applications", Path("/Applications/Setapp")):
                if (root / name / "Contents" / "Info.plist").is_file():
                    found = (root / name, b.get("icon"))
                    break
            if found[0]:
                break
        if not found[0]:
            for bid in b.get("ids", []):
                try:
                    hits = subprocess.run(["mdfind", f"kMDItemCFBundleIdentifier == '{bid}'"],
                                          capture_output=True, text=True, timeout=3).stdout.split("\n")
                except (OSError, subprocess.SubprocessError):
                    hits = []
                hit = next((h for h in hits if h.endswith(".app")), None)
                if hit:
                    found = (Path(hit), b.get("icon"))
                    break
        if found[0]:
            break
    _bundle_cache[app] = found
    return found


def bundle_info(path):
    try:
        with open(path / "Contents" / "Info.plist", "rb") as f:
            return plistlib.load(f)
    except (OSError, plistlib.InvalidFileException, ValueError):
        return {}


def bundle_schemes(path):
    schemes = set()
    for t in bundle_info(path).get("CFBundleURLTypes") or []:
        schemes.update(s.lower() for s in t.get("CFBundleURLSchemes") or [])
    return schemes


def link_for(app, sid):
    spec = APPS[app]
    if callable(spec["link"]):
        return spec["link"](sid)
    scheme = ""
    if "schemes" in spec:
        path, _ = find_bundle(app)
        registered = bundle_schemes(path) if path else set()
        scheme = next((s for s in spec["schemes"] if s in registered), spec["schemes"][0])
    return spec["link"].format(id=sid, scheme=scheme)


def find_icns(app):
    path, icon = find_bundle(app)
    if not path:
        return None
    resources = path / "Contents" / "Resources"
    candidates = [icon] if icon else []
    own = bundle_info(path).get("CFBundleIconFile") or ""
    if own:
        candidates.append(own if own.endswith(".icns") else own + ".icns")
    return next((resources / c for c in candidates if (resources / c).is_file()), None)


def app_icon_png(app):
    """PNG of the app's icon, converted once with macOS's sips and cached."""
    icns = find_icns(app)
    if not icns:
        return None
    out = ICON_CACHE / f"{app}.png"
    try:
        if not out.exists() or out.stat().st_mtime < icns.stat().st_mtime:
            ICON_CACHE.mkdir(parents=True, exist_ok=True)
            subprocess.run(["sips", "-s", "format", "png", "-Z", "64", str(icns), "--out", str(out)],
                           check=True, capture_output=True, timeout=10)
        return out.read_bytes()
    except (OSError, subprocess.SubprocessError):
        return None


# ---------------------------------------------------------------- demo data

def demo_sessions(lang):
    minute = 60 * 1000
    t = now_ms()
    en = lang == "en"
    content_team = "Content team" if en else "内容运营小组"
    app_team = "App team" if en else "App 开发小组"
    rows = [
        # app, (zh title, en title), project, kind, status, minutes ago, (zh preview, en preview)
        ("grok", ("社媒文案助手", "Social copywriter"), content_team, "group", "waiting", 12,
         ("这篇的语气对你的账号来说合适吗？要不要我再改得口语一点？", "Does this tone fit your account? Want me to make it more casual?")),
        ("claude", ("重构登录流程", "Refactor the sign-in flow"), "acme-web", "folder", "waiting", 4,
         ("迁移脚本会删除旧的 session 表，确认后我再执行。", "The migration drops the old sessions table. Confirm and I'll run it.")),
        ("claude", ("修复深色模式下的对比度问题", "Fix contrast issues in dark mode"), "acme-web", "folder", "unseen", 9, None),
        ("codex", ("为支付模块补充单元测试", "Add unit tests for payments"), "acme-api", "folder", "unseen", 26, None),
        ("grok", ("竞品调研", "Competitor research"), None, "bot", "unseen", 55, None),
        ("codex", ("升级依赖并修复构建", "Upgrade dependencies and fix the build"), "acme-ios", "folder", "running", 7, None),
        ("claude", ("设计系统组件文档", "Document design system components"), "design-system", "folder", "running", 3, None),
        ("codex", ("整理 TestFlight 发布步骤", "Write up TestFlight release steps"), "acme-ios", "folder", "idle", 70, None),
        ("grok", ("周报汇总", "Weekly report"), content_team, "group", "idle", 180, None),
        ("codex", ("优化列表滚动性能", "Speed up list scrolling"), "acme-web", "folder", "idle", 240, None),
        ("claude", ("API 错误码梳理", "Tidy up API error codes"), "acme-api", "folder", "idle", 420, None),
        ("grok", ("产品经理", "Product manager"), app_team, "group", "idle", 900, None),
        ("codex", ("首页加载速度分析", "Profile home page load time"), "acme-web", "folder", "idle", 1500, None),
        ("grok", ("UI 设计师", "UI designer"), app_team, "group", "idle", 2000, None),
        ("workbuddy", ("整理本周会议纪要", "Summarize this week's meetings"), None, "nofolder", "waiting", 18,
         ("找到 5 份纪要，要按项目分组还是按日期？", "Found 5 sets of notes. Group them by project or by date?")),
        ("cursor", ("迁移到新的路由方案", "Migrate to the new router"), "acme-web", "folder", "running", 14, None),
        ("cursor", ("修复 CI 里不稳定的测试", "Fix flaky tests in CI"), "acme-api", "folder", "unseen", 40, None),
        ("workbuddy", ("生成季度汇报 PPT", "Build the quarterly review deck"), "reports", "folder", "running", 5, None),
        ("workbuddy", ("对比三家供应商报价", "Compare three vendor quotes"), "reports", "folder", "idle", 300, None),
        ("antigravity", ("定价页面 UI 设计", "Pricing page UI design"), "acme-web", "folder", "waiting", 6,
         ("要运行 npm install 安装新依赖，可以吗？", "OK to run npm install for the new dependencies?")),
        ("antigravity", ("同步 GitHub 仓库代码", "Sync the GitHub repository"), "acme-api", "folder", "running", 11, None),
        ("antigravity", ("整理埋点事件清单", "List the analytics events"), "acme-web", "folder", "unseen", 33, None),
    ]
    out = []
    for i, (app, title, project, kind, status, ago, preview) in enumerate(rows):
        out.append({
            "app": app, "id": f"demo-{i}", "title": title[en],
            "source": project or "", "sourceType": kind,
            "projectKey": f"folder:/demo/{project}" if kind == "folder" else f"{kind}:{project}",
            "projectName": project or "",
            "projectKind": {"group": "group", "bot": "bots", "nofolder": "nofolder"}.get(kind, "folder"),
            "preview": preview[en] if preview else "", "updatedAt": t - ago * minute,
            "runningSince": t - ago * minute if status == "running" else 0,
            "status": status,
            "waitingFor": "approval" if app == "antigravity" and status == "waiting" else "",
        })
    return out


# ---------------------------------------------------------------- server

def apps_meta():
    return {k: {"name": a["name"], "letter": a["letter"], "color": a["color"]} for k, a in APPS.items()}


# Demo pins live in memory only, so a demo never shows or changes your real ones.
DEMO_PINS = {"/demo/acme-web": {"name": "acme-web", "app": "claude"},
             "/demo/acme-api": {"name": "acme-api", "app": "antigravity"}}


def pins_store():
    return DEMO_PINS if DEMO else STATE.pinned


def enter_apps():
    """Apps that can open a folder and are installed (all of them in the demo)."""
    best_first = ["claude", "antigravity", "cursor"]  # these open the folder itself; Codex only a new thread
    apps = [k for k, a in APPS.items() if "enter" in a and (DEMO or find_bundle(k)[0])]
    return sorted(apps, key=lambda k: best_first.index(k) if k in best_first else len(best_first))


def pinned_meta():
    return [{"folder": f, "name": p.get("name") or Path(f).name, "app": p.get("app", "")}
            for f, p in pins_store().items()]


def collect(lang="zh"):
    if DEMO:
        return {"sessions": demo_sessions(lang), "errors": {}, "apps": apps_meta(), "generatedAt": now_ms(), "demo": True,
                "pinned": pinned_meta(), "enterApps": enter_apps(), "pet": PET.meta()}
    sessions, errors = [], {}
    for key, spec in APPS.items():
        try:
            sessions.extend(spec["reader"]())
        except SignedOut:
            errors[key] = "signed-out"  # the page shows its own "not signed in" notice
        except FormatError as e:
            errors[key] = f"unrecognized data format ({e}); the app may have updated"
        except Exception as e:  # one broken source shouldn't blank the page
            errors[key] = f"{type(e).__name__}: {e}"
    return {"sessions": sessions, "errors": errors, "apps": apps_meta(), "generatedAt": now_ms(),
            "pinned": pinned_meta(), "enterApps": enter_apps(), "pet": PET.meta(),
            "accessDenied": access_denied}


ICON_PATH = re.compile(r"/icon/([a-z]+)\.png")
PET_PATH = re.compile(r"/pet/(draw/)?([a-z]+)\.png")
MEOW_PATH = re.compile(r"/pet/meow-([1-9])\.m4a")
MAX_JSON = 32 * 1024 * 1024
MAX_PHOTO = 60 * 1024 * 1024


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?")[0]
        icon = ICON_PATH.fullmatch(path)
        pet = PET_PATH.fullmatch(path)
        meow = MEOW_PATH.fullmatch(path)
        if path in ("/", "/index.html"):
            self.send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        elif icon and icon.group(1) in APPS:
            png = app_icon_png(icon.group(1))
            self.send(200, png, "image/png") if png else self.send(404, {"error": "no icon"})
        elif path == "/api/sessions":
            # The page passes its UI language; only demo data is localized server-side.
            self.send(200, collect("en" if "lang=en" in self.path else "zh"))
        elif path == "/api/pet":
            self.send(200, PET.editor())
        elif pet and pet.group(2) in agent_hub_pet.STATUSES:
            self.pet_strip(pet.group(2), draw=bool(pet.group(1)))
        elif meow and int(meow.group(1)) <= len(MEOWS):
            self.send(200, MEOWS[int(meow.group(1)) - 1].read_bytes(), "audio/mp4")
        elif path == "/api/ping":
            self.send(200, {"app": "agent-hub", "demo": DEMO, "desktop": DESKTOP})
        else:
            self.send(404, {"error": "not found"})

    def pet_strip(self, status, draw):
        """The current cat's strip, or (/pet/draw/) one drawn in the six colours given as ?coat=rrggbb-rrggbb-…"""
        if not draw:
            return self.send(200, PET.strip(status), "image/png")
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        coat = ["#" + c for c in query.get("coat", [""])[0].split("-")]
        if not agent_hub_pet.is_coat(coat):
            return self.send(400, {"error": "bad colours"})
        self.send(200, agent_hub_pet.strip(status, coat), "image/png")

    def do_POST(self):
        if self.path not in ("/api/open", "/api/seen", "/api/pin", "/api/enter", "/api/pet", "/api/pet/photo"):
            return self.send(404, {"error": "not found"})
        # Only accept same-origin requests so other web pages can't drive this.
        origin = self.headers.get("Origin", "")
        if origin and origin not in (f"http://{HOST}:{PORT}", f"http://localhost:{PORT}"):
            return self.send(403, {"error": "bad origin"})
        try:
            length = int(self.headers.get("Content-Length", 0))
        except ValueError:
            length = -1
        if not 0 <= length <= (MAX_PHOTO if self.path == "/api/pet/photo" else MAX_JSON):
            self.close_connection = True
            return self.send(413, {"error": "too large"})
        if self.path == "/api/pet/photo":
            photo = read_photo(self.rfile.read(length))
            return self.send(200, photo) if photo else self.send(422, {"error": "can't read this picture"})
        try:
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise TypeError
        except (ValueError, TypeError):
            return self.send(400, {"error": "bad request"})
        if self.path in ("/api/pin", "/api/enter"):
            return self.project_action(body)
        if self.path == "/api/pet":
            try:
                PET.save(body)
            except (ValueError, OSError) as e:
                return self.send(400, {"error": str(e)})
            return self.send(200, {"ok": True, "pet": PET.meta()})
        if DEMO:  # nothing to open or remember for made-up conversations
            return self.send(200, {"ok": True, "demo": True})
        try:
            app, sid = body["app"], str(body["id"])
            spec = APPS[app]
        except (ValueError, KeyError, TypeError):
            return self.send(400, {"error": "bad request"})
        if not re.fullmatch(spec["id"], sid):
            return self.send(400, {"error": "bad id"})
        STATE.mark(app, sid)
        if self.path == "/api/seen":
            return self.send(200, {"ok": True})
        url = link_for(app, sid)
        subprocess.run(["open", url], check=False)
        if "press" in spec:
            threading.Thread(target=press_link, args=(app, sid), daemon=True).start()
        self.send(200, {"ok": True, "url": url})

    def project_action(self, body):
        """Pin or unpin a folder as a current project (/api/pin), or open it in its app (/api/enter)."""
        folder = body.get("folder")
        if not isinstance(folder, str) or not folder.startswith("/") or "\x00" in folder:
            return self.send(400, {"error": "bad folder"})
        folder = os.path.normpath(folder)
        if self.path == "/api/enter":
            if DEMO:
                return self.send(200, {"ok": True, "demo": True})
            url = enter_project(folder)
            return self.send(200, {"ok": True, "url": url}) if url else self.send(404, {"error": "can't open"})
        if not body.get("pinned"):
            if DEMO:
                DEMO_PINS.pop(folder, None)
            else:
                STATE.pin(folder, None)
            return self.send(200, {"ok": True})
        app = body.get("app")
        if app not in enter_apps():
            return self.send(400, {"error": "bad app"})
        if not DEMO and not os.path.isdir(folder):
            return self.send(400, {"error": "no such folder"})
        name = str(body.get("name") or Path(folder).name)[:80]
        entry = {"name": name, "app": app}
        if DEMO:
            DEMO_PINS[folder] = entry
        else:
            STATE.pin(folder, entry)
        self.send(200, {"ok": True})


def running_hub(port):
    """True if a terminal Agent Hub is already answering on this port."""
    try:
        with urllib.request.urlopen(f"http://{HOST}:{port}/api/ping", timeout=1) as r:
            info = json.load(r)
            return info.get("app") == "agent-hub" and not info.get("desktop")
    except (OSError, ValueError):
        return False


def bind():
    """Bind the default port, or the next free one. Returns (server, port), or (None, port) when a hub is already running there."""
    for port in range(DEFAULT_PORT, DEFAULT_PORT + 20):
        try:
            return ThreadingHTTPServer((HOST, port), Handler), port
        except OSError:
            if running_hub(port):
                return None, port
    sys.exit(f"No free port between {DEFAULT_PORT} and {DEFAULT_PORT + 19}. Set AGENT_HUB_PORT to another number.")


# ---------------------------------------------------------------- notch island

_island_lock = threading.Lock()


def island_binary():
    """The island binary, compiled first if needed (first run, or after the source changes), or None.

    The desktop app ships it prebuilt next to its backend. From source it needs Xcode Command Line Tools and macOS 12+."""
    if getattr(sys, "frozen", False):
        bundled = Path(sys.executable).resolve().parent.parent / "agent-hub-island"
        return bundled if bundled.exists() else None
    major = int((platform.mac_ver()[0] or "0").split(".")[0])
    if sys.platform != "darwin" or major < 12 or not ISLAND_SRC.exists():
        return None
    with _island_lock:
        if ISLAND_BIN.exists() and ISLAND_BIN.stat().st_mtime >= ISLAND_SRC.stat().st_mtime:
            return ISLAND_BIN
        if subprocess.run(["xcode-select", "-p"], capture_output=True).returncode != 0:
            return None  # calling swiftc would pop the "install developer tools" dialog
        ICON_CACHE.mkdir(parents=True, exist_ok=True)
        built = subprocess.run(["xcrun", "swiftc", "-O", str(ISLAND_SRC), "-o", str(ISLAND_BIN)], capture_output=True, text=True)
        if built.returncode != 0:
            print("Notch island not built: Swift compile failed (" + (built.stderr.strip().splitlines() or ["?"])[-1] + ")", flush=True)
            return None
        return ISLAND_BIN


def start_island():
    """Start the notch island."""
    if "--no-island" in sys.argv:
        return
    binary = island_binary()
    if not binary:
        return
    proc = subprocess.Popen([str(binary), str(PORT), str(os.getpid())])
    atexit.register(proc.terminate)


_asked_accessibility = False
access_denied = None  # {"app", "at"} of the last press macOS refused for want of Accessibility access


def press_link(app, sid):
    """For an app whose link can't reach one conversation: press that conversation's own link in its window.

    Runs after the app's link has brought it forward. Needs Accessibility access for Agent Hub (or the
    terminal running it); macOS is asked once per run. Without it, the app just stays where its link left it."""
    bundle, path = APPS[app]["press"]
    press_in_app(bundle, path.format(id=sid))


def press_in_app(bundle, path):
    global _asked_accessibility, access_denied
    binary = island_binary()
    if not binary:
        return
    cmd = [str(binary), "--press-link", bundle, path]
    if not _asked_accessibility:
        _asked_accessibility = True
        cmd.append("--prompt")
    try:
        code = subprocess.run(cmd, timeout=10, capture_output=True).returncode
    except (OSError, subprocess.SubprocessError):
        return
    # The island shows this, or the click would seem to do nothing (see --press-link for the exit status).
    app = next((key for key, spec in APPS.items() if spec.get("press", ("",))[0] == bundle), "")
    access_denied = {"app": app, "at": now_ms()} if code == 2 else None


# ---------------------------------------------------------------- --check

def check():
    """Plain-text report of what was found, meant to be pasted into a GitHub issue."""
    print(f"Agent Hub check · macOS {platform.mac_ver()[0] or '?'} ({platform.machine()}) · Python {platform.python_version()}")
    counts = {}
    for key, spec in APPS.items():
        path, _ = find_bundle(key)
        info = bundle_info(path) if path else {}
        version = info.get("CFBundleShortVersionString", "?")
        print(f"\n{spec['name']}")
        print(f"  app:     {f'{path} (version {version})' if path else 'not found'}")
        if path:
            scheme = link_for(key, "x").split("://")[0]
            ok = scheme in bundle_schemes(path)
            print(f"  link:    {scheme}:// {'registered' if ok else 'NOT registered by this app'}")
            print(f"  icon:    {'ok' if find_icns(key) else 'not found (letter badge will be shown)'}")
        try:
            sessions = spec["reader"]()
        except SignedOut:
            print("  data:    not signed in")
            continue
        except FormatError as e:
            print(f"  data:    UNRECOGNIZED FORMAT: {e}")
            continue
        except Exception as e:
            print(f"  data:    ERROR {type(e).__name__}: {e}")
            continue
        by_status = {}
        for s in sessions:
            by_status[s["status"]] = by_status.get(s["status"], 0) + 1
        counts[key] = len(sessions)
        detail = ", ".join(f"{n} {st}" for st, n in sorted(by_status.items()))
        print(f"  data:    {len(sessions)} conversations" + (f" ({detail})" if detail else ""))
    if not any(counts.values()):
        print("\nNo conversations found. Start one in a supported app, or try: python3 agent_hub.py --demo")


def main():
    global PORT
    if "--check" in sys.argv:
        return check()
    if sys.platform != "darwin" and not DEMO:
        print("Agent Hub reads macOS apps' local data; on this system only --demo shows anything.")
    server, PORT = bind()
    url = f"http://{HOST}:{PORT}/"
    if server is None:
        print(f"Agent Hub is already running: {url}", flush=True)
        if "--no-open" not in sys.argv:
            webbrowser.open(url)
        return
    print(f"Agent Hub{' (demo)' if DEMO else ''}: {url}  (Ctrl+C to quit)", flush=True)
    if "--no-open" not in sys.argv:
        webbrowser.open(url)
    threading.Thread(target=start_island, daemon=True).start()  # the first compile takes a few seconds
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
