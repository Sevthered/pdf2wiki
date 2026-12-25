# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Read a code box from the text layer of the PDF: the characters, and from their positions the
spaces, the line breaks, the blank lines and the indentation.

MinerU says where the code is. This module says what is written there. It reads glyph by glyph,
because a PDF can place each part of a line by position and draw no spaces."""

from __future__ import annotations

import itertools
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from statistics import median
from typing import Any, NamedTuple

from .merge import (
    CALLOUT,
    CAPTION,
    COMMENT_START,
    INVISIBLE,
    LINENUM,
    MONO_FONT,
    SPACES,
    _equal_width_fonts,
)

RAISED = frozenset("*_^")  # a font can draw these on a baseline of their own
LINENUM_DIGITS = re.compile(r"^\s*\d{1,4}(?=\s|$)")
BLANK_GAP = 1.55  # a gap of more than this many line pitches holds a blank line
MAX_BLANK = 2  # a larger gap is a picture or a caption, not empty lines
MIN_STEPS = 8  # pairs of glyphs that give one line a width of its own
MIN_SPACE = 0.3  # columns: a space beside a glyph of a body font can be this narrow
NOTE_GAP = 2.5  # columns between the code and a note at its right side
OUTDENT = 14  # columns: a line of the same code can start this far left of the box; a line of
# another text column starts further away


class Glyph(NamedTuple):
    x: float  # pen position, in points
    end: float
    char: str
    mono: bool


@dataclass
class Piece:
    """The glyphs of one text-layer line: a whole line of code, or a part of it."""

    y: float  # baseline
    size: float
    glyphs: list[Glyph]  # without spaces at the two ends
    mono: float = field(init=False)  # monospace share, 0..1

    def __post_init__(self) -> None:
        ink = [g for g in self.glyphs if g.char not in " \t"]
        self.mono = sum(g.mono for g in ink) / len(ink)

    @property
    def x0(self) -> float:
        return self.glyphs[0].x

    @property
    def x1(self) -> float:
        return self.glyphs[-1].end

    @property
    def text(self) -> str:
        return "".join(g.char for g in self.glyphs)


class Reading(NamedTuple):
    """What the page shows in a code box."""

    lines: list[str]  # the code; "" is a blank line
    notes: list[str]  # text in the box that is not code: captions and margin notes


ReadCode = Callable[[int, list[float]], "Reading | None"]


def page_pieces(doc: Any, page: Any, say: Callable[[str], None]) -> list[Piece]:
    """The horizontal text-layer lines of a page."""
    import pymupdf

    equal = _equal_width_fonts(doc, page, say)
    flags = pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    out = []
    for ln in (
        ln for b in page.get_text("rawdict", flags=flags)["blocks"] for ln in b.get("lines", [])
    ):
        if abs(ln.get("dir", (1, 0))[0] - 1) > 0.01:
            continue
        glyphs: list[Glyph] = []
        size = y = 0.0
        for s in ln["spans"]:
            mono = bool(s["flags"] & 8 or MONO_FONT.search(s["font"]) or s["font"] in equal)
            for c in s["chars"]:
                char = c["c"].translate(INVISIBLE).translate(SPACES)
                if not char or (char == " " and not glyphs) or CALLOUT.match(char):
                    continue
                if char != " " and not size:
                    size, y = s["size"], c["origin"][1]
                glyphs.append(Glyph(c["origin"][0], c["bbox"][2], char, mono))
        while glyphs and glyphs[-1].char in " \t":
            glyphs.pop()
        if glyphs:
            out.append(Piece(y, size, glyphs))
    return out


def _column_width(pieces: list[Piece], at_least: int = 1) -> float:
    """The width of one character of the code, or 0 when too few glyphs show it. It is the distance from one glyph to the next,
    because the box of a glyph does not have the character spacing."""
    steps = [
        b.x - a.x
        for p in pieces
        for a, b in itertools.pairwise(p.glyphs)
        if a.mono and b.mono and a.char.isascii() and b.x > a.x
    ]
    return median(steps) if len(steps) >= at_least else 0


def _rows(pieces: list[Piece]) -> list[list[Piece]]:
    """The pieces of each printed line, left to right. A raised `*` or `_` belongs to its line."""
    rows: list[list[Piece]] = []
    for p in sorted(pieces, key=lambda p: (p.y, p.x0)):
        for row in reversed(rows[-2:]):
            raised = any(set(q.text) <= RAISED for q in (p, *row))
            if abs(row[0].y - p.y) <= (0.45 if raised else 0.2) * p.size:
                row.append(p)
                break
        else:
            rows.append([p])
    return [sorted(row, key=lambda p: p.x0) for row in rows]


def _split_notes(row: list[Piece], width: float) -> tuple[list[Piece], list[Piece]]:
    """(the code, the notes) of one printed line. A note is body text after a gap, but a comment can
    have a body font too."""
    if all(p.mono < 0.5 for p in row):
        text = " ".join(p.text for p in row)
        return ([], row) if CAPTION.match(text) else (row, [])
    code: list[Piece] = []
    for i, p in enumerate(row):
        far = bool(code) and p.x0 - code[-1].x1 > NOTE_GAP * width
        if far and p.mono < 0.5 and not COMMENT_START.match(p.text):
            return code, row[i:]
        code.append(p)
    return code, []


def _text(row: list[Piece], left: float, width: float) -> str:
    """One line of code, with as many spaces in each gap as the page shows. A line can be drawn
    narrower than the others to make it fit, so a gap is counted in the width of its own line."""
    own = _column_width(row, at_least=MIN_STEPS) or width
    glyphs = sorted((g for p in row for g in p.glyphs if g.char not in " \t"), key=lambda g: g.x)
    out = " " * round((glyphs[0].x - left) / width) + glyphs[0].char
    for a, b in itertools.pairwise(glyphs):
        # in a body font, the box of a glyph is all there is: it has no columns
        gap = (b.x - (a.x + own if a.mono and a.char.isascii() else a.end)) / own
        spaces = round(gap) or int(gap > MIN_SPACE and not (a.mono and b.mono))
        out += " " * max(0, spaces) + b.char
    return out


def _without_numbers(lines: list[str]) -> list[str]:
    """Without the printed line numbers. Each number becomes spaces, so the code keeps its columns.
    The numbers must be a gutter: they count up by one from 1 or more, no other line starts at their
    left, and most of them have code. Else they are data, such as the output `0 1 2` of a loop."""
    found = [(m, len(ln) - len(ln.lstrip())) for ln in lines if (m := LINENUM.match(ln))]
    others = [len(ln) - len(ln.lstrip()) for ln in lines if ln.strip() and not LINENUM.match(ln)]
    nums = [int(m[1]) for m, _ in found]
    if (
        len(nums) < 3
        or len(nums) < 0.6 * (len(nums) + len(others))
        or nums[0] < 1
        or any(b - a != 1 for a, b in itertools.pairwise(nums))
        or min(others, default=99) <= max(lead for _, lead in found)
        or sum(bool(m[2]) for m, _ in found) * 2 < len(nums)
    ):
        return lines
    return [LINENUM_DIGITS.sub(lambda m: " " * len(m[0]), ln) for ln in lines]


def read_box(pieces: list[Piece], box: tuple[float, float, float, float]) -> Reading | None:
    """The code in `box` (points). None: the text layer has no monospace text there, or it has tab
    characters as indentation, and to write spaces for them breaks a Makefile."""
    x0, y0, x1, y1 = box
    level = [p for p in pieces if y0 - 3 <= p.y - 0.3 * p.size <= y1 + 3]
    inside = [p for p in level if x0 - 5 <= (p.x0 + p.x1) / 2 <= x1 + 5]
    boxes = [g.end - g.x for p in inside for g in p.glyphs if g.mono and g.char.isascii()]
    width = _column_width(inside) or (median(boxes) if boxes else 0)  # each line is one character
    if not width:
        return None
    # a brace or a first line that starts left of the box
    inside += [
        p for p in level if p not in inside and p.mono > 0.9 and x0 - OUTDENT * width < p.x0 < x0
    ]
    code: list[list[Piece]] = []
    notes = []
    for row in _rows(inside):
        mine, note = _split_notes(row, width)
        if mine:
            code.append(mine)
        if note:
            notes.append(" ".join(p.text for p in note))
    if not code:
        return None
    if any(row[0].text.startswith("\t") for row in code):
        return None
    left = min(g.x for row in code for p in row for g in p.glyphs)
    lines = _without_numbers([_text(row, left, width) for row in code])
    gaps = [b[0].y - a[0].y for a, b in itertools.pairwise(code)]
    pitch = min([*(g for g in gaps if g > 2), 1.5 * code[0][0].size])
    out = lines[:1]
    for gap, ln in zip(gaps, lines[1:], strict=True):
        if gap > BLANK_GAP * pitch:
            out += [""] * min(MAX_BLANK, max(1, round(gap / pitch) - 1))
        out.append(ln)
    margin = min((len(ln) - len(ln.lstrip()) for ln in out if ln.strip()), default=0)
    out = [ln[margin:].rstrip() for ln in out]
    return Reading(out, notes) if any(out) else None


def code_reader(doc: Any, say: Callable[[str], None]) -> ReadCode:
    """read(page, box) for MinerU's boxes, which are in a 0-1000 frame. Each page is read once. A
    rotated page, or one that cannot be read, has no reading: MinerU's code stays."""
    cache: dict[int, list[Piece]] = {}

    def read(pno: int, bb: list[float]) -> Reading | None:
        if not 0 <= pno < doc.page_count:
            return None
        page = doc[pno]
        if pno not in cache:
            try:
                cache[pno] = [] if page.rotation else page_pieces(doc, page, say)
            except Exception as e:  # said, never hidden: the book must still finish
                say(f"code reader: page {pno} unreadable, skipped: {e!r}")
                cache[pno] = []
        w, h = page.rect.width / 1000, page.rect.height / 1000
        return read_box(cache[pno], (bb[0] * w, bb[1] * h, bb[2] * w, bb[3] * h))

    return read
