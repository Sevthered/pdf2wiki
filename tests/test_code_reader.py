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
from pdf2wiki.convert.code_reader import Reading, code_reader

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
FENCED = f"```python\n{GOOD}\n```"  # the reading, with the fence of the hybrid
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
    assert b.code_body == FENCED and b.code_path == "textlayer"
    assert (st["code_read"], st["code_read_alone"], st["code_flagged"]) == (0, 1, 0)
    assert "neither MinerU pass agrees" in m.render(b)


def test_no_comment_when_a_pass_has_the_same_characters():
    doc = page_with(*((0, i, ln) for i, ln in enumerate(CODE) if ln))
    flat = "\n".join(ln.strip() for ln in CODE if ln)
    (b,), st = merged(doc, flat, WRONG, box(4))
    assert b.code_body == FENCED and st["code_read"] == 1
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
    assert blocks[0].code_body == FENCED


def test_without_a_reader_nothing_changes():
    doc = page_with(*((0, i, ln) for i, ln in enumerate(CODE) if ln))
    base = [{"type": "code", "code_body": LOST, "bbox": box(4), "abs_page": 0}]
    vlm = [{"type": "code", "code_body": WRONG, "bbox": box(4), "abs_page": 0}]
    final, st = m.merge(base, vlm, set(), lines_at=m.text_layer_lines(doc, lambda s: None))
    assert final[0]["_code_path"] == "flagged" and st["code_flagged"] == 1


# ---------- what the reviews of this change found ----------

HALF = [(0, 0, "def half(x):"), (4, 1, "y = x / 2")]


@pytest.mark.parametrize(
    ("note", "tail"),
    [("Then return the result", "return y"), ("Prints one element and drops it", "end")],
)
def test_the_letters_of_a_note_do_not_hide_a_lost_line(note, tail):
    doc = page_with(*HALF, (22, 1, note, "helv"))
    (b,), _ = merged(doc, f"def half(x):\ny = x 2\n{tail}", "def half(X):\n    y = x / 2", box(2))
    assert b.code_body.endswith(tail) and b.code_path == "flagged"


def test_a_part_of_a_line_outside_the_box_is_not_lost():
    doc = page_with((0, 0, "a = 1 / 2"), (0, 1, "foo(alpha)"))
    (b,), _ = merged(doc, "a = 1 2\nfoo(alpha) bar(b)", "a = 1 / 3\nfoo(alpha) bar(b)", box(2))
    assert "bar(b)" in b.code_body


@pytest.mark.parametrize(
    "other",
    [
        {"type": "header", "text": "Final sum of all"},  # the Markdown does not have it
        {"type": "image", "img_path": "images/Final sum.jpg"},
        {"type": "text", "text": "Final summary"},
    ],
)
def test_a_note_stays_when_no_other_text_of_the_page_shows_it(other):
    doc = page_with(*HALF, (22, 1, "Final sum", "helv"))
    other = {"bbox": [0, 0, 60, 60], "abs_page": 0, **other}
    blocks, _ = merged(doc, "def half(x):\ny = x 2", "def half(X):\n    y = x 2", box(2), [other])
    assert "Final sum" in [b.text for b in blocks]


@pytest.mark.parametrize("lift", [0, 2.5, 4, -4])
def test_a_note_on_a_row_of_its_own_is_not_code_and_adds_no_blank_lines(lift):
    code = [(0, 0, "a = 1"), (0, 1, "b = 2"), (0, 2, "c = 3"), (0, 4, "d = 4")]
    notes = [(22, 1, "Sets both", "helv", lift), (22, 2, "of them", "helv", lift)]
    got = read(page_with(*code, *notes), box(5))
    assert got.lines == ["a = 1", "b = 2", "c = 3", "", "d = 4"]
    assert got.notes == ["Sets both", "of them"]


def test_a_listing_beside_this_one_stays_out():
    left = [(0, i, ln) for i, ln in enumerate(["for a in b:", "    if a:", "        c()", "}"])]
    right = [(17, 0, "x = 1"), (17, 1, "y = 2"), (17, 3, "z = 3")]
    assert read(page_with(*left, *right), box(4, 14, col=17)).lines == [
        "x = 1",
        "y = 2",
        "",
        "z = 3",
    ]


def test_a_line_of_another_block_is_not_repeated():
    doc = page_with(*((0, i, ln) for i, ln in enumerate(["a = 1 / 2", "b = 2", "c = 3", "d = 4"])))
    more = {"type": "code", "code_body": "c = 3\nd = 4", "bbox": box(2, line=2), "abs_page": 0}
    blocks, _ = merged(doc, "a = 1 2\nb = 2", "a = 1 / 3\nb = 2", box(4), [more])
    assert "c = 3" not in blocks[0].code_body


@pytest.mark.parametrize("title", ["Listing 2.1 A loop", "Example 2-1. A loop"])
def test_a_caption_that_the_pipeline_put_in_the_code_becomes_text(title):
    code = [(0, 2 + i, ln) for i, ln in enumerate(CODE) if ln]
    doc = page_with((0, 0, title, "helv"), (0, 1, "in the list", "helv"), *code)
    blocks, _ = merged(doc, f"{title}\nin the list\n{LOST}", WRONG, box(6))
    assert blocks[0].code_body == FENCED
    assert [b.text for b in blocks[1:]] == [title, "in the list"]


def test_line_numbers_with_a_jump_go_and_a_gutter_outside_the_box_stays_out():
    code = ["a = 1", "b = 2", "c = 3", "d = 4"]
    rows = [(4, i, ln) for i, ln in enumerate(code)]
    doc = page_with(*rows, *((0, i, n) for i, n in enumerate(["1", "2", "4", "5"])))
    assert read(doc, box(4)).lines == code
    assert read(doc, box(2, col=4)).lines == code[:2]


def test_code_after_a_symbol_of_a_body_font_stays():
    doc = page_with((0, 0, "b = g(a)"), (14, 0, "=>", "helv"), (18, 0, "c = h(b)"))
    got = read(doc, box(1))
    assert got.lines[0].split() == ["b", "=", "g(a)", "=>", "c", "=", "h(b)"] and got.notes == []


def test_a_line_that_is_drawn_two_times_for_bold_is_read_one_time():
    doc = page_with((0, 0, "for xx in items:"), (0.05, 0, "for xx in items:"))
    assert read(doc, box(1)).lines == ["for xx in items:"]


def test_a_block_with_a_tab_inside_a_line_stays_as_it_was():
    doc = page_with((0, 0, "a := 1 / b"), (15, 0, "// one"))
    (b,), _ = merged(doc, "a := 1 b\t// one", "a := 1 / c\t// one", box(1))
    assert "\t" in b.code_body


def test_an_exponent_is_not_read_as_a_digit_of_the_number():
    doc = page_with((0, 0, "a = 10"), (6, 0, "2", "cour", 4), (0, 1, "b = 1"))
    assert read(doc, box(2)) is None


def test_the_letter_beside_a_callout_goes(monkeypatch):
    glyph = lambda x, c: {"c": c, "origin": (x, 100), "bbox": (x, 92, x + 6, 102)}  # noqa: E731
    text = "x = a / b ❶ B"
    chars = [glyph(100 + 6 * i, c) for i, c in enumerate(text)]
    span = {"flags": 8, "font": "Code", "size": 10, "chars": chars}
    raw = {"blocks": [{"lines": [{"dir": (1, 0), "spans": [span]}]}]}

    class Page:
        rotation = 0
        rect = pymupdf.Rect(0, 0, 500, 500)
        get_fonts = staticmethod(lambda full: [])
        get_text = staticmethod(lambda kind, flags: raw)

    class Doc:
        page_count = 1
        __getitem__ = staticmethod(lambda i: Page())

    assert read(Doc(), box(1)).lines == ["x = a / b"]


def test_a_page_that_cannot_be_opened_does_not_stop_the_book():
    class Doc:
        page_count = 1

        def __getitem__(self, i):
            raise RuntimeError("bad page")

    said = []
    assert code_reader(Doc(), said.append)(0, box(1)) is None and "bad page" in said[0]


def test_a_fence_that_the_page_prints_stays_visible():
    lines = ["```python", "x = 1 / 2", "```"]
    doc = page_with(*((0, i, ln) for i, ln in enumerate(lines)))
    (b,), _ = merged(doc, "```python\nx = 1 2\n```", "x = 1 / 3", box(3))
    assert b.code_path == "textlayer"
    assert m.render(b).endswith("````python\n```python\nx = 1 / 2\n```\n````")


def test_the_comment_tells_when_the_code_does_not_parse():
    doc = page_with((0, 0, "def f(x):"), (0, 1, "return x / 2"))
    (b,), _ = merged(doc, "def f(x):\nreturn x 2", "def f(X):\nreturn x / 2", box(2))
    assert "still fails a Python parse check" in m.render(b)


def test_a_brace_that_the_pipeline_lost_is_back_also_when_another_block_has_one():
    lines = ["void f()", "{", "    g();", "}"]
    doc = page_with(*((0, i, ln) for i, ln in enumerate(lines)))
    more = {"type": "code", "code_body": "{\nh();\n}", "bbox": box(2, line=9), "abs_page": 0}
    blocks, _ = merged(doc, "void f()\ng();", "void F()\n{\n    g();\n}", box(4), [more])
    assert blocks[0].code_body.split("\n")[1:-1] == lines


# ---------- blocks where the passes agree ----------


def drawn(*lines):
    return page_with(*((0, i, ln) for i, ln in enumerate(lines) if ln))


def test_the_page_gives_the_layout_when_the_passes_agree():
    flat = "def f(x):\nreturn x / 2\ny = f(1)"
    (b,), st = merged(drawn(*CODE), flat, "def f(x):\n  return x/2\ny = f(1)", box(4))
    assert b.code_body == FENCED and b.code_path == "verified"
    assert (st["code_verified"], st["code_laid_out"], st["code_read"]) == (1, 1, 0)
    assert "code-verify" not in m.render(b)


def test_a_backslash_that_a_pass_added_goes_and_a_real_one_stays():
    lines = ['echo "${HOME}"', r"grep '\d'"]
    vlm = "echo \"\\${HOME}\"\ngrep 'd'"
    (b,), _ = merged(drawn(*lines), vlm.replace("'d'", r"'\d'"), vlm, box(2))
    assert b.code_body.split("\n")[1:-1] == lines


def test_a_caption_in_the_box_does_not_get_into_code_that_both_passes_have():
    doc = page_with((0, 0, "Output of the loop", "helv"), (0, 1, "x = 1"), (0, 2, "y = 2"))
    (b,), st = merged(doc, "x = 1\ny = 2", "x = 1\ny = 2", box(3))
    assert b.code_body == "```python\nx = 1\ny = 2\n```" and st["code_laid_out"] == 0


def test_a_line_that_the_vlm_joined_stays_joined():
    """The page wraps `num_words` at the margin. The two lines of the page are not valid code."""
    joined = "load_data(num_words=vocab_size)"
    (b,), st = merged(drawn("load_data(num_", "words=vocab_size)"), joined, joined, box(2))
    assert joined in b.code_body and st["code_laid_out"] == 0


def test_an_index_that_both_passes_show_stays():
    lines = ["1  1  bat", "2  2  pad", "3  3  hat"]
    text = "\n".join(lines)
    (b,), _ = merged(drawn(*lines), text, text, box(3))
    assert b.code_body == f"```python\n{text}\n```"


# what the reviews of this part found


@pytest.mark.parametrize("numbers", [["0", "1", "2"], ["3", "7", "12"]])
def test_line_numbers_that_the_vlm_left_out_do_not_come_back(numbers):
    code = ["x = 1", "if x:", "    y = 2"]
    pipe = "\n".join(f"{n} {ln.strip()}" for n, ln in zip(numbers, code, strict=True))
    lines = [f"{n:4}{ln}" for n, ln in zip(numbers, code, strict=True)]
    (b,), _ = merged(drawn(*lines), pipe, "\n".join(code), box(3))
    assert b.code_body.split("\n")[1:-1] == code


def test_a_joined_line_is_not_split_when_another_one_makes_up_for_it():
    body = "load_data(num_words=vocab_size)\na = 1;\nb = 2"
    page = drawn("load_data(num_", "words=vocab_size)", "a = 1; b = 2")
    (b,), _ = merged(page, body, body, box(3))
    assert body in b.code_body


def narrow(*lines):
    """A page where the line that starts with `!` is drawn at 0.85 of its width."""
    doc = page_with()
    for i, ln in enumerate(lines):
        at = pymupdf.Point(LEFT, TOP + i * PITCH)
        morph = (at, pymupdf.Matrix(0.85, 1)) if ln[0] == "!" else None
        doc[0].insert_text(at, ln.lstrip("!"), fontname="cour", fontsize=SIZE, morph=morph)
    return doc


def test_the_drawn_indentation_of_a_narrow_line_is_counted_in_its_own_width():
    code = ["def f(a):", "    if a:", "        return call(a, 1, 2, 3)", "    return 0"]
    assert read(narrow(code[0], code[1], "!" + code[2], code[3]), box(4)).lines == code


def test_python_that_parses_stays_when_the_lines_of_the_page_do_not():
    good = "import a\nx = 1\ny = 2"
    (b,), _ = merged(drawn("import a", "  x = 1", "y = 2"), good, good, box(3))
    assert good in b.code_body


@pytest.mark.parametrize("line", ['import "fmt"', "class A {}", "from users;"])
def test_code_that_the_page_confirms_has_no_comment(line):
    lines = [line, "x"]
    base = [{"type": "code", "code_body": "\n".join(lines), "bbox": box(2), "abs_page": 0}]
    doc = drawn(*lines)
    final, _ = m.merge(base, [], set(), read_code=code_reader(doc, lambda s: None))
    m.textlayer_indent(final, doc, lambda s: None)
    assert "code-verify" not in m.render(Block.from_dict(final[0]))


def test_the_small_spaces_of_a_comment_in_a_body_font_stay():
    doc = page_with((0, 0, "x = 1"))
    doc[0].insert_text((LEFT + 48, TOP), "# the first one", fontname="tiro", fontsize=6)
    (b,), _ = merged(doc, "x = 1 # the first one", "x = 1 # the first one", box(1))
    assert "# the first one" in b.code_body


def test_a_listing_that_prints_a_fence_keeps_its_language():
    lines = ["```python", "x = 1", "```", "Then run it."]
    base = [{"type": "code", "code_body": "\n".join(lines), "bbox": box(4), "abs_page": 0}]
    base[0]["sub_type"] = "markdown"
    final, _ = m.merge(base, [], set(), read_code=code_reader(drawn(*lines), lambda s: None))
    out = m.render(Block.from_dict(final[0])).split("\n")
    assert out == ["````markdown", *lines, "````"]


@pytest.mark.parametrize("info", ["vb.net", "java {hl}", "c++", ""])
def test_the_fence_of_the_hybrid_stays_as_it_is(info):
    assert m._fenced_as(["x"], f"```{info}\ny\n```") == f"```{info}\nx\n```"


def test_a_circled_digit_in_a_string_is_not_a_marker():
    assert m.CIRCLED_DATA.search('print("\u2460".isdigit())')
    assert not m.CIRCLED_DATA.search("foo(a) \u2460\nfoo(b) \u2461 B")
    reading = Reading(['print("".isdigit())'], [])
    body = 'print("\u2460".isdigit())'
    assert m.lay_out(body, [body], reading) is None


def test_one_tight_pair_of_lines_adds_no_blank_lines():
    doc = pymupdf.open()
    page = doc.new_page(width=500, height=500)
    for y, text in ((100, "a = 1"), (108.5, "b = 2"), (122, "c = 3"), (135.5, "d = 4"), (149, "e")):
        page.insert_text((LEFT, y), text, fontname="cour", fontsize=SIZE)
    assert read(doc, box(5)).lines == ["a = 1", "b = 2", "c = 3", "d = 4", "e"]


def test_a_caption_that_only_the_pipeline_had_becomes_text_when_the_passes_agree():
    doc = page_with((0, 0, "Listing 2.1 A loop", "helv"), (0, 1, "x = 1"), (0, 2, "y = 2"))
    blocks, st = merged(doc, "Listing 2.1 A loop\nx = 1\ny = 2", "x = 1\ny = 2", box(3))
    assert st["code_verified"] == 1
    assert [b.text for b in blocks[1:]] == ["Listing 2.1 A loop"]


def test_with_tabs_only_the_characters_change():
    body = "all: x\n\tcc \\$(FLAGS) a\n\tb\tc"
    doc = page_with((0, 0, "all: x"), (8, 1, "cc $(FLAGS) a"), (8, 2, "b       c"))
    (b,), _ = merged(doc, body, body, box(3))
    assert b.code_body == "```python\nall: x\n\tcc $(FLAGS) a\n\tb\tc\n```"
    assert not b.text_layer_indent  # the tabs are from the pass, the page does not have them


def test_the_layout_of_relabelled_code_comes_from_the_page_too():
    base = {"type": "code", "code_body": "def f(x):\nreturn x / 2\ny = f(1)", "bbox": box(4)}
    base |= {"abs_page": 0, "_tl_code": True, "sub_type": "python"}
    final, _ = m.merge([base], [], set(), read_code=code_reader(drawn(*CODE), lambda s: None))
    assert final[0]["code_body"] == GOOD and final[0]["_code_path"] == "textlayer"


def test_the_letter_of_a_callout_does_not_become_text():
    doc = page_with((0, 0, "foo(a)"), (14, 0, "B", "helv"), (0, 1, "bar(b)"))
    blocks, _ = merged(doc, "foo(a) B\nbar(b)", "foo(a)\nbar(c)", box(2))
    assert len(blocks) == 1 and blocks[0].code_body.split("\n")[1:-1] == ["foo(a)", "bar(b)"]


def test_a_caption_that_mineru_attached_is_not_written_again_as_a_note():
    title = "Listing 2.1 Half of it"
    doc = page_with((0, 0, title, "helv"), (0, 1, "def half(x):"), (4, 2, "return x / 2"))
    base = {"type": "code", "code_body": "def half(x):\nreturn x 2", "bbox": box(3), "abs_page": 0}
    vlm = base | {"code_body": "def half(X):\n    return x / 2"}
    reader = code_reader(doc, lambda s: None)
    final, st = m.merge([base | {"code_caption": [title]}], [vlm], set(), read_code=reader)
    assert st["code_read_alone"] == 1
    md = "\n\n".join(m.render(Block.from_dict(b)) for b in final)
    assert md.startswith(f"*{title}*") and md.count(title) == 1
