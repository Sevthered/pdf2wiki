# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Code indentation from the PDF text layer (#183).

The pipeline pass drops the leading whitespace of code lines, and the hybrid VLM guesses it. The
text layer is the authority when the PDF draws the indentation as space glyphs, or places each line
at its indented x position. Fixture lines are real: Neural Networks from Scratch in Python (PDF pages
142-147) and Designing AI Agents MEAP v3 (PDF page 67, a Type3 code font).
"""

import json
import os
import sys

import pymupdf
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from pdf2wiki.config import Config
from pdf2wiki.convert import cloud
from pdf2wiki.convert import merge as cm
from pdf2wiki.convert.block import Block

ZW = chr(0x200B)  # the book's text layer puts a zero-width space between most tokens


def pool(*raw):
    """Text-layer lines as page_mono_lines builds them: (match key, leading width, leading tab)."""
    return [cm.pool_entry(t) for t in raw]


# --- p142: hybrid nested the top-level lines into the def body. Valid Python, wrong program. ---
P142 = pool(
    "import " + ZW + "matplotlib.pyplot " + ZW + "as " + ZW + "plt ",
    "import " + ZW + "numpy " + ZW + "as " + ZW + "np ",
    "def " + ZW + "f" + ZW + "(" + ZW + "x" + ZW + "): ",
    "    " + ZW + "return " + ZW + "2" + ZW + "*" + ZW + "x" + ZW + "**" + ZW + "2 ",
    "# np.arange(start, stop, step) to give us smoother line ",
    "x "
    + ZW
    + "= "
    + ZW
    + "np.arange("
    + ZW
    + "0"
    + ZW
    + ", "
    + ZW
    + "5"
    + ZW
    + ", "
    + ZW
    + "0.001"
    + ZW
    + ") ",
    "y " + ZW + "= " + ZW + "f(x) ",
)
HYBRID_WRONG = """import matplotlib.pyplot as plt
import numpy as np
def f(x):
    return 2*x**2
    # np.arange(start, stop, step) to give us smoother line
    x = np.arange(0, 5, 0.001)
    y = f(x)"""
RIGHT = """import matplotlib.pyplot as plt
import numpy as np
def f(x):
    return 2*x**2
# np.arange(start, stop, step) to give us smoother line
x = np.arange(0, 5, 0.001)
y = f(x)"""


def test_fixes_wrong_nesting():
    new, verdict = cm.reindent_from_pool(HYBRID_WRONG, P142)
    assert verdict == "fixed"
    assert new == RIGHT


def test_correct_block_is_same():
    assert cm.reindent_from_pool(RIGHT, P142) == (RIGHT, "same")


def test_fence_and_blank_lines_kept():
    body = (
        "```python\n"
        + HYBRID_WRONG.replace("import numpy as np\n", "import numpy as np\n\n")
        + "\n```"
    )
    new, verdict = cm.reindent_from_pool(body, P142)
    assert verdict == "fixed"
    assert new.startswith("```python\n") and new.endswith("\n```")
    assert "\n\ndef f(x):" in new
    assert "\n# np.arange" in new


def test_markdown_escapes_still_match():
    # pipeline bodies carry markdown escapes (\_ \*): the match key must see through them
    bs = chr(92)
    body = "def f(x):\nreturn 2" + bs + "*x" + bs + "*" + bs + "*2"
    new, verdict = cm.reindent_from_pool(body, pool("def f(x): ", "    return 2*x**2 "))
    assert verdict == "fixed"
    assert new.split("\n")[1].startswith("    return")


# --- p145: a flat pipeline body whose `return` sat outside its def. ---
def test_flat_pipeline_return_indented():
    body = (
        "def approximate_tangent_line(x, approximate_derivative):\n"
        "return approximate_derivative*x + b"
    )
    p = pool(
        "def "
        + ZW
        + "approximate_tangent_line"
        + ZW
        + "("
        + ZW
        + "x"
        + ZW
        + ", "
        + ZW
        + "approximate_derivative"
        + ZW
        + "): ",
        "    "
        + ZW
        + "return "
        + ZW
        + "approximate_derivative"
        + ZW
        + "*"
        + ZW
        + "x "
        + ZW
        + "+ "
        + ZW
        + "b ",
    )
    new, verdict = cm.reindent_from_pool(body, p)
    assert verdict == "fixed"
    assert new.endswith("\n    return approximate_derivative*x + b")


# --- negative controls: the text layer must not overrule when it cannot vouch ---
def test_partial_match_unchanged():
    body = HYBRID_WRONG + "\nplt.plot(x, y)"  # last line not in the pool
    assert cm.reindent_from_pool(body, P142) == (body, "partial")


def test_text_layer_without_indent_keeps_the_body():
    flat = [(k, 0, False) for k, _, _ in P142]
    assert cm.reindent_from_pool(RIGHT, flat) == (RIGHT, "noindent")


def test_flat_layer_never_vouches():
    body = "def f():\nreturn 1"
    assert cm.reindent_from_pool(body, pool("def f():", "return 1")) == (body, "noindent")


def test_repl_tail_ignored_by_parse_check():
    body = (
        "def tangent_line(x):\nreturn approximate_derivative*x + b\nprint(1)\n>>>\n"
        "(2, 8) (2.0001, 8.0008)"
    )
    p = pool(
        "def tangent_line(x):",
        "    return approximate_derivative*x + b",
        "print(1)",
        ">>>",
        "(2, 8) (2.0001, 8.0008)",
    )
    new, verdict = cm.reindent_from_pool(body, p)
    assert verdict == "fixed"
    assert "\n    return approximate_derivative" in new


def test_both_unparsable_applied_not_vouched():
    body = "def f(:\nreturn 1"
    new, verdict = cm.reindent_from_pool(body, pool("def f(:", "    return 1"))
    assert (verdict, new) == ("fixed_unparsed", "def f(:\n    return 1")


def test_suspect_result_rejected():
    body = "def f():\n    if x:\n        return 1"
    p = pool("def f():", "      if x:", "    return 1")
    assert cm.reindent_from_pool(body, p) == (body, "suspect")


def test_nbsp_indent_counts():
    nb = chr(0xA0)
    body = "def f():\nreturn 1\nx = 2"
    new, verdict = cm.reindent_from_pool(body, pool("def f():", nb * 4 + "return 1", "x = 2"))
    assert (verdict, new) == ("fixed", "def f():\n    return 1\nx = 2")


def test_single_line_needs_no_relative_indent():
    # a one-line block has no relative indentation: never changed
    p = pool("def f():", "    return x", "def g():", "    return x")
    assert cm.reindent_from_pool("return x", p) == ("return x", "noindent")


def test_scattered_match_refused():
    p = pool("def f():", "    a = 1", "print(z)", "    b = 2")
    body = "def f():\na = 1\nb = 2"
    assert cm.reindent_from_pool(body, p) == (body, "partial")


def test_shared_margin_removed():
    body = "import x\ndef f():\n    pass"
    assert cm.reindent_from_pool(body, pool("  import x", "  def f():", "      pass")) == (
        body,
        "same",
    )


def test_callout_marker_ignored_in_key():
    body = "def f():\nreturn 1"
    new, verdict = cm.reindent_from_pool(body, pool("def f():", "    return 1 " + chr(0x2460)))
    assert (verdict, new) == ("fixed", "def f():\n    return 1")


@pytest.mark.parametrize(
    "font",
    [
        "Consolas",
        "CMTT10",
        "LucidaConsole",
        "Monaco",
        "SourceCodePro-Regular",
        "DejaVuSansMono",
        "RobotoMono-Regular",
        "NotoMono",
        "GoMono",
        "FiraCode-Retina",
    ],
)
def test_mono_font_names(font):
    assert cm.MONO_FONT.search(font)


@pytest.mark.parametrize("font", ["MonotypeGaramond", "TimesNewRomanPSMT", "ArialMT", "Barcode39"])
def test_not_mono_font_names(font):
    assert not cm.MONO_FONT.search(font)


def test_twins_with_different_nesting_refused():
    p = pool(
        "def f():",
        "    if a:",
        "        return 0",
        "    else:",
        "        return 1",
        "def g():",
        "    else:",
        "    return 1",
    )
    assert cm.reindent_from_pool("else:\nreturn 1", p) == ("else:\nreturn 1", "partial")


def test_twins_with_same_nesting_fixed():
    # a book repeats a listing ("Putting everything together"): the same nesting twice is fine
    assert cm.reindent_from_pool(HYBRID_WRONG, P142 + P142) == (RIGHT, "fixed")


def test_tab_indent_never_rewritten():
    tab = chr(9)
    body = "all:\n" + tab + "$(CC) -o app main.c"
    p = pool("all:", tab + "$(CC) -o app main.c")
    assert cm.reindent_from_pool(body, p) == (body, "tabs")


def test_empty_body():
    assert cm.reindent_from_pool("```python\n```", P142)[1] == "empty"


# --- Type3 code font: no name, no mono flag, no space glyphs; the indentation is the x position,
# 19.2 pt = 4 glyphs of 4.8 pt. ---
def test_equal_widths_detects_unnamed_monospace():
    # the real /Widths of that Type3 font: 600 for every used glyph, 0 for unused codes
    assert cm.equal_widths([600, 600, 0, 0, 0, 600, 0, 600] + [600] * 20)


def test_equal_widths_refuses_proportional_and_small_subsets():
    assert not cm.equal_widths([278, 556, 556, 722, 333] * 5)  # Helvetica-like
    assert not cm.equal_widths([556] * 10)  # a digits-only subset (page numbers)
    assert not cm.equal_widths([])


def test_x_lead_from_real_positions():
    assert [cm.x_lead(x, 4.8, 75.4) for x in (75.4, 94.6, 113.8, 133.0)] == [0, 4, 8, 12]
    assert cm.x_lead(133.0, 0, 75.4) == 0  # no advance: no information


def test_body_margin_is_the_common_prose_x():
    assert cm.body_margin([72.0, 72.2, 90.0, 72.1, 300.0], [100.0]) == pytest.approx(72.1)
    assert cm.body_margin([], [95.0, 75.4]) == 75.4  # no prose: the leftmost code line
    assert cm.body_margin([], []) == 0


def test_body_margin_keeps_full_precision():
    # 72.4 must not round to 72 and shift a half-glyph inset
    assert cm.body_margin([72.4, 72.4, 72.4], []) == pytest.approx(72.4)


def _listing(text, xs, adv=4.8, margin=75.4, spaces=None):
    spaces = spaces or [0] * len(text)
    return [
        (cm.pool_entry(" " * n + t)[0], n + cm.x_lead(x, adv, margin), False)
        for t, x, n in zip(text, xs, spaces, strict=True)
    ]


TYPE3 = [
    "class ContextItem:",
    "token_estimate: int = 0",
    "def __post_init__(self):",
    "if self.token_estimate == 0:",
    "self.token_estimate = 1",
]
TYPE3_X = [75.4, 94.6, 94.6, 113.8, 133.0]
TYPE3_RIGHT = (
    "class ContextItem:\n    token_estimate: int = 0\n    def __post_init__(self):\n"
    "        if self.token_estimate == 0:\n            self.token_estimate = 1"
)


def test_type3_listing_reindented_from_position():
    assert cm.reindent_from_pool("\n".join(TYPE3), _listing(TYPE3, TYPE3_X)) == (
        TYPE3_RIGHT,
        "fixed",
    )


def test_listing_over_page_break_with_nested_continuation():
    # on the next page every line is nested; the margin there is the prose margin, not the
    # leftmost code line, so the depth survives
    p = _listing(TYPE3[:3], TYPE3_X[:3]) + _listing(TYPE3[3:], TYPE3_X[3:])
    assert cm.reindent_from_pool("\n".join(TYPE3), p) == (TYPE3_RIGHT, "fixed")


def test_smaller_code_font_uses_its_own_advance():
    # a sidebar listing at 4.0 pt per glyph, 16 pt per level
    p = _listing(TYPE3, [60.0, 76.0, 76.0, 92.0, 108.0], adv=4.0, margin=60.0)
    assert cm.reindent_from_pool("\n".join(TYPE3), p) == (TYPE3_RIGHT, "fixed")


def test_space_drawn_listing_on_the_same_page_unaffected():
    # a listing that draws its spaces starts every line at one x: that part cancels
    drawn = _listing(["def f():", "return 1"], [90.0, 90.0], spaces=[0, 4])
    both = drawn + _listing(TYPE3, TYPE3_X)
    assert cm.reindent_from_pool("def f():\nreturn 1", both) == ("def f():\n    return 1", "fixed")
    assert cm.reindent_from_pool("\n".join(TYPE3), both) == (TYPE3_RIGHT, "fixed")


# --- body-font lines that the pipeline block swallowed ---
def test_annotation_legend_lines_do_not_block_the_match():
    body = "class C:\nx = 1  #A\n#A Working memory tier (Tier 1)\n#B Session buffer tier (Tier 2)"
    new, verdict = cm.reindent_from_pool(body, pool("class C:", "    x = 1  #A"))
    assert verdict == "fixed"
    assert new == (
        "class C:\n    x = 1  #A\n#A Working memory tier (Tier 1)\n#B Session buffer tier (Tier 2)"
    )


def test_a_comment_in_code_is_not_a_legend():
    assert not cm.LEGEND.match("# A comment")
    assert not cm.LEGEND.match("#Any")
    assert cm.LEGEND.match("#A Working memory")


def test_capital_comment_inside_code_still_matches():
    body = "for p in pts:\n#X coordinate first\nx = p[0]"
    p = pool("for p in pts:", "    #X coordinate first", "    x = p[0]")
    assert cm.reindent_from_pool(body, p) == (
        "for p in pts:\n    #X coordinate first\n    x = p[0]",
        "fixed",
    )


def test_caption_tail_at_the_top_does_not_block_the_match():
    # the wrapped caption tail opens the pipeline block; it stays and is not Python
    body = "patterns/context_triage.py)\nclass C:\nx = 1"
    new, verdict = cm.reindent_from_pool(body, pool("class C:", "    x = 1"))
    assert (verdict, new) == ("fixed_unparsed", "patterns/context_triage.py)\nclass C:\n    x = 1")


def test_unmatched_line_inside_still_blocks():
    body = "class C:\nnot in the pdf\nx = 1"
    assert cm.reindent_from_pool(body, pool("class C:", "    x = 1")) == (body, "partial")


def test_block_with_no_twin_at_all_changes_nothing():
    new, verdict = cm.reindent_from_pool("a\nb", pool("c"))
    assert new == "a\nb" and verdict in ("partial", "empty")


# --- render: the code-verify comment says where the indentation came from ---
def render(d):
    return cm.render(Block.from_dict(d))


def test_render_marks_unparsed_on_every_path():
    out = render(
        {
            "type": "code",
            "code_body": "def f(:\n    return 1",
            "sub_type": "python",
            "_ti": "unparsed",
        }
    )
    assert "still fails a Python parse check" in out
    out = render({"type": "code", "code_body": "x = 1", "_indent_flag": True, "_ti": "unparsed"})
    assert "hybrid indentation" not in out and "still fails" in out


def test_render_text_layer_settles_a_hybrid_indent_flag():
    out = render(
        {"type": "code", "code_body": "def f():\n    pass", "_indent_flag": True, "_ti": True}
    )
    assert "code-verify" not in out


def test_render_flagged_block_names_the_text_layer():
    out = render(
        {"type": "code", "code_body": "def f():\n    pass", "_code_flag": True, "_ti": True}
    )
    assert "showing pipeline tokens indented from the PDF text layer." in out


def test_render_hybrid_only_vouched_by_the_text_layer():
    out = render({"type": "code", "code_body": "x = 1", "_hy_code_only": True, "_tok_ok": True})
    assert "hybrid VLM only" not in out


# --- the whole pass on a real PDF page (built here) ---
def _pdf(lines, prose_x=72.0):
    """One page: four prose lines at `prose_x`, then Courier lines placed at (x, text)."""
    doc = pymupdf.open()
    pg = doc.new_page()
    y = 80
    for _ in range(4):
        pg.insert_text((prose_x, y), "Body text of the page, long enough to count as prose.")
        y += 14
    for x, text in lines:
        pg.insert_text((x, y), text, fontname="cour", fontsize=8)
        y += 10
    return doc


def _say():
    said = []
    return said, said.append


def test_page_mono_lines_adds_the_position_to_the_drawn_spaces():
    adv = pymupdf.get_text_length("x", fontname="cour", fontsize=8)  # 4.8 pt
    doc = _pdf([(72.0, "def f():"), (72.0 + 4 * adv, "return 1"), (72.0, "    x = 2")])
    said, say = _say()
    got = cm.page_mono_lines(doc, 0, {}, say)
    assert [(k, lead) for k, lead, _ in got] == [("deff():", 0), ("return1", 4), ("x=2", 4)]
    assert said == []


def test_textlayer_indent_fixes_a_flat_block_and_counts_it():
    adv = pymupdf.get_text_length("x", fontname="cour", fontsize=8)
    doc = _pdf([(72.0, "def f():"), (72.0 + 4 * adv, "return 1")])
    final = [
        {"type": "code", "abs_page": 0, "code_body": "def f():\nreturn 1"},
        {"type": "code", "code_body": "x"},  # no page: counted, not touched
        {"type": "text", "abs_page": 0, "text": "def f():"},
    ]
    said, say = _say()
    st = cm.textlayer_indent(final, doc, say)
    assert final[0]["code_body"] == "def f():\n    return 1"
    assert final[0]["_ti"] is True and final[0]["_tok_ok"] is True
    assert st["fixed"] == 1 and st["nopage"] == 1
    assert "_ti" not in final[1]


def test_textlayer_indent_page_without_monospace_is_nomono():
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 80), "Only prose here, long enough to count as prose.")
    final = [{"type": "code", "abs_page": 0, "code_body": "def f():\nreturn 1"}]
    st = cm.textlayer_indent(final, doc, _say()[1])
    assert st["nomono"] == 1 and final[0]["code_body"] == "def f():\nreturn 1"


def test_textlayer_indent_page_out_of_range_is_nomono():
    doc = pymupdf.open()
    doc.new_page()
    final = [{"type": "code", "abs_page": 7, "code_body": "def f():\nreturn 1"}]
    assert cm.textlayer_indent(final, doc, _say()[1])["nomono"] == 1


def test_rotated_page_uses_drawn_spaces_only():
    adv = pymupdf.get_text_length("x", fontname="cour", fontsize=8)
    doc = _pdf([(72.0, "def f():"), (72.0 + 4 * adv, "return 1")])
    doc[0].set_rotation(90)
    got = cm.page_mono_lines(doc, 0, {}, _say()[1])
    assert [lead for _, lead, _ in got] == [0, 0]


def test_the_cloud_merge_takes_the_indentation_from_the_text_layer(tmp_path, monkeypatch):
    # the VLM nests a top-level line into the def: valid Python, wrong program
    adv = pymupdf.get_text_length("x", fontname="cour", fontsize=8)
    pdf = tmp_path / "book.pdf"
    with _pdf([(72.0, "def f():"), (72.0 + 4 * adv, "return 1"), (72.0, "y = f()")]) as doc:
        doc.save(pdf)
    code = {"type": "code", "sub_type": "code", "bbox": [10, 10, 200, 80], "page_idx": 0}
    bodies = {
        "pipeline": "def f():\nreturn 1\ny = f()",
        "vlm": "def f():\n    return 1\n    y = f()",
    }

    def fake_pass(pdf_path, model_version, token, cfg, dest_dir, say, timeout=None):
        os.makedirs(dest_dir)
        with open(os.path.join(dest_dir, "u_content_list.json"), "w", encoding="utf-8") as f:
            json.dump([{**code, "code_body": bodies[model_version]}], f)
        return dest_dir

    monkeypatch.setattr(cloud, "_run_cloud_pass", fake_pass)
    cfg = Config()
    cfg.mineru_cloud.token = "t"
    ok, log = cloud.convert_book_cloud_merge(str(pdf), "book", str(tmp_path / "out"), cfg=cfg)
    assert ok is True, log
    md = (tmp_path / "out" / "book" / "book.md").read_text(encoding="utf-8")
    assert "def f():\n    return 1\ny = f()" in md
    assert "text-layer indent: {'fixed': 1," in log


# --- review round 1 ---
def test_vlm_typo_in_the_first_line_blocks_a_vlm_only_block():
    # a VLM-only body: its twinless first line can be a VLM typo, not body-font text. It must
    # not be dropped, the nesting must not change, and the 'VLM only' warning must stay.
    body = "def f(x)::\n    if a:\n        return 1"
    adv = pymupdf.get_text_length("x", fontname="cour", fontsize=8)
    doc = _pdf([(72.0, "def f(x):"), (72.0 + 4 * adv, "if a:"), (72.0 + 8 * adv, "return 1")])
    final = [{"type": "code", "abs_page": 0, "code_body": body, "_hy_code_only": True}]
    st = cm.textlayer_indent(final, doc, _say()[1])
    assert st["partial"] == 1 and final[0]["code_body"] == body
    assert "_tok_ok" not in final[0]
    assert "hybrid VLM only" in render(final[0])


def test_vlm_only_refuses_the_leading_drop_in_the_pure_core():
    body = "def f(x)::\n    if a:\n        return 1"
    p = pool("def f(x):", "    if a:", "        return 1")
    assert cm.reindent_from_pool(body, p, skip_leading=False) == (body, "partial")


def test_nbsp_body_is_not_trusted_by_the_relabel_path():
    # _indent_trusted must not keep an NBSP-indented body: the NBSP characters would reach the
    # output. Only the pool counts NBSP as a column.
    nb = chr(0xA0)
    assert cm._lead(nb * 4 + "return 1") == 0
    assert cm.pool_entry(nb * 4 + "return 1")[1] == 4
    assert not cm._indent_trusted("def f():\n" + nb * 4 + "return 1")
