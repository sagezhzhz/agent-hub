"""The pixel cat that acts out each status, a few acts in a row: it strolls, gallops and chases yarn while an
agent runs; eats, washes and stretches when one has finished; meows when one needs you; and
sleeps on its cushion otherwise.

Each status is a strip: a PNG of square frames side by side. The dashboard and the notch island both
play strips, so a cat made from your own pictures (saved as strips by the page) works the same way.

Frames are drawn from small character grids. A letter names a part of the coat, and a coat gives each
part a colour, so one set of drawings covers every cat. Standard library only.
"""

import math
import re
import struct
import zlib

SIZE = 24  # frame width and height in pixels
STATUSES = ("waiting", "unseen", "running", "idle")

# Parts of the coat a cat can colour, in the order the page sends them.
PARTS = ("base", "marks", "patch", "belly", "points", "eyes", "paws")
COATS = {
    #            base       marks      patch      belly      points     eyes       paws
    "orange":  ("#f7ae5c", "#c9713a", "#f7ae5c", "#ffc57f", "#de8a48", "#1a0f18", "#de8a48"),
    "tabby":   ("#a9a39a", "#6d675f", "#a9a39a", "#f1ede6", "#a9a39a", "#23211f", "#a9a39a"),
    "black":   ("#3d3c45", "#3d3c45", "#3d3c45", "#4a4954", "#3d3c45", "#f3cf4e", "#3d3c45"),
    "tuxedo":  ("#3d3c45", "#3d3c45", "#3d3c45", "#ffffff", "#3d3c45", "#f3cf4e", "#3d3c45"),
    "white":   ("#fbf9f5", "#fbf9f5", "#fbf9f5", "#ffffff", "#fbf9f5", "#3f78b5", "#fbf9f5"),
    "calico":  ("#fdf8ef", "#ee9a4d", "#4a4346", "#ffffff", "#ee9a4d", "#2b2320", "#ee9a4d"),
    "siamese": ("#efe2cd", "#efe2cd", "#efe2cd", "#f8f0e2", "#6d5246", "#3a86c8", "#6d5246"),
}

LETTERS = {"b": "base", "1": "marks", "2": "patch", "w": "belly", "x": "points", "o": "eyes", "p": "paws"}
FIXED = {
    "k": "#1a0f18", "t": "#f85e5e", "T": "#d94030",            # open mouth, tongue
    "r": "#e2574c", "R": "#b93f39", "q": "#f58a7c", "F": "#c98a50",  # bowl, food
    "u": "#5f8fc4", "U": "#456f9f", "y": "#9cc0e4",            # cushion, ball of yarn
    "!": "#f0a020", "v": "#ef6f86", "z": "#7f9fd0", "Z": "#a9bde0", "s": "#b9b9b2", "S": "#d3d3cd",  # alert, heart, snore, dust
}
# Worked out from the coat in palette(): # outline, l closed eyes, D softer line between parts of the cat,
# d shade.

HEAD = """
xb...bx
x1bbb1x
b1b1b2b
bbobobb
bbobobb
b1www1b
"""
# Rows of the head that change with the mood.
LEFT = {3: "bobobbb", 4: "bobobbb"}
RIGHT = {3: "bbbobob", 4: "bbbobob"}
BLINK = {3: "bbbbbbb", 4: "bllbllb"}
HAPPY = {3: "blbbblb", 4: "lblblbl"}
MEOW = {2: "bbobobb", 3: "bbobobb", 4: "b1bbb1b", 5: "bbktkbb"}
MEOW_WIDE = {2: "bllbllb", 3: "bbbbbbb", 4: "bbkkkbb", 5: "bbtttbb"}   # eyes shut, putting its all into it
YAWN = {2: "blbbblb", 3: "bkkkkkb", 4: "bkkkkkb", 5: "btttTTb"}
TWITCH = {0: ".b...bx"}
LICK = {**BLINK, 5: "b1wtw1b"}


def rows(grid):
    return [line for line in grid.splitlines() if line]


def art(grid, x, y):
    """A character grid as pixels at (x, y)."""
    return {(x + dx, y + dy): c for dy, line in enumerate(rows(grid)) for dx, c in enumerate(line) if c != "."}


def limb(points, tip=1, skin="b", end="x", thick=1):
    """A leg, arm or tail: a line through the points, whose last `tip` steps are `end`."""
    spots = []
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        n = max(1, round(max(abs(x1 - x0), abs(y1 - y0))))
        spots += [(math.floor(x0 + (x1 - x0) * t / n + 0.5), math.floor(y0 + (y1 - y0) * t / n + 0.5)) for t in range(n + 1)]
    spots = list(dict.fromkeys(spots))
    return {(x + dx, y): end if i >= len(spots) - tip else skin for i, (x, y) in enumerate(spots) for dx in range(thick)}


def tail_of(*points):
    """A tail with rings."""
    return {at: "1" if i % 3 == 2 else c for i, (at, c) in enumerate(limb(points).items())}


def layer(*parts, outline=True):
    """Parts merged into one silhouette, which gets a single outline."""
    pixels = {}
    for part in parts:
        pixels.update({at: c for at, c in part.items() if 0 <= at[0] < SIZE and 0 <= at[1] < SIZE})
    if outline:
        for x, y in list(pixels):
            for spot in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                pixels.setdefault(spot, "#")
    return pixels


def bare(grid, x, y):
    return layer(art(grid, x, y), outline=False)


def head(x, y, mood=None):
    lines = rows(HEAD)
    for i, line in (mood or {}).items():
        lines[i] = line
    return layer(art("\n".join(lines), x, y))


def scene(under, head_at=None, mood=None, over=()):
    """One frame, as layers from back to front. No head_at: the head is part of the body drawing."""
    return [*under, *([head(*head_at, mood)] if head_at else []), *over]


HEART = "v.v\nvvv\n.v."
ALERT = "!!\n!!\n!!\n..\n!!"
BIG_Z = "zzz\n..z\n.z.\nzzz"
SMALL_Z = "zz\n.z\nz.\nzz"
PUFF = ["ss\nsS", "Ss.\n.sS", "S.S", "S"]

# ---------------------------------------------------------------- running: a stroll, a gallop, a leap at the yarn

SIDE = """
bb1b1b1bbbb
bb1b1b12bbb
bbbbbb22bbb
.dwwwwwwbb.
"""
YARN = [".uy.\nuyuu\nUuyu\n.UU.", ".uu.\nyuuu\nuyUu\n.UU."]

# Paws of a gallop, measured from the body: hind leg, front leg, and how high the body is off the ground.
GALLOP = [
    (((1, 3), (-2, 5)), ((9, 3), (13, 5)), 2),      # stretched out in the air
    (((1, 3), (-1, 5)), ((9, 3), (11, 6)), 1),      # front paws reach the ground
    (((1, 3), (2, 5)), ((9, 3), (8, 6)), 0),
    (((1, 3), (5, 5)), ((9, 3), (6, 5)), 1),        # gathered up
    (((1, 3), (3, 6)), ((9, 3), (9, 5)), 0),        # hind paws reach the ground
    (((1, 3), (0, 6)), ((9, 3), (12, 4)), 1),       # and push off
]


def side_cat(x, y, hind, front, tail, mood=None, over=(), behind=(), nod=0):
    """The cat from the side. hind and front are (near leg, far leg)."""
    def leg(points, skin="b", end="p"):
        return limb([(x + px, y + py) for px, py in points], 1, skin, end, 2)
    far = layer(leg(hind[1], "d", "d"), leg(front[1], "d", "d"))
    near = layer(tail_of(*[(x + px, y + py) for px, py in tail]), leg(hind[0]), leg(front[0]), art(SIDE, x, y))
    return scene([*behind, far, near], (x + 6, y - 4 + nod), mood, over)


def running():
    out = []
    ground = 15   # where the body is when the paws are on the ground

    def gallop(i, over=()):
        hind, front, up = GALLOP[i % 6]
        far_hind, far_front, _ = GALLOP[(i - 1) % 6]
        tail = [(0, 0), (-2, -1), (-3, (-3, -2, -1, -1, -2, -3)[i % 6])]
        since = (i - 5) % 6
        dust = [bare(PUFF[since], max(0, 2 - since), 20 - since // 2)] if since < 4 else []
        return side_cat(4, ground - up, (hind, far_hind), (front, far_front), tail, over=over, behind=dust, nod=up == 0)

    out += [gallop(i) for i in range(18)]
    for i in range(12):        # a ball of yarn rolls in from ahead and keeps just out of reach
        x = max(20, 24 - i // 2)
        out.append(gallop(i, [layer(art(YARN[i // 2 % 2], x, 18 - (0, 1, 2, 2, 1, 0)[i % 6]))]))
    tuck = ((1, 3), (3, 5)), ((9, 3), (8, 5))
    stretch = ((1, 3), (-2, 5)), ((9, 3), (13, 5))
    for i, up in enumerate((-1, -1, 3, 6, 7, 6, 3, 0)):   # crouch, spring, land; the ball slips away underneath
        hind, front = tuck if i in (0, 1, 7) else stretch
        tail = [(0, 0), (-2, -1), (-3, -4 if i < 2 else 1 if i < 5 else -3)]
        ball = 20 - max(0, i - 1) * 4
        out.append(side_cat(4, ground - up, (hind, hind), (front, front), tail, over=[layer(art(YARN[i % 2], ball, 18))] if ball > -4 else []))
    for i in range(16):        # a proud stroll, tail up
        step = i // 2 % 4
        swing = (1, 0, -1, 0)[step]
        near, far = ((1, 3), (1 + swing, 6)), ((1, 3), (3 - swing, 6))
        near_front, far_front = ((9, 3), (8 - swing, 6)), ((9, 3), (9 + swing, 6))
        tail = [(0, 0), (-1, -2), (-1 - (step == 1), -5), (-(step < 2), -6)]
        out.append(side_cat(5, ground, (near, far), (near_front, far_front), tail, HAPPY if 4 <= i < 12 else None, nod=step % 2))
    return out


# ---------------------------------------------------------------- sitting, for several of the acts

SIT = """
..bwwwb..
.b1www1b.
.b1www12b
b1bwwwb22
bbbwwwbbb
bpppDpppb
"""


def sit(sway=0):
    tail = tail_of((7, 21), (4, 21), (3, 20 - sway), (3 - sway, 19 - sway))
    return [layer(tail, art(SIT, 7, 16))]


# ---------------------------------------------------------------- waiting: meows until you come

def meowing():
    """Two short meows and a long one, with a look around and a blink in between."""
    out = []

    def add(mood=None, lift=0):
        i = len(out)
        alert = bare(ALERT, 20, 4 if lift else 5)
        out.append(scene(sit(i // 4 % 2), (8, 10 - lift), mood, [alert]))

    def meow(length):
        add(MEOW)
        for _ in range(length):
            add(MEOW_WIDE, 1)
        add(MEOW)

    for pause, length in (((None, None), 2), ((None, None), 2), ((None, LEFT, LEFT, LEFT, None, BLINK, None), 5),
                          ((None, None, RIGHT, RIGHT, RIGHT, None, BLINK), 0)):
        for mood in pause:
            add(mood)
        if length:
            meow(length)
    return out


# ---------------------------------------------------------------- unseen: a meal, a wash, a stretch, a purr

CROUCH = """
...b1b1bb..
.bb1b1b12bb
bb1b1b1b22b
bbbbbbbb2bb
bbbbbbbbbbb
.pppddddpp.
"""
BOWL = """
.FFFFFF.
rqqrrrrr
.rrrrrR.
"""
STRETCH = """
.......b1bbb
.....bb1b1bb
..bbbb1b1bbb
bbbbbbbb1bbb
bbbbb..ddbbb
pppp....dbpp
"""


def eating():
    out = []
    for i in range(18):
        dip = (2, 3, 3, 2, 3, 3, 2, 3, 3, 1, 1, 1, 2, 3, 3, 2, 3, 3)[i]
        sway = (0, 0, 1, 1, 1, 0)[i % 6]
        over = [layer(art(BOWL, 14, 19))]
        if dip == 3 and i % 3 == 1:
            over.append(layer({(13 if i % 2 else 22, 16): "F"}, outline=False))
        under = [layer(tail_of((3, 19), (1, 17), (1 + sway, 14)), art(CROUCH, 2, 16))]
        out.append(scene(under, (12, 11 + dip), HAPPY if dip == 1 else BLINK, over))
    for i in range(14):        # washing: lick the paw, rub the ear
        rub = i % 7 >= 4
        paw = (14, 11 + i % 2) if rub else (12, 15 + (i % 2))
        arm = layer(limb([(15, 18), (15, 15), paw] if rub else [(15, 18), paw], 0, thick=2), art("pp\npp", *paw))
        out.append(scene(sit(i // 4 % 2), (8 - rub, 10 + (i % 2 and not rub)), BLINK if rub else LICK, [arm]))
    for i in range(12):        # front paws out, rump in the air, a wide yawn
        deep = 2 <= i < 10
        tail = tail_of((18, 15), (19, 13), (19 + (i // 3 % 2), 10))
        out.append(scene([layer(tail, art(STRETCH, 7, 16))], (6, 12 + deep), YAWN if 3 <= i < 9 else BLINK, []))
    for i in range(12):        # sits purring, hearts float up
        hearts = [bare(HEART, 18 + (i // 3 % 2), 11 - i)] if i < 10 else []
        out.append(scene(sit(i // 3 % 2), (8, 10 + (i // 3 % 2)), HAPPY, hearts))
    return out


# ---------------------------------------------------------------- idle: curled up, then a nap on the belly

CUSHION = """
.uyuuuuuuuuuuuuu.
uuuuuuuuuuuuuuuuU
.UUUUUUUUUUUUUUU.
"""
CURL = """
....b11b11....
..1bbbbbbbb1..
.bbDDbb11b221.
1bbDwD11bb222b
b1bbbbD1bb22b1
bb11bDbD1bbbbb
Db11bDbD1bbbb1
wbbbbb1D111bbb
.bDDb1D11Dbb1.
..1b1DDDb1b1..
"""
LIE = """
...bb1b1bb...
.bbb1b1b12bb.
bbbb1b1b222bb
pppbbbbbb2bbb
"""


def sleeping():
    out = []
    bed = layer(art(CUSHION, 3, 19))

    def snore(i):
        drawn = {}
        for start in (0, 6):    # two z's on the way up
            age = (i - start) % 12
            if age < 8:
                shape = "Z" if age < 2 else SMALL_Z if age < 5 else BIG_Z
                drawn.update(art(shape, 18 + age // 4 + age % 2, 9 - age))
        return layer(drawn, outline=False)

    for i in range(24):        # a ball that breathes
        body = rows(CURL)
        if i % 6 >= 3:
            del body[4]
        out.append(scene([bed, layer(art("\n".join(body), 4, 19 - len(body)))], over=[snore(i)]))

    def lie(mood, up, swing, over=()):
        tail = tail_of((17, 18), (19, 18), (20, 20), (20 - swing, 22))
        out.append(scene([bed, layer(tail, art(LIE, 6, 15))], (4, 12 - up), mood, over))

    lie(BLINK, 1, 0)
    for i in range(3):
        lie(YAWN, 2, i % 2)
    for mood in (None, None, LEFT, LEFT, BLINK, {**RIGHT, **TWITCH}, RIGHT, {**RIGHT, **TWITCH}, None, BLINK, None, BLINK):
        lie(mood, 2, len(out) // 2 % 2)
    for i in range(12):        # nods off again, chin on its paws
        lie({**BLINK, **(TWITCH if i == 7 else {})}, 0, i // 3 % 2, [snore(i)])
    return out


SCENES = {"running": (running(), 12), "unseen": (eating(), 7), "waiting": (meowing(), 8), "idle": (sleeping(), 4)}

# ---------------------------------------------------------------- colours and PNG

def rgb(hex_colour):
    return tuple(int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))


def upgrade(coat):
    """A coat saved before paws had their own colour: they shared the ears'."""
    return [*coat, coat[4]] if isinstance(coat, list) and len(coat) == 6 else coat


def is_coat(value):
    return (isinstance(value, (list, tuple)) and len(value) == len(PARTS)
            and all(isinstance(c, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", c) for c in value))


def mix(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def palette(coat):
    """Character -> RGB for a coat (hex colours, in PARTS order)."""
    named = {part: rgb(c) for part, c in zip(PARTS, coat)}
    colours = {k: rgb(v) for k, v in FIXED.items()}
    colours.update({letter: named[part] for letter, part in LETTERS.items()})
    base = named["base"]
    light = (base[0] * 299 + base[1] * 587 + base[2] * 114) / 1000
    # The island is black and the page may be white, so a dark cat gets a lighter rim and others a darker one.
    colours["#"] = mix(base, (190, 190, 205), 0.42) if light < 90 else mix(base, (16, 10, 22), 0.92)
    colours["D"] = mix(base, colours["#"], 0.6)
    colours["d"] = mix(base, (30, 24, 30), 0.28) if light < 90 else mix(base, colours["#"], 0.22)
    colours["l"] = mix(base, (225, 225, 235), 0.75) if light < 90 else colours["#"]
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


SOFT = set("b12wxpdD")  # fur


def strip(status, coat):
    """A status as a PNG strip."""
    scenes, _ = SCENES[status]
    colours = palette(coat)
    drawn = {}
    for i, s in enumerate(scenes):
        for one in s:
            for (x, y), c in one.items():
                if 0 <= x < SIZE and 0 <= y < SIZE:
                    at = i * SIZE + x, y
                    # One part of the cat in front of another: a softer line than the one around the whole cat.
                    soft = c == "#" and drawn.get(at, "#") in SOFT
                    drawn[at] = "D" if soft else c
    return png(SIZE * len(scenes), SIZE, {at: colours[c] for at, c in drawn.items()})


def meta():
    """status -> frame count and speed."""
    return {st: {"frames": len(scenes), "fps": fps}
            for st, (scenes, fps) in SCENES.items()}
