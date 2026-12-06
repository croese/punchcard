"""Generate the punchcard pixel-art logo as an SVG.

Every pixel is one unit in the SVG grid, so the logo scales crisply to any size.
Edit GLYPHS, the CARD_* settings or the COLORS below and re-run:

    python3 make_logo.py            # writes punchcard-logo.svg next to this file
"""

import random
from pathlib import Path

# --- Pixel font -------------------------------------------------------------
# 4 columns wide, 9 rows tall: rows 0-1 ascender, 2-6 x-height, 7-8 descender.
GLYPHS = {
    "p": ["....", "....", "XXX.", "X..X", "X..X", "X..X", "XXX.", "X...", "X..."],
    "u": ["....", "....", "X..X", "X..X", "X..X", "X..X", ".XXX", "....", "...."],
    "n": ["....", "....", "XXX.", "X..X", "X..X", "X..X", "X..X", "....", "...."],
    "c": ["....", "....", ".XXX", "X...", "X...", "X...", ".XXX", "....", "...."],
    "h": ["X...", "X...", "XXX.", "X..X", "X..X", "X..X", "X..X", "....", "...."],
    "a": ["....", "....", ".XX.", "...X", ".XXX", "X..X", ".XXX", "....", "...."],
    "r": ["....", "....", "X.XX", "XX..", "X...", "X...", "X...", "....", "...."],
    "d": ["...X", "...X", ".XXX", "X..X", "X..X", "X..X", ".XXX", "....", "...."],
}
WORD = "punchcard"
LETTER_GAP = 1  # in font pixels
FONT_SCALE = 2  # each font pixel is FONT_SCALE x FONT_SCALE grid cells

# --- Punch card (sits behind the first two letters) -------------------------
# All card measurements are in grid cells; the letters start at (0, 0).
CARD_X, CARD_Y = -9, -2
CARD_W, CARD_H = 29, 22
CARD_CUT = 5  # size of the clipped top-left corner (staircase)
# Holes are left unpainted so the page background shows through, like real holes.
# They are 1 wide x 2 tall, on a 2-column x 3-row pitch, like a real card's grid.
HOLE_COL_PITCH, HOLE_ROW_PITCH = 2, 3
HOLE_SEED = 1928  # change for a different hole pattern

SHADOW_OFFSET = (1, 1)
PAD = 2

COLORS = {
    "ink_light": "#1f3354",  # letters on a light page
    "ink_dark": "#f2ead8",  # letters on a dark page
    "ink_on_card": "#1f3354",  # letters where they cross the card (always dark)
    "shadow": "#c8553d",
    "card": "#ecdcb0",
    "card_edge": "#b8955a",
}


def letter_pixels() -> set[tuple[int, int]]:
    k = FONT_SCALE
    pixels: set[tuple[int, int]] = set()
    x0 = 0
    for ch in WORD:
        rows = GLYPHS[ch]
        for y, row in enumerate(rows):
            for x, cell in enumerate(row):
                if cell == "X":
                    for dy in range(k):
                        for dx in range(k):
                            pixels.add(((x0 + x) * k + dx, y * k + dy))
        x0 += len(rows[0]) + LETTER_GAP
    return pixels


def card_holes() -> set[tuple[int, int]]:
    rng = random.Random(HOLE_SEED)
    slots_y = list(range(2, CARD_H - 3, HOLE_ROW_PITCH))
    holes: set[tuple[int, int]] = set()
    for cx in range(2, CARD_W - 2, HOLE_COL_PITCH):
        for top in rng.sample(slots_y, rng.choice((1, 2, 2, 3))):
            if cx + top < CARD_CUT + 2:  # keep clear of the clipped corner
                continue
            holes |= {(cx, top), (cx, top + 1)}
    return holes


def card_pixels() -> tuple[set[tuple[int, int]], set[tuple[int, int]], set[tuple[int, int]]]:
    """Return (fill, edge, outline) pixel sets for the card; outline ignores holes."""
    inside: set[tuple[int, int]] = set()
    for cy in range(CARD_H):
        for cx in range(CARD_W):
            if cx + cy < CARD_CUT:  # clipped corner
                continue
            inside.add((cx, cy))
    edge = {
        (cx, cy)
        for (cx, cy) in inside
        if any((cx + dx, cy + dy) not in inside for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)))
    }
    holes = card_holes()
    fill = inside - edge - holes

    def shift(cells: set[tuple[int, int]]) -> set[tuple[int, int]]:
        return {(x + CARD_X, y + CARD_Y) for x, y in cells}

    return shift(fill), shift(edge), shift(inside)


def runs(pixels: set[tuple[int, int]], ox: int, oy: int) -> str:
    """Merge horizontal runs of pixels into a single SVG path."""
    parts = []
    for y in sorted({p[1] for p in pixels}):
        xs = sorted(x for x, yy in pixels if yy == y)
        start = prev = xs[0]
        for x in [*xs[1:], None]:
            if x is not None and x == prev + 1:
                prev = x
                continue
            parts.append(f"M{start + ox} {y + oy}h{prev - start + 1}v1h-{prev - start + 1}z")
            if x is not None:
                start = prev = x
    return "".join(parts)


def build() -> str:
    letters = letter_pixels()
    card_fill, card_edge, card_outline = card_pixels()
    sx, sy = SHADOW_OFFSET
    shadow = {(x + sx, y + sy) for x, y in letters} - letters

    everything = letters | shadow | card_fill | card_edge
    min_x = min(x for x, _ in everything)
    min_y = min(y for _, y in everything)
    max_x = max(x for x, _ in everything)
    max_y = max(y for _, y in everything)
    ox, oy = PAD - min_x, PAD - min_y
    w, h = max_x - min_x + 1 + 2 * PAD, max_y - min_y + 1 + 2 * PAD

    c = COLORS
    svg_attrs = (
        f'xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" '
        f'width="{w * 6}" height="{h * 6}" shape-rendering="crispEdges" '
        'role="img" aria-label="punchcard"'
    )
    return f"""<svg {svg_attrs}>
  <title>punchcard</title>
  <style>
    .ink {{ fill: {c["ink_light"]}; }}
    @media (prefers-color-scheme: dark) {{ .ink {{ fill: {c["ink_dark"]}; }} }}
  </style>
  <defs>
    <clipPath id="on-card"><path d="{runs(card_outline, ox, oy)}"/></clipPath>
  </defs>
  <path fill="{c["card"]}" d="{runs(card_fill, ox, oy)}"/>
  <path fill="{c["card_edge"]}" d="{runs(card_edge, ox, oy)}"/>
  <path fill="{c["shadow"]}" d="{runs(shadow, ox, oy)}"/>
  <path class="ink" d="{runs(letters, ox, oy)}"/>
  <path fill="{c["ink_on_card"]}" clip-path="url(#on-card)" d="{runs(letters, ox, oy)}"/>
</svg>
"""


if __name__ == "__main__":
    out = Path(__file__).with_name("punchcard-logo.svg")
    out.write_text(build())
    print(f"wrote {out}")
