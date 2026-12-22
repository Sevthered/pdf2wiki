# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Repair H1 lines that are not chapters, before `chapter_split` cuts the book at each H1 (#180).

Three shapes, each one found in converted books:

- **A number alone.** The chapter number and the title are two headings: `# 13` then `## Java`. The
  number line goes, and the next heading becomes the H1.
- **A copy of the title.** `# 9: Podman as a service` then `# Podman as a service`. The copy goes.
- **A comment outside a fence.** `# Run OPA for command list   ` with `$ opa` on the next line. The
  two trailing spaces are a Markdown hard break, so both lines are one paragraph of the converter,
  which puts an empty line after each block. The `#` gets a backslash.

A wrong repair joins two chapters or gives a chapter a wrong name, and that is worse than a chapter
too many. So each rule needs the headings to touch: only empty lines can be between them (and an
image, before a copy). A shape that is not certain stays, and `chapter_split.suspects` warns about it.

`resolve` holds the rule for numbers and copies. `repair` gives it the lines of the Markdown, and
`bookmeta` gives it the blocks of `blocks.json`, so the page ranges follow the same chapters.
"""

import re
import unicodedata
from dataclasses import dataclass, field

from . import fences

HEADING = re.compile(r"^(#{1,2})(?:[ \t]+(.*?))?[ \t]*$")
COMMENT = re.compile(r"^# .*\S {2,}$")
IMAGE = re.compile(r"^!\[[^\]]*\]\([^)]*\)\s*$")
_ANY_HEADING = re.compile(r"^#{1,6}(?:\s|$)")

# 1 to 39 in Roman numerals. Not C, D, L or M: `# C` is the title of a chapter on the language.
_ROMAN = r"(?=[IVX])X{0,3}(?:IX|IV|V?I{0,3})"
_NUMBER = re.compile(rf"(\d{{1,3}}|{_ROMAN})\.?")
# Headings that come first in a chapter but do not name it: `3.1 First section`, `12-1 Foo`,
# `This chapter covers`, and the names that sections have in book after book.
_NOT_A_TITLE = re.compile(
    r"\d+[.\-\u2010-\u2015]\d.*|(?:in )?this (?:chapter|appendix)\b.*"
    r"|(?:introduction|overview|summary|conclusions?|background|contents|notes|references"
    r"|further reading|(?:learning )?objectives|key (?:terms|points|concepts|takeaways)"
    r"|(?:review )?(?:questions|exercises?|problems)|quiz)[.:]?",
    re.I,
)
# `9: Title`, `9. Title`, `9 Title`, `Chapter 9 Title`, `C: Title`, `Appendix C`. A letter with only a
# space after it is a word: `C Programming`, `A Tour of C`. Not `Part 9`: a part and its first chapter
# can have the same number and the same title.
_LABEL = re.compile(
    r"(?:(?:chapter|appendix)\s+(?P<a>\d{1,3}|[A-Z])(?:[:.)](?!\d)\s*|\s+|$)"
    r"|(?P<b>\d{1,3})(?:[:.)](?!\d)\s*|\s+|$)"
    r"|(?P<c>[A-Z])[:.)](?!\d)\s*)(?P<title>.*)",
    re.I,
)


def is_number(title: str) -> bool:
    """True for a heading that is only a chapter number."""
    return _NUMBER.fullmatch(title) is not None


def _key(s: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", s).casefold().split())


def _label(title: str) -> tuple[str | None, str]:
    """(chapter number or letter, title without it), both ready to compare."""
    m = _LABEL.fullmatch(title)
    if not m:
        return None, _key(title)
    return _key(m.group("a") or m.group("b") or m.group("c")), _key(m.group("title"))


def _is_copy(first: str, second: str) -> bool:
    """True if heading `second` says nothing that heading `first` does not say."""
    n1, t1 = _label(first)
    whole = _key(second)
    if whole and whole in (t1, _key(first)):
        return True
    n2, t2 = _label(second)
    return n2 is not None and n2 == n1 and t2 in ("", t1)  # `Appendix C` after `C: Getting Podman`


@dataclass
class Item:
    """One thing in the book, in reading order: a heading of level 1 or 2, an image, or a text."""

    level: int = 0  # 0 = not a heading of level 1 or 2
    title: str = ""
    image: bool = False


@dataclass
class Result:
    """What `resolve` decided, by index in its list of items."""

    dropped: dict[int, str] = field(default_factory=dict)  # item -> "numbers" or "duplicates"
    promoted: set[int] = field(default_factory=set)  # level-2 headings that are chapter titles
    numbers: dict[int, list[int]] = field(default_factory=dict)  # title -> its numbers, in order


def resolve(items: list[Item]) -> Result:
    """Find the chapter numbers and the copies that are not chapters of their own."""
    res = Result()
    level = [it.level for it in items]

    def after(i: int, *, images: bool = False) -> int | None:
        for k in range(i + 1, len(items)):
            if k not in res.dropped and not (images and items[k].image):
                return k if level[k] else None
        return None

    def copies() -> None:
        for i, it in enumerate(items):
            while level[i] == 1 and i not in res.dropped:
                k = after(i, images=True)
                if k is None or level[k] != 1 or not _is_copy(it.title, items[k].title):
                    break
                res.dropped[k] = "duplicates"

    def numbers() -> None:
        for i, it in enumerate(items):
            if level[i] != 1 or i in res.dropped or (it.title and not is_number(it.title)):
                continue
            k = after(i)
            if k is None:
                continue
            title = items[k].title
            # A number that stays can have text of its own. If it goes, the loop below comes back.
            if not title or is_number(title) or _NOT_A_TITLE.fullmatch(title):
                continue
            if level[k] == 2:
                if not it.title:  # an empty H1 never was a chapter: the section stays a section
                    continue
                level[k] = 1
                res.promoted.add(k)
            res.dropped[i] = "numbers"
            if it.title:
                res.numbers.setdefault(k, []).insert(0, i)

    # copies first: `# 5: Pods`, `# 5`, `## Setup` must not make a chapter of the section. A number
    # that goes can bring two headings together, so go on until nothing changes.
    size = -1
    while size != len(res.dropped):
        size = len(res.dropped)
        copies()
        numbers()
    return res


def _escape_comments(lines: list[str], code: set[int]) -> list[str]:
    """Put a backslash before each comment, in `lines`. Returns the text of the comments."""
    h1 = [i for i, ln in enumerate(lines) if i not in code and re.match(r"# .", ln)]
    found: list[int] = []
    for i in reversed(h1):  # from the end: a comment can have a second comment line below it
        below = lines[i + 1] if i + 1 < len(lines) and i + 1 not in code else ""
        heading = _ANY_HEADING.match(below) and i + 1 not in found
        if COMMENT.match(lines[i]) and below.strip() and not heading and not IMAGE.match(below):
            found.append(i)
    if len(found) == len(h1):  # then the book has no chapter: this is not a book with comments
        return []
    for i in found:
        lines[i] = "\\" + lines[i]
    return [lines[i][3:].strip() for i in reversed(found)]


def repair(md: str) -> tuple[str, dict[str, list[str]], dict[int, str]]:
    """Return (md, stats, numbers). `stats` has the text of each repaired heading, by kind.
    `numbers` has the chapter number that a title lost, by the line of the title in the new text, so
    that `xref` can still link "chapter 13"."""
    lines = md.split("\n")
    code = fences.code_lines(lines)
    stats: dict[str, list[str]] = {"numbers": [], "duplicates": []}
    stats["comments"] = _escape_comments(lines, code)

    at = [i for i, ln in enumerate(lines) if ln.strip()]  # item -> line
    items: list[Item] = []
    for i in at:
        m = None if i in code else HEADING.match(lines[i])
        if m:
            items.append(Item(len(m.group(1)), m.group(2) or ""))
        else:
            items.append(Item(image=i not in code and IMAGE.match(lines[i]) is not None))
    res = resolve(items)
    if not res.dropped and not stats["comments"]:
        return md, stats, {}
    for k in sorted(res.dropped):
        stats[res.dropped[k]].append(items[k].title)
    for k in res.promoted:
        lines[at[k]] = f"# {items[k].title}"

    gone = {at[k] for k in res.dropped}
    out: list[str] = []
    new_line: dict[int, int] = {}
    gap = False
    for i, ln in enumerate(lines):
        if i in gone:
            gap = True
            continue
        if gap and not ln.strip() and (not out or not out[-1].strip()):
            continue  # one of the two empty lines around a line that went goes with it
        gap = False
        new_line[i] = len(out)
        # a heading that stays is not a comment: without the spaces, a second run agrees
        out.append(ln.rstrip() if i not in code and HEADING.match(ln) else ln)
    numbers: dict[int, str] = {}
    for k, given in res.numbers.items():
        digits = [n for n in (items[g].title.rstrip(".") for g in given) if n.isdigit()]
        if digits and k not in res.dropped:
            numbers[new_line[at[k]]] = digits[-1]  # `# IV`, `# 13`, `## Java`: chapter 13
    return "\n".join(out), stats, numbers
