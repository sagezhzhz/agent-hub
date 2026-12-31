# Agent Hub

[中文说明](README.zh-CN.md)

One local dashboard for every AI agent conversation running in your **desktop apps** — Codex (ChatGPT app), Claude, Grok Bot, WorkBuddy, Cursor cloud agents and Antigravity — with click-to-jump back into the exact conversation.

When you have a dozen agents working across three apps, it's hard to tell which one is waiting for you, which just finished, and which is still running. Agent Hub reads each app's local data, sorts every conversation onto a status board, and opens the right conversation in the right app when you click a card.

## Download the macOS app

**[Download Agent Hub 1.0.12 for Apple Silicon (.dmg)](https://github.com/sagezhzhz/agent-hub/releases/download/v1.0.12/Agent-Hub-1.0.12-macOS-arm64.dmg)** · [All releases](https://github.com/sagezhzhz/agent-hub/releases/latest)

Requires an **Apple Silicon (M-series) Mac running macOS 13 or later**. Open the DMG, drag **Agent Hub** into **Applications**, and launch it. Python, Xcode and a terminal are not needed. The app opens its own window, includes the notch island, and keeps running in the background when you close the window (click its Dock icon to bring it back). Press `⌘Q` to quit it and stop its background service.

From 1.0.3 on, Agent Hub updates itself (or choose Agent Hub → 检查更新… to check now). This release is **Developer ID signed and Apple-notarized**, with a notarization ticket attached to the DMG. Quit the previous version before replacing it; local read-state data is preserved. Intel and Windows installers are not included. See the [release notes and SHA-256 checksum](https://github.com/sagezhzhz/agent-hub/releases/tag/v1.0.12) and [desktop build instructions](desktop/README.md).

![Status board with four columns: needs you, just finished, running, recent](docs/status-board.png)

<img src="docs/sidebar.png" alt="Narrowed into a sidebar, the columns stack into one list" width="300" align="right">

Narrow the window and it turns into a single stacked list, so it can sit beside your agent app.

*Screenshots use the built-in demo data.*

<br clear="right">


## Features

- **Status board** — four columns: *Needs you* → *Just finished* (not opened yet) → *Running* → *Recent*.
- **Project board** — Codex and Claude sessions from the same folder grouped together; Grok bots grouped by their team.
- **Current projects** — star a folder on the project board to keep it in a row at the top, even when nothing is running there. Click it to jump in: Claude starts a new session in that folder, Antigravity opens the project's latest conversation, Cursor opens the folder, and Codex (whose links can't name a folder) opens a new thread. The ⋯ menu changes the app or removes the project.
- **Click to jump** — opens the conversation in its own app via the app's URL scheme (`codex://`, `claude://`, `grokbot://`, `workbuddy-ai://`, `cursor://`, `antigravity://`).
- **Fits a sidebar** — 4 columns when wide, 2×2 at half screen, a single stacked column when narrowed beside your agent app.
- **Notch island** — a Dynamic Island–style strip around the MacBook notch (top of the menu bar on other Macs) shows how many agents need you, pops open when one starts waiting or finishes, and lists them on hover; click a row to jump in. Prebuilt in the desktop app; when running from source, it needs Xcode Command Line Tools and macOS 12+ and is compiled once on first launch.
- **Status cat** — a pixel cat acts out each status on the board and in the island: it meows when an agent needs you; eats, washes and stretches when one has finished; gallops and chases yarn while one is running; and curls up on its cushion otherwise. Pick a built-in coat, or click **Cat** and choose a photo of your own: you get a pixel cat in its colours. You can also use your own picture or GIF for any status, or turn the cat off. When a conversation needs you, the island meows (a real cat, recorded); you can switch that off under **Cat**. Photos are processed on your Mac. Cutting the cat out of its background needs macOS 14+.
- **Keyboard** — arrows to move, `Enter` to open, `Space` to peek at the last message, `U` to mark as viewed, `/` to search.
- **Real app icons** — each card shows the app's own logo and name, taken from the apps installed on your Mac.
- **Private and read-only** — everything stays on your Mac. It never modifies the apps' data and makes no network requests.
- **English and Chinese** — follows your system language; add `?lang=en` or `?lang=zh` to the URL to switch.
- **No dependencies** — plain Python (standard library only) and one HTML page. Light and dark mode.

## Requirements for running from source

- macOS
- Python 3.8+ (the one that ships with Xcode Command Line Tools works)
- One or more of:
  - **ChatGPT desktop app** with Codex (reads `~/.codex`)
  - **Claude desktop app**, Code tab sessions (reads `~/Library/Application Support/Claude/claude-code-sessions`)
  - **Grok Bot desktop app** (reads `~/Library/Application Support/Grok Bot`)
  - **WorkBuddy desktop app** (reads `~/.workbuddy-ai`, or `~/.workbuddy` for the China edition)
  - **Cursor** cloud agents from the Agents window (reads Cursor's cached agent list in `~/Library/Application Support/Cursor`). Local editor chats aren't listed yet.
  - **Antigravity desktop app** (reads `~/.gemini/antigravity`)

Apps you don't have are simply skipped.

## Run from source

```bash
git clone https://github.com/sagezhzhz/agent-hub.git
cd agent-hub
python3 agent_hub.py
```

Your browser opens `http://127.0.0.1:47321`. Keep the terminal open while you use it; `Ctrl+C` quits.

You can also double-click **`启动 Agent Hub.command`** in Finder. The first time, macOS may ask you to confirm opening it: right-click → Open.

Options:

- `python3 agent_hub.py --check` — list what was found for each app (install location, version, link, number of conversations) and exit
- `AGENT_HUB_PORT=8000 python3 agent_hub.py` — start from another port (if a port is busy, the next free one is used; if Agent Hub is already running, it just opens that one)
- `python3 agent_hub.py --no-open` — don't open the browser automatically
- `python3 agent_hub.py --no-island` — don't show the notch island
- `python3 agent_hub.py --demo` — show made-up sample conversations instead of reading your apps (nothing is opened or saved); handy for a first look or for screenshots

## How statuses are worked out

| Status | Codex | Claude | Grok Bot | WorkBuddy | Cursor | Antigravity |
|---|---|---|---|---|---|---|
| Running | last turn started and not finished | you sent a message and the turn hasn't ended | — | task is planning or working | agent is creating or running | agent is working |
| Needs you | not available in Codex's local data | session is waiting for input or confirmation | bot is awaiting your reply | task is waiting for your input | agent is waiting for you to act | it asked you a question (a question card, or a reply ending in a question that you haven't opened yet, within 24 h), or is waiting for your approval or review |
| Just finished | finished after you last opened it from Agent Hub | finished after you last focused it in Claude | unread messages, or activity after you last viewed it | completed after you last opened it from Agent Hub | unread, or new activity after you last read it | marked unread, or changed after you last viewed it in Antigravity |

Agent Hub remembers which finished conversations you opened (or marked with `U`) in `agent_hub_state.json` next to the script. A cat you choose is saved in `agent_hub_cat/` beside it; of your photo, only the finished cat pictures are kept. Besides that, it only writes a cached PNG of each app's icon to `~/Library/Caches/agent-hub`. On first launch only the last 6 hours count as "just finished", so your history doesn't flood the column.

The desktop app stores its viewed-state file in `~/Library/Application Support/Agent Hub/`, separate from the app bundle so it survives updates. Desktop logs are available from **Agent Hub → 打开日志 (Open log)** in the menu bar.

## Troubleshooting

Run the self-check first:

```bash
python3 agent_hub.py --check
```

| What you see | What it means |
|---|---|
| `app: not found` | The app isn't installed, or Spotlight can't find it. Its conversations can still be listed; only the icon falls back to a letter. |
| `data: 0 conversations` | Nothing to show yet, or the app keeps its data somewhere else in your version. |
| `UNRECOGNIZED FORMAT` | The app changed how it stores conversations. The rest of the dashboard still works; please open an issue with the check output. |
| `link: … NOT registered` | Clicking a card won't reach that app. Usually a different edition of the app; please open an issue. |
| The page shows "Couldn't read …" | Same as `UNRECOGNIZED FORMAT`, shown in the dashboard. |
| Double-clicking the `.command` file is blocked | Right-click it → Open, once. |

When something's wrong, [open an issue](https://github.com/sagezhzhz/agent-hub/issues/new/choose) and paste the `--check` output. It contains app versions, install locations and conversation counts, not titles or content.

## Adding another app

Each app is one reader function plus one entry in `APPS` in `agent_hub.py`; the page picks it up automatically. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Limitations

- Antigravity has no link to a single conversation, so Agent Hub brings Antigravity forward and presses that conversation in its sidebar. This needs Accessibility access for Agent Hub (System Settings → Privacy & Security → Accessibility; for a source run, the terminal running it), which macOS asks for on the first click. Without it, the island says so and links to the setting. Without it, or when the conversation isn't in the sidebar (collapsed project, behind "Show More"), Antigravity just comes to the front.
- These apps don't publish an API for this. Agent Hub reads their local storage formats, which can change with any app update; when that happens a column may go empty until the reader is updated. Issues and PRs welcome.
- Claude chat conversations live in the cloud, so only Claude **Code** sessions are listed.
- Codex doesn't record "waiting for approval" locally, so Codex sessions never appear under *Needs you*.
- Codex has no reliable local read marker, so "viewed" only counts opens made through Agent Hub.

## Security

The server listens on `127.0.0.1` only. The page can only ask it to open a conversation by app and id; the server validates the id and builds the deep link itself, and rejects requests from other origins.

## Not affiliated

Agent Hub is an independent project and is not affiliated with or endorsed by OpenAI, Anthropic, xAI, Tencent, Anysphere or Google. Product names are used only to describe compatibility. The app bundles no third-party logos: the icons you see are read at runtime from the apps installed on your Mac (a letter badge is shown if an app isn't installed). The landing page under `site/` shows these apps' icons only to describe compatibility.

## License

[Apache-2.0](LICENSE)
