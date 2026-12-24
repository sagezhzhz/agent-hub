"""The pixel cat that acts out each status: it runs while an agent runs, eats when one has finished,
waves a paw when one needs you, and sleeps otherwise.

Each status is a strip: a PNG of square frames side by side. The dashboard and the notch island both
play strips, so a cat made from your own pictures (saved as strips by the page) works the same way.

Frames are drawn from small character grids. A letter names a part of the coat, and a coat gives each
part a colour, so one set of drawings covers every cat. Standard library only.
"""

import re
import struct
import zlib

SIZE = 24  # frame width and height in pixels
STATUSES = ("waiting", "unseen", "running", "idle")

# Parts of the coat a cat can colour, in the order the page sends them.
PARTS = ("base", "marks", "patch", "belly", "points", "eyes")
COATS = {
    #            base       marks      patch      belly      points     eyes
    "orange":  ("#f2a65a", "#d27a2c", "#f2a65a", "#fff1dc", "#f2a65a", "#2b2320"),
    "tabby":   ("#a9a39a", "#6d675f", "#a9a39a", "#f1ede6", "#a9a39a", "#23211f"),
    "black":   ("#3d3c45", "#3d3c45", "#3d3c45", "#4a4954", "#3d3c45", "#f3cf4e"),
    "tuxedo":  ("#3d3c45", "#3d3c45", "#3d3c45", "#ffffff", "#3d3c45", "#f3cf4e"),
    "white":   ("#fbf9f5", "#fbf9f5", "#fbf9f5", "#ffffff", "#fbf9f5", "#3f78b5"),
    "calico":  ("#fdf8ef", "#ee9a4d", "#4a4346", "#ffffff", "#ee9a4d", "#2b2320"),
    "siamese": ("#efe2cd", "#efe2cd", "#efe2cd", "#f8f0e2", "#6d5246", "#3a86c8"),
}

LETTERS = {"b": "base", "1": "marks", "2": "patch", "w": "belly", "x": "points", "o": "eyes"}
FIXED = {
    "n": "#e8788a", "i": "#f4a9b0", "k": "#2b2320",            # nose, inner ear, mouth
    "r": "#e2574c", "R": "#b93f39", "f": "#a8683a", "F": "#c98a50",  # bowl, food
    "!": "#f0a020", "z": "#7f9fd0", "s": "#b9b9b2",            # alert, snore, dust
}

HEAD = """
.x......x.
xix....xix
xxb1221bxx
bb1b22b1bb
bbbbbb2bbb
bobbbbbbob
bobbwwbbob
bbwwnnwwbb
.bwwwwwwb.
"""
# Rows replaced for closed eyes: content (eating) and asleep.
HAPPY = {5: "bbobbbbobb", 6: "bobowwobob"}
ASLEEP = {5: "bbbbbbbbbb", 6: "boobwwboob"}

BODY = """
.b11b11b22b.
bb1bb1bb2222
bbbbbbbbb22b
bbbbbbbbbbbb
.wwwwwwwwww.
"""

# Legs for each running frame, drawn under the body: (near pair, far pair); d is the shaded far side.
RUN = [
    ("""
..............
bb..........bb
xb...........x
""", """
dd..........dd
.d...........d
..............
"""),
    ("""
.bb.......bb..
.bb........bb.
.x..........x.
""", """
.dd......dd...
.d.......d....
..............
"""),
    ("""
...bb...bb....
....bb.bb.....
....x...x.....
""", """
.....dd.dd....
......d.d.....
..............
"""),
    ("""
..bb......bb..
.bb.......bb..
.x........x...
""", """
...dd...dd....
...d.....d....
..............
"""),
]
RUN_TAIL = ["""
xx....
.xb...
..bbb.
""", """
......
xxb...
.xbbb.
""", """
......
.xbb..
xxbbb.
""", """
.x....
xxb...
..bbb.
"""]

SIT = """
...bbbbb..
..bb22bbb.
..bbb2bbb.
.bbwwwwbb.
.bwwwwwwb.
bbwwwwwwbb
bbwwwwwwbb
bxxwbbwxxb
"""
SIT_TAIL = ["""
..x
..x
.bx
bb.
""", """
.x.
..x
.bx
bb.
"""]
ARM = ["""
xx
xx
bb
bb
""", """
.xx
.xx
bb.
bb.
"""]

CROUCH = """
....bbbbbb..
..b1bb1bb2b.
.b1bb1bb222b
bb1bb1bbb2bb
bbbbbbbbbbbb
bbbbbbbbbbbb
.xxbbbbbxxb.
"""
CROUCH_TAIL = ["""
.x.
xx.
xb.
.bb
""", """
x..
xx.
.xb
.bb
"""]
BOWL = """
.FfFfFf.
rrrrrrrr
.RrrrrR.
"""

LOAF = """
....bbbbbbb.....
..bb1bb1bb22b...
.bb1bb1bbb222b..
bb1bb1bbbbb22bb.
bbbbbbbbbbbbbbbb
bbbbbbbbbbbbbbbb
.xxxxxwwwwwwwbb.
"""
LOAF_LOW = """
................
...bbbbbbbbb....
.bb1bb1bbb22bb..
bb1bb1bbbb222bb.
bbbbbbbbbbb2bbbb
bbbbbbbbbbbbbbbb
.xxxxxwwwwwwwbb.
"""
ALERT = "!!\n!!\n!!\n..\n!!"
BIG_Z = "zzz\n..z\n.z.\nzzz"
SMALL_Z = "zz\n.z\nz.\nzz"
PUFF = ["ss.\n.s.", "s.s", "s.."]


def rows(grid):
    return [line for line in grid.splitlines() if line]


def head(swap=None):
    lines = rows(HEAD)
    for i, line in (swap or {}).items():
        lines[i] = line
    return "\n".join(lines)


def layer(*placed, outline=True):
    """Grids at (x, y) merged into one silhouette, which gets a single outline."""
    pixels = {}
    for grid, x, y in placed:
        for dy, line in enumerate(rows(grid)):
            for dx, c in enumerate(line):
                if c != "." and 0 <= x + dx < SIZE and 0 <= y + dy < SIZE:
                    pixels[x + dx, y + dy] = c
    if outline:
        for x, y in list(pixels):
            for spot in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                pixels.setdefault(spot, "#")
    return pixels


def scene(under, head_at, face=None, over=()):
    return {"under": under, "head": layer((head(face), *head_at)), "head_at": head_at, "over": list(over)}


def running():
    out = []
    for i, lift in enumerate((2, 0, 1, 1)):
        y = 14 - lift
        near, far = RUN[i]
        under = [layer((far, 1, y + 4)),
                 layer((RUN_TAIL[i], 0, y - 2), (near, 1, y + 5), (BODY, 2, y))]
        dust = [layer((PUFF[i - 1], 0, 21), outline=False)] if i else []
        out.append(scene(dust + under, (12, y - 6)))
    return out


def eating():
    out = []
    for i, dip in enumerate((0, 2, 3, 2, 3, 1)):
        under = [layer((CROUCH_TAIL[i // 3], 0, 14), (CROUCH, 1, 15))]
        crumbs = [layer(("f", 12 + 8 * (i % 2), 17), outline=False)] if dip == 2 else []
        out.append(scene(under, (12, 8 + dip), HAPPY, [layer((BOWL, 13, 19))] + crumbs))
    return out


def waving():
    out = []
    for i in range(4):
        up = i % 2
        under = [layer((SIT_TAIL[i // 2], 2, 16), (SIT, 5, 14))]
        over = [layer((ARM[up], 16, 10 + (not up)))]
        if i != 3:
            over.append(layer((ALERT, 20, 2), outline=False))
        out.append(scene(under, (5, 6), None, over))
    return out


def sleeping():
    out = []
    for i in range(4):
        low = i in (2, 3)
        under = [layer((LOAF_LOW if low else LOAF, 1, 15))]
        snore = [(SMALL_Z, 17, 8 - i)] if i < 3 else []
        if i:
            snore.append((BIG_Z, 20, 4 - i))
        out.append(scene(under, (11, 13 + low), ASLEEP, [layer(*snore, outline=False)] if snore else []))
    return out


SCENES = {"running": (running(), 10), "unseen": (eating(), 5), "waiting": (waving(), 4), "idle": (sleeping(), 1.5)}


# ---------------------------------------------------------------- colours and PNG

def rgb(hex_colour):
    return tuple(int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))


def is_coat(value):
    return (isinstance(value, (list, tuple)) and len(value) == len(PARTS)
            and all(isinstance(c, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", c) for c in value))


def mix(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def palette(coat):
    """Character -> RGB for a coat (six hex colours, in PARTS order)."""
    named = {part: rgb(c) for part, c in zip(PARTS, coat)}
    colours = {k: rgb(v) for k, v in FIXED.items()}
    colours.update({letter: named[part] for letter, part in LETTERS.items()})
    base = named["base"]
    light = (base[0] * 299 + base[1] * 587 + base[2] * 114) / 1000
    # The island is black and the page may be white, so a dark cat gets a lighter rim and others a darker one.
    colours["#"] = mix(base, (190, 190, 205), 0.42) if light < 90 else mix(base, (58, 40, 34), 0.72)
    colours["d"] = mix(base, (30, 24, 30), 0.28)
    return colours


def png(width, height, pixels):
    """RGBA PNG from a dict of (x, y) -> RGB."""
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        for x in range(width):
            c = pixels.get((x, y))
            raw += bytes((*c, 255)) if c else b"\0\0\0\0"

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def strip(status, coat, part="all"):
    """A status as a PNG strip. part "under" or "over" leaves the head out, for a photo to go in between."""
    scenes, _ = SCENES[status]
    colours = palette(coat)
    pixels = {}
    for i, s in enumerate(scenes):
        layers = {"under": s["under"], "over": s["over"]}.get(part, s["under"] + [s["head"]] + s["over"])
        for one in layers:
            for (x, y), c in one.items():
                if 0 <= x < SIZE and 0 <= y < SIZE:
                    pixels[i * SIZE + x, y] = colours[c]
    return png(SIZE * len(scenes), SIZE, pixels)


def meta():
    """status -> frame count, speed, and where the head sits in each frame."""
    return {st: {"frames": len(scenes), "fps": fps, "heads": [s["head_at"] for s in scenes]}
            for st, (scenes, fps) in SCENES.items()}
