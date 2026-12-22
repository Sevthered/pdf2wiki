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
        page.insert_text((72, 100), "func f(db  DB) {", fontname="cour", fontsize=10)
        page.insert_text((72 + 60, 97), "*", fontname="cour", fontsize=10)
        page.insert_text((72, 112), "}", fontname="cour", fontsize=10)

    assert [k.lines for k in key_of(draw)] == [["func f(db *DB) {", "}"]]


def test_fences():
    md = "a\n```py\nx = 1\n```\n\n````md\n```\ny\n```\n````\n\n~~~\nz\n~~~\n```\nopen"
    assert cs.fenced_blocks(md) == [["x = 1"], ["```", "y", "```"], ["z"], ["open"]]


def test_a_failed_block_names_the_first_column_that_fails(key):
    s = cs.score(key, [CODE.replace("\n\n", "\n").split("\n")])
    assert [why for why, _ in s.failed] == ["blank"]
