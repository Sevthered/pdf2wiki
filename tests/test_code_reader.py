# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The code reader takes a code block from the positions of its glyphs on the page. When the two
MinerU passes disagree, `merge` uses that reading, but never when it would lose a line."""

import os
import sys

import pymupdf
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from pdf2wiki.convert import merge as m
from pdf2wiki.convert.block import Block
from pdf2wiki.convert.code_reader import code_reader

SIZE = 10
WIDTH = 6  # of one Courier character at 10 pt
PITCH = 12
LEFT, TOP = 100, 100


def page_with(*items):
    """A 500 x 500 pt page. An item is (column, line, text) in Courier, with an optional font, and an
    optional distance in pt that lifts the text."""
    doc = pymupdf.open()
    page = doc.new_page(width=500, height=500)
    for col, line, text, *more in items:
        font, lift = [*more, *("cour", 0)[len(more) :]]
        at = (LEFT + col * WIDTH, TOP + line * PITCH - lift)
        page.insert_text(at, text, fontname=font, fontsize=SIZE)
    return doc


def box(lines, cols=40, col=0, line=0):
    """The box of `lines` lines from `line`, in the 0-1000 frame of MinerU."""
    x0, y0 = LEFT + col * WIDTH, TOP + line * PITCH - 8
    return [2 * v for v in (x0, y0, x0 + cols * WIDTH, y0 + lines * PITCH)]


def read(doc, bb):
    return code_reader(doc, lambda s: None)(0, bb)


def test_indentation_gaps_and_blank_lines_come_from_the_positions():
    doc = page_with(
        (0, 0, "def f(x):"),
        (4, 1, "if x:"),
        (8, 2, "return 1"),
        (22, 2, "# one"),
        (4, 4, "return 2"),
    )
    lines = ["def f(x):", "    if x:", "        return 1      # one", "", "    return 2"]
    assert read(doc, box(5)) == (lines, [])


def test_a_line_that_is_drawn_narrower_keeps_its_spaces():
    doc = page_with((0, 0, "a = b"))
    text = "classifier = Forest(n = 10, max_depth = 4)"
    squeeze = pymupdf.Matrix(0.9, 1)
    at = pymupdf.Point(LEFT, TOP + PITCH)
    doc[0].insert_text(at, text, fontname="cour", fontsize=SIZE, morph=(at, squeeze))
    assert read(doc, box(2)).lines == ["a = b", text]


def test_a_raised_star_belongs_to_its_line():
    doc = page_with((0, 0, "f("), (2, 0, "**", "cour", 3), (4, 0, "kw)"), (0, 1, "g()"))
    assert read(doc, box(2)).lines == ["f(**kw)", "g()"]


def test_a_caption_and_a_margin_note_are_not_code_but_are_kept():
    doc = page_with(
        (0, 0, "Listing 2.1 A loop", "helv"),
        (0, 1, "for x in a:"),
        (4, 2, "print(x)"),
        (20, 2, "Prints each item", "helv"),
    )
    got = read(doc, box(3))
    assert got.lines == ["for x in a:", "    print(x)"]
    assert got.notes == ["Listing 2.1 A loop", "Prints each item"]


def test_a_comment_in_a_body_font_is_code():
    doc = page_with((0, 0, "x = 1"), (12, 0, "# the first one", "helv"), (0, 1, "y = 2"))
    got = read(doc, box(2))
    assert got.lines[0].startswith("x = 1  ") and got.lines[0].endswith("# the first one")
    assert got.notes == []


@pytest.mark.parametrize("numbers", [["9", "10", "11"], [" 9", "10", "11"]])
def test_printed_line_numbers_go_and_the_columns_stay(numbers):
    code = ["if x:", "    y()", "z()"]
    doc = page_with(
        *((0, i, n) for i, n in enumerate(numbers)), *((4, i, c) for i, c in enumerate(code))
    )
    assert read(doc, box(3)).lines == code


@pytest.mark.parametrize(
    "lines",
    [
        [">>> for i in range(4):", "...     print(i)", "0", "1", "2", "3"],  # the output of a loop
        ["1", "2", "3", "4"],
        ["     name", "0    Ann", "1    Bob", "2    Eve"],  # a table with an index
        ["x = '''", "  1 a", "  2 b", "  3 c", "'''"],  # the string has the numbers
        ["10  a", "20  b", "30  c"],
    ],
)
def test_numbers_that_are_data_stay(lines):
    doc = page_with(*((0, i, ln) for i, ln in enumerate(lines)))
    assert read(doc, box(len(lines))).lines == lines


def test_a_brace_left_of_the_box_is_read_but_not_another_column_of_the_page():
    doc = page_with((0, 0, "x = 1;"), (0, 1, "y();"), (-4, 2, "}"), (-16, 0, "other"))
    assert read(doc, box(3)).lines == ["    x = 1;", "    y();", "}"]


def test_no_reading_without_monospace_text_or_on_a_turned_page():
    assert read(page_with((0, 0, "Some prose", "helv")), box(1)) is None
    doc = page_with((0, 0, "x = 1"))
    assert read(doc, box(1, line=9)) is None
    assert code_reader(doc, lambda s: None)(5, box(1)) is None  # no such page
    doc[0].set_rotation(90)
    assert read(doc, box(1)) is None


def test_a_page_that_cannot_be_read_is_said_once_and_does_not_stop_the_book(monkeypatch):
    def fail(*a):
        raise RuntimeError("bad page")

    monkeypatch.setattr("pdf2wiki.convert.code_reader.page_pieces", fail)
    said = []
    reader = code_reader(page_with((0, 0, "x = 1")), said.append)
    assert reader(0, box(1)) is None and reader(0, box(1)) is None
    assert len(said) == 1 and "bad page" in said[0]


# ---------- merge ----------

CODE = ["def f(x):", "    return x / 2", "", "y = f(1)"]
GOOD = "\n".join(CODE)
LOST = "def f(x):\nreturn x 2\ny = f(1)"  # the pipeline pass loses characters and indentation
WRONG = GOOD.replace("f(x)", "f(X)")  # the VLM changes one


def merged(doc, pipe, hybrid, bb, more=()):
    base = [{"type": "code", "code_body": pipe, "bbox": bb, "abs_page": 0, "_imgdir": "/x"}, *more]
    vlm = [{"type": "code", "code_body": f"```python\n{hybrid}\n```", "bbox": bb, "abs_page": 0}]
    say = lambda s: None  # noqa: E731
    lines_at = m.text_layer_lines(doc, say)
    final, st = m.merge(base, vlm, set(), lines_at=lines_at, read_code=code_reader(doc, say))
    m.textlayer_indent(final, doc, say)
    return [Block.from_dict(b) for b in final], st


def test_the_reading_replaces_two_wrong_passes_with_a_comment():
    doc = page_with(*((0, i, ln) for i, ln in enumerate(CODE) if ln))
    (b,), st = merged(doc, LOST, WRONG, box(4))
    assert b.code_body == GOOD and b.code_path == "textlayer"
    assert (st["code_read"], st["code_read_alone"], st["code_flagged"]) == (0, 1, 0)
    assert "neither MinerU pass agrees" in m.render(b)


def test_no_comment_when_a_pass_has_the_same_characters():
    doc = page_with(*((0, i, ln) for i, ln in enumerate(CODE) if ln))
    flat = "\n".join(ln.strip() for ln in CODE if ln)
    (b,), st = merged(doc, flat, WRONG, box(4))
    assert b.code_body == GOOD and st["code_read"] == 1
    assert "code-verify" not in m.render(b)


@pytest.mark.parametrize("hybrid", [GOOD, WRONG])
def test_a_line_outside_the_box_is_not_lost(hybrid):
    """MinerU joined a listing over a page break: the box holds the first part only."""
    doc = page_with(*((0, i, ln) for i, ln in enumerate(CODE) if ln))
    (b,), st = merged(doc, LOST + "\n}", hybrid, box(4))
    assert b.code_body.endswith("}") and b.code_path == "flagged"
    assert st["code_flagged"] == 1


def test_a_tab_stays():
    doc = page_with((0, 0, "all: x"), (8, 1, "cc -o x / y"))
    (b,), _ = merged(doc, "all: x\n\tcc -o x y", "all: x\n\tcc -o X y", box(2))
    assert "\n\tcc" in b.code_body


def test_a_note_from_the_box_becomes_text_one_time():
    items = [(0, i, ln) for i, ln in enumerate(CODE) if ln]
    doc = page_with(*items, (22, 1, "Half of x", "helv"), (22, 3, "Calls f", "helv"))
    other = {"type": "text", "text": "Calls f", "bbox": [0, 0, 9, 9], "abs_page": 0}
    blocks, _ = merged(doc, LOST, WRONG, box(4), more=[other])
    assert [b.type for b in blocks] == ["code", "text", "text"]
    assert [b.text for b in blocks[1:]] == ["Half of x", "Calls f"]
    assert blocks[0].code_body == GOOD


def test_without_a_reader_nothing_changes():
    doc = page_with(*((0, i, ln) for i, ln in enumerate(CODE) if ln))
    base = [{"type": "code", "code_body": LOST, "bbox": box(4), "abs_page": 0}]
    vlm = [{"type": "code", "code_body": WRONG, "bbox": box(4), "abs_page": 0}]
    final, st = m.merge(base, vlm, set(), lines_at=m.text_layer_lines(doc, lambda s: None))
    assert final[0]["_code_path"] == "flagged" and st["code_flagged"] == 1
