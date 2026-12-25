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


@pytest.mark.parametrize("mark", ["# Create it", "```", "<details>", "> x", "- a", "| a | b |"])
def test_an_attached_text_does_not_start_a_markdown_block(mark):
    from pdf2wiki.convert.merge import render

    d = {"type": "code", "code_body": "x", "sub_type": "", "code_footnote": [mark]}
    assert render(Block.from_dict(d)).split("\n")[-1] == "\\" + mark


def test_a_listing_of_an_appendix_goes_above():
    assert Block.from_dict({"type": "code", "code_caption": ["Listing A.1 Setup"]}).text_above


# ---------- through the merge ----------

BOX = [100, 100, 900, 200]


def merged(*base, hybrid=()):
    from pdf2wiki.convert import merge as m

    base = [{"abs_page": 0, "bbox": BOX, "_imgdir": "/x", **b} for b in base]
    hybrid = [{"abs_page": 0, "bbox": BOX, "_imgdir": "/x", **b} for b in hybrid]
    final, _ = m.merge(base, hybrid, set())
    return "\n\n".join(m.render(Block.from_dict(b)) for b in final)


def test_a_caption_that_a_paragraph_shows_is_not_written_again():
    code = {"type": "code", "code_body": "x", "code_caption": [LISTING], "code_footnote": [PROSE]}
    md = merged({"type": "text", "text": f"Code annotations: {LISTING}"}, code)
    assert md.count(LISTING) == 1 and md.count(PROSE) == 1
    assert merged(code, {"type": "text", "text": PROSE}).count(PROSE) == 1


def test_a_sentence_that_holds_the_words_of_a_label_does_not_remove_it():
    code = {"type": "code", "code_body": "x", "code_footnote": ["Bubble Sort"]}
    assert merged({"type": "text", "text": "The Bubble Sort is slow."}, code).endswith(
        "Bubble Sort"
    )


def test_the_same_text_on_another_page_stays():
    code = {"type": "code", "code_body": "x", "code_footnote": [PROSE]}
    assert merged({"type": "text", "text": PROSE, "abs_page": 1}, code).count(PROSE) == 2


def test_the_sentence_of_a_dropped_small_image_stays():
    small = {"type": "image", "bbox": [0, 0, 40, 40], "image_footnote": [PROSE]}
    assert merged(small) == PROSE


def test_the_caption_of_a_block_that_the_relabel_replaces_stays():
    from pdf2wiki.convert import merge as m

    rows = [m.Row(300, 110, "x = 1", 1.0, 0), m.Row(300, 150, "Some prose here.", 0.0, 1)]
    base = {"type": "code", "code_body": "x = 1\nSome prose here.", "abs_page": 0, "bbox": BOX}
    base |= {"code_caption": [LISTING], "code_footnote": [PROSE], "_imgdir": "/x"}
    parts = [
        {"type": "code", "code_body": "x = 1", "bbox": [100, 100, 900, 125]},
        {"type": "text", "text": "Some prose here.", "bbox": [100, 140, 900, 165]},
    ]
    parts = [p | {"abs_page": 0, "_imgdir": "/x"} for p in parts]
    out, st = m.relabel_from_hybrid(
        [base], parts, lambda p, bb: [r for r in rows if m._in_box(r, bb)]
    )
    assert st["code_split"] == 1
    assert [b.get("text") for b in out] == [LISTING, None, "Some prose here.", PROSE]
