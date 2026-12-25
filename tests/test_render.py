# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""render_block must tolerate explicit JSON-null field values (not just missing keys).

Regression: `.get(k, default)` only defaults MISSING keys; a JSON null returns None, so
`None.strip()`, `"# " + None`, and returning None (breaking review.py's join) all crashed when
the converter emitted an explicit null.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from pdf2wiki.convert.block import Block
from pdf2wiki.render import render_block


def rb(d):
    return render_block(Block.from_dict(d))


def test_null_text_and_code_body():
    assert rb({"type": "text", "text": None}) == ""
    assert rb({"type": "text", "text": None, "text_level": 2}) == "## "
    assert rb({"type": "code", "code_body": None, "sub_type": None}) == "```\n\n```"
    assert rb({"type": "equation", "text": None}) == ""


def test_null_content_and_captions():
    # None content -> no crash, no [+DATA]/[+MERMAID] section
    assert rb({"type": "chart", "content": None, "img_path": None}) == "[CHART ]"
    assert rb({"type": "image", "content": None, "img_path": None}) == "[IMAGE ]"
    assert rb({"type": "table", "table_body": None, "table_caption": None}) == ""
    assert rb({"type": "list", "list_items": None}) == ""


def test_normal_values_still_render():
    assert rb({"type": "code", "code_body": "x = 1", "sub_type": "py"}) == "```py\nx = 1\n```"
    out = rb({"type": "image", "content": "mermaid\ngraph TD", "img_path": "i.png"})
    assert "[IMAGE i.png]" in out and "[+MERMAID]" in out


LISTING, FIGURE, PROSE = "Listing 2.1 A loop", "Figure 6.5: The menu", "Take these steps:"


def renderers():
    from pdf2wiki.convert.merge import render

    return [lambda d: render(Block.from_dict(d)), rb]


@pytest.mark.parametrize("show", renderers())
def test_the_text_that_mineru_attached_to_code_is_shown(show):
    d = {"type": "code", "code_body": "x = 1", "sub_type": "py"}
    d |= {"code_caption": [LISTING, FIGURE, ""], "code_footnote": [PROSE, None]}
    assert show(d).split() == f"*{LISTING}* ```py x = 1 ``` *{FIGURE}* {PROSE}".split()


@pytest.mark.parametrize("show", renderers())
@pytest.mark.parametrize("kind", ["image", "table", "chart"])
def test_a_footnote_of_a_picture_or_a_table_is_shown_one_time(show, kind):
    d = {"type": kind, "table_body": "<table></table>", "img_path": "i.png"}
    d |= {f"{kind}_caption": [FIGURE], f"{kind}_footnote": [PROSE]}
    out = show(d)
    assert out.endswith(f"\n{PROSE}") and out.count(FIGURE) == out.count(PROSE) == 1


@pytest.mark.parametrize("show", renderers())
@pytest.mark.parametrize("value", [None, [], [None], [" "], "", 0])
def test_an_empty_or_wrong_caption_adds_nothing(show, value):
    d = {"type": "code", "code_body": "x", "sub_type": ""}
    assert show(d | {"code_caption": value, "code_footnote": value}) == show(d)


def test_the_listing_caption_is_where_listings_looks_for_it():
    from pdf2wiki.convert.merge import render
    from pdf2wiki.listings import scan

    d = {"type": "code", "code_body": "x = 1", "sub_type": "python", "_code_flag": True}
    md = render(Block.from_dict(d | {"code_caption": [LISTING]}))
    assert "code-verify" in md  # the comment is between the caption and the code
    assert [x.caption for x in scan({"01-a.md": md})] == [LISTING]
