#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""How much of the code in a converted book is equal to the PDF page?

    uv run scripts/code_score.py fetch DIR             # three free books, 20 pages of each
    uv run scripts/code_score.py score DIR OUT [OUT ...]   # OUT holds tutorial.md, git.md, think.md

`fetch` downloads the books, checks their SHA-256 and writes DIR/tutorial.pdf, git.pdf and think.pdf.
Convert these three with any tool, and give the folder with the Markdown to `score`.

The correct code comes from the glyph positions on the page. A code line is a line whose glyphs are
monospace. Each column counts a code block when it is correct so far:

    text      all lines are in one code block, in order, with the same characters (spaces ignored)
    exact     + the same relative indentation on each line
    spaces    + a space between two words or symbols exactly where the page has one
    blank     + the same blank lines inside the block

A long line that the page wraps can stay in two lines, or be the one line that the author wrote. Both are
correct. It is a wrap only when the next part had no room on the page and the line is not complete.

`extra` is the number of lines in code blocks that are not a code line of the page. It must not grow
when the other numbers do: a tool that puts prose into code blocks can find more code.

LIMIT: the answer key reads the text layer of the PDF. It cannot find an error of the text layer
itself, and it does not know code in a body font."""

import argparse
import hashlib
import io
import os
import re
import sys
import urllib.request
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Any

import pymupdf

# name -> (url, member of the zip or None, SHA-256 of the PDF, first page and last page, from 1)
BOOKS = {
    "tutorial": (
        "https://docs.python.org/3.14/archives/python-3.14-docs-pdf-a4.zip",
        "docs-pdf/tutorial.pdf",
        "a74a046b94b10f0606e35f44a9a0f4159175be01e66d3504370a1870bde0fee9",
        (12, 31),
    ),
    "git": (
        "https://github.com/progit/progit2/releases/download/2.1.450/progit.pdf",
        None,
        "403f4051cdca2c585361d85f6e87d5dd87d8c544fc91dced007711babe81e8ef",
        (301, 320),
    ),
    "think": (
        "https://greenteapress.com/thinkpython2/thinkpython2.pdf",
        None,
        "6033000bac3f9268ad75ee041bf8e5d9a3bc8a33bb156399cbd014918cb59f94",
        (178, 197),
    ),
}
COLUMNS = ("text", "exact", "spaces", "blank")

MONO_NAME = re.compile(r"mono(?!type)|cour|sftt|cmtt|code|consol|menlo|typewriter|1mn", re.I)
INVISIBLE = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff"))
CALLOUT = re.compile(r"[①-⑳❶-❿⓪]")
RAISED = frozenset("*_^")  # a font can draw these on a baseline of their own
FENCE = re.compile(r"\s*(`{3,}|~{3,})(.*)$")
NOT_CODE = re.compile("[\ufffd\0␣]")  # no character in the PDF, or a wrap mark that the book adds
MD_ESCAPE = re.compile(r"(?<!\\)\\([$*~_`#@%&!\[\]<>|-])")  # escapes that a converter adds
QUOTES = str.maketrans({"\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"'})
STRING = re.compile(r"\"[^\"]*\"|(?<!\w)'[^']*'|`[^`]*`")
GOES_ON = tuple("_.-/,=+*&|\\")  # a line of code that ends with one of these is not complete
CHUNK = re.compile(r"[_./-]*[^\s_./-]*[_./-]?")  # the least that can go to the next line at a wrap
BLANK_GAP = 1.55  # a gap of more than this many line pitches is a blank line
BLOCK_GAP = 2.9  # a gap of more than this many font sizes starts a new block


@dataclass
class Glyph:
    x: float
    char: str
    mono: bool
    width: float
    size: float


@dataclass
class KeyBlock:
    """A code block as the page shows it."""

    lines: list[str]
    blank: list[bool]  # is there a blank line after line i? One value fewer than there are lines
    page: int = 0
    # does the page wrap line i, because the next word had no room? Then both forms are correct: the
    # two lines of the page, and the one line that the author wrote. Empty: no line is wrapped
    wrap: list[bool] = field(default_factory=list)


@dataclass
class Score:
    counts: Counter[str] = field(default_factory=Counter)
    levels: list[int] = field(default_factory=list)  # columns that each key block earns
    failed: list[tuple[str, KeyBlock]] = field(
        default_factory=list
    )  # (first column that fails, block)


# ---------- the answer key ----------


def _equal_width_fonts(raw: dict[str, Any]) -> set[str]:
    """Fonts that draw 16 or more different ASCII glyphs, all with one width: monospace with no name."""
    seen: dict[str, dict[str, set[float]]] = defaultdict(lambda: defaultdict(set))
    for span in (s for b in raw["blocks"] for ln in b.get("lines", []) for s in ln["spans"]):
        for c in span["chars"]:
            if "!" <= c["c"] <= "~":
                seen[span["font"]][c["c"]].add(
                    round((c["bbox"][2] - c["bbox"][0]) / span["size"], 2)
                )
    out = set()
    for font, glyphs in seen.items():
        widths = {w for ws in glyphs.values() for w in ws}
        if len(glyphs) >= 16 and max(widths) - min(widths) <= 0.02:
            out.add(font)
    return out


def _rows(page: Any) -> list[tuple[float, list[Glyph]]]:
    """The glyphs of each baseline, left to right. A raised `*` or `_` belongs to its line."""
    raw = page.get_text("rawdict", flags=pymupdf.TEXT_PRESERVE_WHITESPACE)
    equal = _equal_width_fonts(raw)
    at: dict[int, list[Glyph]] = defaultdict(list)
    for line in (ln for b in raw["blocks"] for ln in b.get("lines", [])):
        if abs(line["dir"][0] - 1) > 0.01:
            continue
        for s in line["spans"]:
            mono = bool(MONO_NAME.search(s["font"]) or s["flags"] & 8 or s["font"] in equal)
            for c in s["chars"]:
                ch = c["c"].translate(INVISIBLE)
                if ch.strip() and not CALLOUT.match(ch):
                    w = c["bbox"][2] - c["bbox"][0]
                    at[round(c["origin"][1])].append(Glyph(c["origin"][0], ch, mono, w, s["size"]))
    rows: list[tuple[float, list[Glyph]]] = []
    for y in sorted(at):
        new = at[y]
        if rows:
            gap, last = y - rows[-1][0], rows[-1][1]
            raised = all(g.char in RAISED for g in new) or all(g.char in RAISED for g in last)
            if gap <= 1.5 or (raised and gap <= 0.45 * new[0].size):
                if all(g.char in RAISED for g in last):
                    rows[-1] = (y, last)  # the baseline is the one of the code, not of the `*`
                last.extend(new)
                continue
        rows.append((y, list(new)))
    return [(y, sorted(r, key=lambda g: g.x)) for y, r in rows]


def _goes_on(lines: list[str]) -> bool:
    """Is this line of code not complete? It has an open `(`, `[` or string, or it stops at a character
    that needs more. Two complete lines are not one line, also when the first one fills the page."""
    text = STRING.sub("", "".join(lines))
    if text.count('"') % 2 or text.count("`") % 2 or re.search(r"(?<!\w)'", text):
        return True
    return sum(map(text.count, "([")) > sum(map(text.count, ")]")) or text[-1:] in GOES_ON


def key_blocks(page: Any, min_lines: int = 1) -> list[KeyBlock]:
    """The code blocks of a page, from the glyph positions."""
    rows = _rows(page)
    is_code = [sum(g.mono for g in row) >= 0.8 * len(row) for _, row in rows]
    groups: list[list[int]] = []  # indexes of rows
    for i, (y, row) in enumerate(rows):
        if not is_code[i]:
            groups.append([])  # prose ends the block
            continue
        size = row[0].size
        last = groups[-1] if groups else []
        far = not last or y - rows[last[-1]][0] > size * BLOCK_GAP
        if far or abs(size - rows[last[0]][1][0].size) > 0.6:
            groups.append([])
        groups[-1].append(i)

    def in_prose(i: int) -> bool:
        """A line of a paragraph: inline code that wraps, or `Card.py` and a full stop."""
        y, row = rows[i]
        near = (k for k in (i - 1, i + 1) if 0 <= k < len(rows) and not is_code[k])
        close = any(abs(rows[k][0] - y) <= 1.5 * row[0].size for k in near)
        return close or not all(g.mono for g in row)

    # The text area of the page, from its prose. Code can have an inset, and the right one is as wide as
    # the left one. When code is wider than the prose, the prose does not show where the area ends
    prose = [row for (_, row), code in zip(rows, is_code, strict=True) if not code]
    page_left = min((row[0].x for row in prose), default=0)
    page_right = max((row[-1].x + row[-1].width for row in prose), default=0)
    if any(row[-1].x > page_right for (_, row), code in zip(rows, is_code, strict=True) if code):
        page_right = float("inf")

    out = []
    for ix in groups:
        if len(ix) < max(1, min_lines) or (len(ix) == 1 and in_prose(ix[0])):
            continue
        group = [rows[i] for i in ix]
        widths = sorted(g.width for _, row in group for g in row)
        width = widths[len(widths) // 2] or 1
        left = min(row[0].x for _, row in group)
        lines = []
        for _, row in group:
            text = ""
            for g in row:
                text += " " * (round((g.x - left) / width) - len(text)) + g.char
            lines.append(text)
        gaps = [b[0] - a[0] for a, b in pairwise(group)]
        # when each line has a blank line after it, the smallest gap is a double one
        pitch = min([*gaps, 1.5 * group[0][1][0].size])
        if any(NOT_CODE.search(ln) for ln in lines):
            continue  # the text layer does not have the real code, so no answer is right
        blank = [g > BLANK_GAP * pitch for g in gaps]
        room = page_right - max(0, left - page_left)
        wrap: list[bool] = []
        start = 0  # the first line of the statement, when line i goes on from the line above
        for i, empty in enumerate(blank):
            row, after = group[i][1], lines[i + 1].lstrip()
            chunk = CHUNK.match(after)
            end = row[-1].x + row[-1].width * (1 + len(chunk[0] if chunk else ""))
            start = start if i and wrap[-1] else i
            wrap.append(not empty and end > room and _goes_on(lines[start : i + 1]))
        out.append(KeyBlock(lines, blank, page.number + 1, wrap))
    return out


# ---------- the score ----------


def fenced_blocks(md: str) -> list[list[str]]:
    """The body lines of each fenced code block."""
    out: list[list[str]] = []
    body: list[str] | None = None
    mark = ""
    for ln in md.split("\n"):
        m = FENCE.match(ln)
        if body is None:
            if m and not (m[1][0] == "`" and "`" in m[2]):  # else inline code: ```x = 1```
                body, mark = [], m[1]
        elif m and m[1].startswith(mark) and not m[2].strip():
            out.append(body)
            body = None
        else:
            body.append(ln)
    return [*out, body] if body else out


def _plain(line: str) -> str:
    return CALLOUT.sub("", line.expandtabs(4).translate(INVISIBLE).replace("\u00a0", " ")).rstrip()


def _chars(line: str) -> str:
    return "".join(line.translate(QUOTES).split())


def _spaced(line: str) -> str:
    return " ".join(line.translate(QUOTES).split())


def _unescaped(want: str, line: str) -> str:
    """`line` without markdown escapes, when only this makes it the line `want` of the page. `convert`
    leaves such escapes and `phase5` removes them. A backslash that the page has must be there."""
    plain = MD_ESCAPE.sub(r"\1", line)
    return plain if _chars(line) != _chars(want) == _chars(plain) else line


def _nesting(lines: list[str]) -> list[int]:
    lead = [len(ln) - len(ln.lstrip()) for ln in lines]
    return [n - min(lead) for n in lead]


def _joined(key: KeyBlock, body: list[str]) -> tuple[list[list[str]], list[bool]] | None:
    """The lines of `key` as this code has them, each as the list of its parts on the page, and the blank
    lines between them. A line that the page wraps can be one line in the code. None when the
    characters are not the same."""
    lines: list[list[str]] = []
    blank: list[bool] = []
    i = 0
    while i < len(key.lines):
        if len(lines) == len(body):
            return None
        parts = [key.lines[i]]
        while _chars("".join(parts)) != _chars(_unescaped("".join(parts), body[len(lines)])):
            if i >= len(key.wrap) or not key.wrap[i]:
                return None
            i += 1
            parts.append(key.lines[i])
        lines.append(parts)
        blank += key.blank[i : i + 1]
        i += 1
    return lines, blank


def _same_spaces(parts: list[str], line: str) -> bool:
    """The page does not show if there is a space at a wrap, so both forms are correct there."""
    return bool(re.fullmatch(" ?".join(re.escape(_spaced(p)) for p in parts), _spaced(line)))


def _places(key: KeyBlock, body: list[str]) -> list[tuple[int, range]]:
    """Where `key` is in this code block: (how many columns it earns there, the body lines)."""
    at = [i for i, ln in enumerate(body) if ln.strip()]
    out = []
    for j in range(len(at)):
        found = _joined(key, [body[i] for i in at[j : j + len(key.lines)]])
        if not found:
            continue
        lines, blank = found
        spot = at[j : j + len(lines)]
        got = [_unescaped("".join(w), body[i]) for w, i in zip(lines, spot, strict=True)]
        ok = (
            True,  # _joined() compares the characters
            _nesting(got) == _nesting([w[0] for w in lines]),
            all(_same_spaces(w, ln) for w, ln in zip(lines, got, strict=True)),
            [b - a > 1 for a, b in pairwise(spot)] == blank,
        )
        level = next((i for i, good in enumerate(ok) if not good), len(ok))
        if level:
            out.append((level, range(spot[0], spot[-1] + 1)))
    return out


def _joins(key: KeyBlock) -> list[str]:
    """The characters of each line that joins two or more lines at a wrap."""
    out = []
    for i in range(len(key.lines)):
        text = _chars(key.lines[i])
        for k in range(i, len(key.wrap)):
            if not key.wrap[k]:
                break
            text += _chars(key.lines[k + 1])
            out.append(text)
    return out


def score(keys: list[KeyBlock], bodies: list[list[str]]) -> Score:
    """Compare code blocks (lists of lines) with the answer key. A line of the output counts for one
    key block only: else a lost block earns points from the same lines elsewhere."""
    out = Score(levels=[0] * len(keys))
    bodies = [[_plain(ln) for ln in b] for b in bodies]
    used: set[tuple[int, int]] = set()
    # the longest key first: a short one can be a part of it
    for q in sorted(range(len(keys)), key=lambda q: -len(keys[q].lines)):
        found = [
            (level, -b, -lines[0], lines)
            for b, body in enumerate(bodies)
            for level, lines in _places(keys[q], body)
            if not any((b, i) in used for i in lines)
        ]
        if found:
            out.levels[q], b, _, lines = max(found, key=lambda f: f[:3])
            used.update((-b, i) for i in lines)
    for k, level in zip(keys, out.levels, strict=True):
        out.counts["blocks"] += 1
        out.counts.update(COLUMNS[:level])
        if level < len(COLUMNS):
            out.failed.append((COLUMNS[level], k))
    known = {_chars(ln) for k in keys for ln in k.lines}
    shown = [ln for b in bodies for ln in b if ln.strip()]
    out.counts["lines"] += len(shown)
    known |= {joined for k in keys for joined in _joins(k)}
    for ln in shown:
        out.counts["extra"] += not known & {_chars(ln), _chars(MD_ESCAPE.sub(r"\1", ln))}
    return out


# ---------- the command ----------


def fetch(folder: str) -> None:
    os.makedirs(folder, exist_ok=True)
    failed = []
    for name, (url, member, digest, (first, last)) in BOOKS.items():
        try:
            with urllib.request.urlopen(url, timeout=120) as r:  # noqa: S310 - fixed https URLs above
                data = r.read()
            if member:
                data = zipfile.ZipFile(io.BytesIO(data)).read(member)
        except (OSError, KeyError, zipfile.BadZipFile) as e:
            failed.append(f"{name}: cannot get the PDF from {url}: {e}")
            continue
        if hashlib.sha256(data).hexdigest() != digest:
            failed.append(f"{name}: {url} has a newer PDF now, not the one of this test")
            continue
        with pymupdf.open(stream=data, filetype="pdf") as src, pymupdf.open() as part:
            part.insert_pdf(src, from_page=first - 1, to_page=last - 1)
            part.save(os.path.join(folder, f"{name}.pdf"))
        print(f"{name}.pdf: pages {first}-{last}")
    if failed:
        sys.exit("\n".join(failed))


def report(folder: str, outputs: list[str], show: int) -> None:
    keys = {}
    for name in BOOKS:
        with pymupdf.open(os.path.join(folder, f"{name}.pdf")) as doc:
            keys[name] = [k for page in doc for k in key_blocks(page)]
    print(f"{'':28}" + "".join(f"{c:>8}" for c in (*COLUMNS, "blocks", "extra")))
    for out in outputs:
        total = Score()
        for name, key in keys.items():
            path, text = os.path.join(out, f"{name}.md"), ""
            if os.path.isfile(path):
                with open(path, encoding="utf-8", errors="replace") as f:
                    text = f.read()
            else:
                print(f"  {path} is missing: its code blocks count as lost")
            one = score(key, fenced_blocks(text))
            print(
                f"  {name:26}"
                + "".join(f"{one.counts[c]:>8}" for c in (*COLUMNS, "blocks", "extra"))
            )
            total.counts += one.counts
            for why, k in one.failed[:show]:
                print(f"      {why} fails, page {k.page}: {k.lines[0][:70]}")
        label = os.path.basename(os.path.normpath(out))
        print(
            f"{label:28}" + "".join(f"{total.counts[c]:>8}" for c in (*COLUMNS, "blocks", "extra"))
        )


def main() -> None:
    ap = argparse.ArgumentParser(description="Score the code blocks of a converted book.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("fetch", help="download the three books and write their test pages")
    p.add_argument("folder")
    p = sub.add_parser("score", help="score folders that hold tutorial.md, git.md and think.md")
    p.add_argument("folder", help="the folder that `fetch` made")
    p.add_argument("outputs", nargs="+")
    p.add_argument("--show", type=int, default=0, metavar="N", help="list N failed blocks per book")
    a = ap.parse_args()
    if a.cmd == "fetch":
        fetch(a.folder)
    else:
        report(a.folder, a.outputs, a.show)


if __name__ == "__main__":
    main()
