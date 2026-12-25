# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The code score of scripts/code_score.py. A score that cannot see a kind of damage lets that damage
through, so each kind has a test: it must lower the score, and by the right column."""

import os
import sys

import pymupdf
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import code_score as cs

CODE = """def area(r):
    if r < 0:
        return None

    return 3.14 * r ** 2

print(area(2), "a  b")"""


def key_of(draw):
    """The answer key of one page that `draw(page)` makes."""
    with pymupdf.open() as doc:
        page = doc.new_page(width=500, height=500)
        draw(page)
        return cs.key_blocks(page)


def listing(page, text=CODE, x=72, y=100, positioned=False):
    for i, ln in enumerate(text.split("\n")):
        lead = len(ln) - len(ln.lstrip()) if positioned else 0
        page.insert_text((x + 6 * lead, y + 12 * i), ln[lead:], fontname="cour", fontsize=10)


@pytest.fixture(scope="module")
def key():
    return key_of(listing)


def columns(keys, *bodies):
    c = cs.score(keys, [b.split("\n") for b in bodies]).counts
    return [c[n] for n in cs.COLUMNS]


def test_the_key_is_the_code_on_the_page(key):
    assert [k.lines for k in key] == [[ln for ln in CODE.split("\n") if ln]]
    assert key[0].blank == [False, False, True, True]


def test_an_indentation_drawn_by_position_gives_the_same_key(key):
    assert key_of(lambda p: listing(p, positioned=True)) == key


def test_perfect_code_earns_every_column(key):
    assert columns(key, CODE) == [1, 1, 1, 1]


@pytest.mark.parametrize(
    ("damage", "earned"),
    [
        (lambda c: c.replace("3.14", "3.41"), [0, 0, 0, 0]),  # a wrong character
        (lambda c: c.replace("print", "Print"), [0, 0, 0, 0]),
        (lambda c: "\n".join(c.split("\n")[1:]), [0, 0, 0, 0]),  # a lost line
        (lambda c: c.replace("        return None", "    return None"), [1, 0, 0, 0]),  # nesting
        (lambda c: "\n".join(ln.lstrip() for ln in c.split("\n")), [1, 0, 0, 0]),
        (lambda c: c.replace("return 3.14", "return3.14"), [1, 1, 0, 0]),  # a lost space
        (lambda c: c.replace("r ** 2", "r**2"), [1, 1, 0, 0]),
        (lambda c: c.replace("\n\n", "\n"), [1, 1, 1, 0]),  # every blank line lost
        (lambda c: c.replace("if r < 0:\n", "if r < 0:\n\n"), [1, 1, 1, 0]),  # one too many
    ],
)
def test_each_kind_of_damage_lowers_its_column(key, damage, earned):
    assert damage(CODE) != CODE
    assert columns(key, damage(CODE)) == earned


def test_a_block_that_is_cut_in_two_does_not_count(key):
    a, b = CODE.split("\n\n    return")
    assert columns(key, a, "    return" + b) == [0, 0, 0, 0]


def test_what_a_converter_may_add_is_not_an_error(key):
    shifted = "\n".join("  " + ln if ln else ln for ln in CODE.split("\n"))
    assert columns(key, shifted) == [1, 1, 1, 1]  # a common margin
    assert columns(key, CODE.replace("**", r"\*\*")) == [1, 1, 1, 1]  # markdown escapes
    assert columns(key, "# a comment\n" + CODE + " ①") == [1, 1, 1, 1]  # more code, a callout


def test_lines_that_are_not_code_are_counted(key):
    s = cs.score(key, [["Listing 1 Area", *CODE.split("\n")], ["Some prose."]])
    assert (s.counts["blank"], s.counts["extra"]) == (1, 2)


def test_prose_and_the_end_of_a_prose_line_are_not_code():
    def draw(page):
        page.insert_text((72, 60), "A sentence in the body font.", fontname="tiro")
        page.insert_text((72, 90), "card.py", fontname="cour", fontsize=10)
        page.insert_text((114, 90), ".", fontname="tiro", fontsize=10)

    assert key_of(draw) == []


def test_a_raised_star_belongs_to_its_line():
    def draw(page):
        listing(page, "// comment\nfunc f(db  DB) {\n    x()\n}")
        page.insert_text((72 + 60, 109), "*", fontname="cour", fontsize=10)  # 3 pt above line two

    (k,) = key_of(draw)
    assert k.lines == ["// comment", "func f(db *DB) {", "    x()", "}"]
    assert k.blank == [False, False, False]


def test_a_blank_line_after_every_line():
    (k,) = key_of(lambda p: listing(p, "import os\n\nx = 1"))
    assert k.blank == [True]


def test_inline_code_that_wraps_in_a_paragraph_is_not_code():
    def draw(page):
        page.insert_text((72, 100), "Call the function as in ask_ok('Yes", fontname="tiro")
        page.insert_text((72, 113), "or no!')", fontname="cour", fontsize=10)
        page.insert_text(
            (72, 150), "$ ls", fontname="cour", fontsize=10
        )  # code has space around it

    assert [k.lines for k in key_of(draw)] == [["$ ls"]]


@pytest.mark.parametrize("bad", ["\ufffd", "\0", "␣"])
def test_a_listing_whose_text_the_pdf_does_not_have_is_no_key(bad, monkeypatch):
    real = cs._rows

    def rows(page):
        out = real(page)
        out[1][1][0].char = bad
        return out

    monkeypatch.setattr(cs, "_rows", rows)
    assert key_of(listing) == []


def test_one_piece_of_output_counts_for_one_block():
    one, long = cs.KeyBlock(["$ ls"], []), cs.KeyBlock(["$ ls", "a.txt"], [False])
    assert columns([one, one], "$ ls") == [1, 1, 1, 1]
    assert columns([one, one], "$ ls", "$ ls") == [2, 2, 2, 2]
    assert cs.score([one, long], [["$ ls", "a.txt"]]).levels == [0, 4]  # the short block is lost


def test_a_backslash_of_the_page_must_be_in_the_output():
    k = [cs.KeyBlock([r"grep '\$x' a_b"], [])]
    assert columns(k, r"grep '\$x' a_b") == [1, 1, 1, 1]
    assert columns(k, "grep '$x' a_b") == [0, 0, 0, 0]


def test_a_missing_output_file_counts_as_lost_code(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cs, "BOOKS", {"a": None})
    with pymupdf.open() as doc:
        listing(doc.new_page())
        doc.save(tmp_path / "a.pdf")
    (tmp_path / "out").mkdir()
    cs.report(str(tmp_path), [str(tmp_path / "out")], 0)
    out = capsys.readouterr().out
    assert "a.md is missing" in out
    assert out.splitlines()[-1].split() == ["out", "0", "0", "0", "0", "1", "0"]


def test_fetch_goes_on_after_a_book_that_changed(tmp_path, monkeypatch):
    with pymupdf.open() as doc:
        doc.new_page()
        good = doc.tobytes()
    right = cs.hashlib.sha256(good).hexdigest()
    books = {n: (f"https://x.example/{n}", None, d, (1, 1)) for n, d in (("a", "0"), ("b", right))}
    monkeypatch.setattr(cs, "BOOKS", books)
    monkeypatch.setattr(cs.urllib.request, "urlopen", lambda *a, **k: cs.io.BytesIO(good))
    with pytest.raises(SystemExit, match="a: https://x.example/a has a newer PDF"):
        cs.fetch(str(tmp_path))
    assert (tmp_path / "b.pdf").exists()


def test_fences():
    assert cs.fenced_blocks("```x = 1```\nprose\n```py\ny\n```") == [["y"]]  # inline code first
    md = "a\n```py\nx = 1\n```\n\n````md\n```\ny\n```\n````\n\n~~~\nz\n~~~\n```\nopen"
    assert cs.fenced_blocks(md) == [["x = 1"], ["```", "y", "```"], ["z"], ["open"]]


def test_a_failed_block_names_the_first_column_that_fails(key):
    s = cs.score(key, [CODE.replace("\n\n", "\n").split("\n")])
    assert [why for why, _ in s.failed] == ["blank"]


# ---------- a long line that the page wraps ----------

WRAPPED = """x = 1
data = load_data(path, seed=1, num_
words=vocab_size)
print(data)"""
JOINED = """x = 1
data = load_data(path, seed=1, num_words=vocab_size)
print(data)"""


def wrapped_page(page, text=WRAPPED):
    listing(page, text)
    page.insert_text(
        (72, 60),
        "Some prose that is as wide as the code is on this page",
        fontname="helv",
        fontsize=10,
    )


@pytest.fixture(scope="module")
def wrapped():
    return key_of(wrapped_page)


def test_the_page_wraps_only_the_line_that_was_full(wrapped):
    assert [k.wrap for k in wrapped] == [[False, True, False]]


def test_both_forms_of_a_wrapped_line_are_correct(wrapped):
    assert columns(wrapped, WRAPPED) == columns(wrapped, JOINED) == [1, 1, 1, 1]
    assert cs.score(wrapped, [JOINED.split("\n")]).counts["extra"] == 0


@pytest.mark.parametrize(
    "bad",
    [
        JOINED.replace("x = 1\n", "x = 1 "),  # joins two lines that are not one
        JOINED.replace("\nprint", " print"),
        JOINED.replace("words", "word"),  # loses a character at the wrap
        WRAPPED.replace("num_\n", "num_\nnum_\n"),
        JOINED.split("\nprint")[0],  # loses the last line
    ],
)
def test_a_wrap_does_not_excuse_another_error(wrapped, bad):
    assert columns(wrapped, bad)[0] == 0


def test_the_space_at_a_wrap_can_be_there_or_not_but_other_spaces_count():
    key = [cs.KeyBlock(["a = f(b,", "c d)"], [False], wrap=[True])]
    assert columns(key, "a = f(b, c d)") == columns(key, "a = f(b,c d)") == [1, 1, 1, 1]
    assert columns(key, "a = f(b, cd)") == [1, 1, 0, 0]


def test_the_blank_lines_around_a_joined_line_count():
    key = [cs.KeyBlock(["a(", "b)", "c"], [False, True], wrap=[True, False])]
    assert columns(key, "a(b)\n\nc") == [1, 1, 1, 1]
    assert columns(key, "a(b)\nc") == [1, 1, 1, 0]


def test_full_lines_of_one_nested_block_are_not_a_wrap():
    text = "f(\n    Dense(128, relu)\n    Dropout(0.15, x)"
    page = key_of(lambda p: wrapped_page(p, text))
    assert not any(page[0].wrap)


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("z = compute(alpha, beta, gamma, d)", "print_the_result_of_it(z)"),
        ("// removes digits past decimal place", "RandomNumber = Math.floor(randomNumber);"),
        ("def prepare_data(inputs, labels, n):", "    classes_numbers_of_it = 10"),
        ("if (long_array.length > 0 && ready) {", "superLongArray.shift();"),
        ("overwritten by the checkout of this:", "    scripts/setup.sh"),
        ("print('it is', \"done\", 'now', 1, 2, 3)", "print_the_result_of_it(z)"),
    ],
)
def test_two_complete_lines_are_not_a_wrap(first, second):
    key = key_of(lambda p: wrapped_page(p, f"{first}\n{second}"))
    assert not any(key[0].wrap)
    assert columns(key, first + second.strip())[0] == 0


def test_a_page_with_no_wide_prose_has_no_wrap():
    text = "import os\nfrom collections import (Counter,\ndefaultdict)"
    assert not any(key_of(lambda p: listing(p, text))[0].wrap)

    def with_heading(page):
        listing(page, text)
        page.insert_text((72, 60), "Imports", fontname="helv", fontsize=10)

    assert not any(key_of(with_heading)[0].wrap)
