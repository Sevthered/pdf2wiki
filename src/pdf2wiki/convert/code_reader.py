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
OUTDENT = 14  # columns: a closing brace of the same code can be this far left of the box
MIN_PITCH = 0.8  # font sizes: a smaller distance is not from one line of code to the next
MIN_ROW_GAP = 0.5  # font sizes: rows that are closer print over each other, such as an exponent
SAME_PLACE = 0.3  # columns: the same glyph again this close is a bold effect, not a character
CAPTION = re.compile(r"\s*(Listing|Figure|Table|Example|Program|Snippet)\s+[A-Z]?[\d.-]*\d")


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
    start: float  # pen position of the first character, also when it is a space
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

    @property
    def lines_of_code(self) -> list[str]:
        return [ln for ln in self.lines if ln]


ReadCode = Callable[[int, list[float]], "Reading | None"]


def page_pieces(doc: Any, page: Any, say: Callable[[str], None]) -> list[Piece]:
    """The horizontal text-layer lines of a page."""
    import pymupdf

    equal = _equal_width_fonts(doc, page, say)
    flags = pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    out = []
    blocks = page.get_text("rawdict", flags=flags)["blocks"]
    for ln in (ln for b in blocks for ln in b.get("lines", [])):
        if abs(ln.get("dir", (1, 0))[0] - 1) > 0.01:
            continue
        parts: list[tuple[float, float, list[Glyph]]] = []  # (baseline, size, glyphs)
        start: float | None = None
        callout_at = None  # (part, number of its glyphs) where the last callout marker was
        for s in ln["spans"]:
            mono = bool(s["flags"] & 8 or MONO_FONT.search(s["font"]) or s["font"] in equal)
            for c in s["chars"]:
                char = c["c"].translate(INVISIBLE).translate(SPACES)
                y = c["origin"][1]
                start = c["origin"][0] if start is None else start
                if CALLOUT.match(char):
                    callout_at = (len(parts), len(parts[-1][2]) if parts else 0)
                elif (
                    char
                    and char not in " "
                    and (not parts or abs(parts[-1][0] - y) > 0.1 * s["size"])
                ):
                    parts.append((y, s["size"], []))  # a raised character has a baseline of its own
                if char and parts and not CALLOUT.match(char):
                    parts[-1][2].append(Glyph(c["origin"][0], c["bbox"][2], char, mono))
        if callout_at and callout_at[0] == len(parts):
            tail = parts[-1][2][callout_at[1] :] if parts else []
            if len(t := "".join(g.char for g in tail).strip()) == 1 and t.isalpha():
                del parts[-1][2][callout_at[1] :]  # the letter beside the circle: `(1) B`
        for i, (y, size, glyphs) in enumerate(parts):
            while glyphs and glyphs[-1].char in " \t":
                glyphs.pop()
            if glyphs:
                first = start if i == 0 and start is not None else glyphs[0].x
                out.append(Piece(y, size, glyphs, first))
    return out


def _column_width(pieces: list[Piece], at_least: int = 1) -> float:
    """The width of one character of the code, or 0 when too few glyphs show it. It is the distance
    from one glyph to the next, because the box of a glyph does not have the character spacing."""
    steps = [
        [
            b.x - a.x
            for a, b in itertools.pairwise(p.glyphs)
            if a.mono and b.mono and a.char.isascii() and b.x > a.x
        ]
        for p in pieces
    ]
    if sum(map(len, steps)) < at_least:
        return 0
    # by line, because one long line that is drawn narrower can have most of the glyphs
    return median(median(line) for line in steps if line)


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


def _split_notes(rows: list[list[Piece]], width: float) -> tuple[list[list[Piece]], list[str]]:
    """(the rows of code, the notes). A caption is body text at the top or the bottom. A margin note is
    body text at the right side of the code: after a gap in a row of code, or in a row of its own. A
    comment can have a body font too, and it is code."""
    code: list[list[Piece]] = []
    notes = []
    caption = False  # the row before is a caption, which can go on
    solid = [row for row in rows if any(p.mono >= 0.5 for p in row)]
    for row in rows:
        text = " ".join(p.text for p in row)
        if row not in solid and not COMMENT_START.match(text):
            near = sorted(solid, key=lambda q: abs(q[0].y - row[0].y))[:2]
            right = max((p.x1 for q in near for p in q if p.mono >= 0.5), default=row[0].x0)
            caption = bool(CAPTION.match(text)) or (caption and row[0].x0 <= right)
            if caption or row[0].x0 - right > NOTE_GAP * width:
                notes.append(text)
                continue
        caption = False
        end = max((i for i, p in enumerate(row) if p.mono >= 0.5), default=len(row) - 1) + 1
        rest = row[end:]
        # the text of a comment follows its sign: only a gap starts a note
        k = next(
            (
                i
                for i, p in enumerate(rest)
                if p.x0 - row[end + i - 1].x1 > NOTE_GAP * width and not COMMENT_START.match(p.text)
            ),
            len(rest),
        )
        code.append(row[: end + k])
        if rest[k:]:
            notes.append(" ".join(p.text for p in rest[k:]))
    return code, notes


def _text(row: list[Piece], left: float, width: float) -> str:
    """One line of code, with as many spaces in each gap as the page shows. A line can be drawn
    narrower than the others to make it fit, so a gap is counted in the width of its own line."""
    own = _column_width(row, at_least=MIN_STEPS) or width
    glyphs: list[tuple[Glyph, int]] = []  # with the number of spaces that the PDF draws before it
    for p in row:
        drawn = 0
        for g in p.glyphs:
            if g.char in " \t":
                drawn += 1
            else:
                glyphs.append((g, drawn))
                drawn = 0
    glyphs.sort(key=lambda t: t[0].x)
    first = glyphs[0][0]
    # spaces that the PDF draws have the width of their line, and an indented position has not
    out = " " * (round((row[0].start - left) / width) + round((first.x - row[0].start) / own))
    out += first.char
    last = [first]
    for b, drawn in glyphs[1:]:
        if any(b.char == q.char and b.x - q.x < SAME_PLACE * own for q in last[-2:]):
            continue
        a = last[-1]
        # in a body font, the box of a glyph is all there is: it has no columns
        gap = (b.x - (a.x + own if a.mono and a.char.isascii() else a.end)) / own
        if a.mono and b.mono:
            spaces = round(gap) or int(drawn > 0 and gap > 0)
        else:
            spaces = drawn or round(gap) or int(gap > MIN_SPACE)
        out += " " * max(0, spaces) + b.char
        last.append(b)
    return out


def _without_numbers(lines: list[str]) -> list[str]:
    """Without the printed line numbers. Each number becomes spaces, so the code keeps its columns.
    The numbers must be a gutter: they go up from 1 or more, mostly by one, no other line starts at
    their left, and most of them have code. Else they are data, such as the output `0 1 2` of a loop."""
    found = [(m, len(ln) - len(ln.lstrip())) for ln in lines if (m := LINENUM.match(ln))]
    others = [len(ln) - len(ln.lstrip()) for ln in lines if ln.strip() and not LINENUM.match(ln)]
    nums = [int(m[1]) for m, _ in found]
    steps = [b - a for a, b in itertools.pairwise(nums)]
    if (
        len(nums) < 3
        or len(nums) < 0.6 * (len(nums) + len(others))
        or nums[0] < 1
        or min(steps) < 1
        or steps.count(1) * 2 < len(steps)
        or min(others, default=99) <= max(lead for _, lead in found)
        or sum(bool(m[2]) for m, _ in found) * 2 < len(nums)
    ):
        return lines
    return [LINENUM_DIGITS.sub(lambda m: " " * len(m[0]), ln) for ln in lines]


def read_box(pieces: list[Piece], box: tuple[float, float, float, float]) -> Reading | None:
    """The code in `box` (points). None: the text layer has no monospace text there, two rows print over
    each other, or tab characters are the indentation, and spaces would break a Makefile."""
    x0, y0, x1, y1 = box
    level = [p for p in pieces if y0 - 3 <= p.y - 0.3 * p.size <= y1 + 3]
    inside = [p for p in level if x0 - 5 <= (p.x0 + p.x1) / 2 <= x1 + 5]
    boxes = [g.end - g.x for p in inside for g in p.glyphs if g.mono and g.char.isascii()]
    width = _column_width(inside) or (median(boxes) if boxes else 0)  # each line is one character
    if not width:
        return None
    rows = _rows(inside)
    # a closing brace left of the box. Not a line number, or the code of a column beside this one
    for p in level:
        short = p.mono > 0.9 and len(p.text) <= 3 and not p.text[0].isalnum()
        alone = all(abs(p.y - q.y) > MIN_ROW_GAP * p.size for q in level if q is not p)
        if short and alone and x0 - OUTDENT * width < p.x0 < x0 and p not in inside:
            rows.append([p])
    rows.sort(key=lambda row: row[0].y)
    code, notes = _split_notes(rows, width)
    if not code:
        return None
    gaps = [b[0].y - a[0].y for a, b in itertools.pairwise(code)]
    size = median(p.size for row in code for p in row)
    if any(gap < MIN_ROW_GAP * size for gap in gaps):
        return None
    if any(row[0].text.startswith("\t") for row in code):
        return None
    left = min(p.start for row in code for p in row)
    lines = _without_numbers([_text(row, left, width) for row in code])
    # the smallest distance that two pairs of lines have, because one pair can be tighter by accident
    steps = [g for g in gaps if g >= MIN_PITCH * size]
    twice = [g for g in steps if sum(abs(g - q) <= 0.05 * g for q in steps) > 1]
    pitch = min([*(twice or steps), 1.5 * size])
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
    cache: dict[int, tuple[list[Piece], float, float]] = {}

    def read(pno: int, bb: list[float]) -> Reading | None:
        if not 0 <= pno < doc.page_count:
            return None
        try:
            if pno not in cache:
                cache[pno] = ([], 0, 0)  # also when the page cannot be read
                page = doc[pno]
                if not page.rotation:
                    w, h = page.rect.width / 1000, page.rect.height / 1000
                    cache[pno] = (page_pieces(doc, page, say), w, h)
            pieces, w, h = cache[pno]
            return read_box(pieces, (bb[0] * w, bb[1] * h, bb[2] * w, bb[3] * h))
        except Exception as e:  # said, never hidden: the book must still finish
            say(f"code reader: page {pno} unreadable, skipped: {e!r}")
            return None

    return read
