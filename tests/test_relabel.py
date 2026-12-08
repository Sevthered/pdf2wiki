# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Tests for relabel_from_hybrid: the hybrid layout replaces a pipeline block that the pipeline
layout model mislabeled (a code listing or a figure called "equation", a boxed exercise called one
"code" block). The block shapes are reduced from real pages of two published books."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from pdf2wiki.convert import merge as m
from pdf2wiki.convert.block import Block


def blk(t, bb, page=7, **kw):
    d = {"type": t, "bbox": list(bb), "abs_page": page, "_imgdir": "/x"}
    d.update(kw)
    return d


def layer(rows):
    """A fake text layer: rows = [(cx, cy, text, mono share, block number)] on page 7."""

    def lines_at(page, bb):
        return [r for r in rows if page == 7 and m._in_box(r, bb)]

    return lines_at


def relabel(base, hy, rows):
    return m.relabel_from_hybrid(base, hy, layer(rows))


# A REPL listing that the pipeline called an "equation"; hybrid saw code.
REPL = [
    (400, 90, ">>> b = ((-1, 0), (0, 2))", 1.0, 0),
    (400, 110, ">>> matrix_multiply(a,b)", 1.0, 0),
    (400, 130, "((-10, -1), (-2, 5))", 1.0, 0),
]


def test_equation_over_code_becomes_textlayer_code():
    base = [blk("equation", (169, 76, 873, 153), text="$$ > > > \\textnormal{b} $$")]
    hy = [blk("code", (169, 76, 875, 154), code_body="```txt\n>>> b = ((-1, 0), (0, 2))\n```")]
    out, st = relabel(base, hy, REPL)
    assert st["eq_to_code"] == 1 and len(out) == 1
    c = out[0]
    assert c["type"] == "code" and c["_tl_code"] and c["sub_type"] == "txt"
    assert c["code_body"] == "\n".join(r[2] for r in REPL)  # tokens from the PDF, not the VLM


def test_equation_over_figure_becomes_image():
    base = [blk("equation", (171, 331, 847, 506), text="$$ \\hat{g} = \\omega $$")]
    hy = [blk("image", (169, 333, 849, 506), img_path="images/f55.jpg")]
    out, st = relabel(base, hy, [])
    assert st["eq_to_figure"] == 1 and out[0]["type"] == "image"


def test_real_equation_kept():
    base = [blk("equation", (370, 833, 672, 891), text="$$ C $$")]
    hy = [blk("equation", (372, 833, 674, 891), text="$$ C = \\left( $$")]
    out, st = relabel(base, hy, [])
    assert out == base and sum(st.values()) == 0


def test_equation_with_only_text_kept():
    base = [blk("equation", (300, 300, 700, 350), text="$$ x^2 $$")]
    out, _ = relabel(base, [blk("text", (300, 300, 700, 350), text="x2")], [])
    assert out == base


def test_equation_under_figure_kept():
    # a figure crop that only overlaps a real formula must not replace it
    base = [blk("equation", (300, 500, 700, 560), text="$$ E=mc^2 $$")]
    out, _ = relabel(base, [blk("image", (250, 420, 750, 560), img_path="images/f.jpg")], [])
    assert out == base


# A boxed exercise that the pipeline returned as ONE code block: prose, code and margin notes.
EX = [
    (500, 140, "Write a function infer_matrix(n, transformation) that", 0.6, 0),  # inline code
    (300, 296, "def infer_matrix(n, transformation):", 1.0, 1),
    (300, 311, "    def standard_basis_vector(i):", 1.0, 1),
    (300, 326, "        return tuple(1 if i==j else 0 for j in range(1,n+1))", 1.0, 1),
    (800, 300, "Creates the standard basis", 0.0, 2),
    (800, 315, "as a list of n vectors", 0.0, 2),
    (400, 530, ">>> from math import pi", 1.0, 3),
]
EX_HY = [
    blk("text", (207, 127, 875, 247), text="Exercise 5.1 Write a function infer\\_matrix(n) that"),
    blk(
        "code",
        (210, 265, 881, 457),
        sub_type="algorithm",
        code_body='<div class="mineru-algorithm">\ndef infer_matrix(n, transformation):',
    ),
    blk("text", (209, 469, 792, 487), text="We can test this on a linear transformation:"),
    blk("code", (210, 498, 860, 573), code_body="```python\n>>> from math import pi\n```"),
]


def test_exercise_box_split_into_hybrid_parts():
    base = [blk("code", (205, 117, 885, 588), sub_type="algorithm", code_body="Exercise 5.1 ...")]
    out, st = relabel(base, EX_HY, EX)
    assert st["code_split"] == 1 and st["refused"] == 0
    assert [b["type"] for b in out] == ["text", "code", "text", "text", "code"]
    assert out[1]["code_body"].split("\n")[2].startswith("        return tuple(")
    assert out[1]["sub_type"] == ""  # '<div' is no language
    assert out[2]["text"] == "Code annotations: Creates the standard basis as a list of n vectors"
    assert out[4]["sub_type"] == "python" and out[4]["code_body"] == ">>> from math import pi"


def test_split_refused_when_code_would_be_lost():
    # hybrid saw the prose and only the REPL code; the def lines would vanish
    base = [blk("code", (205, 117, 885, 588), code_body="...")]
    out, st = relabel(base, [EX_HY[0], EX_HY[2], EX_HY[3]], EX)
    assert out == base and st["refused"] == 1


def test_code_lines_hybrid_called_text_refused():
    base = [blk("code", (190, 82, 858, 178), code_body="# The point\np2_delta = 0.0001")]
    hy = [blk("text", (190, 82, 858, 178), text="\\# The point p2\\_delta = 0.0001")]
    rows = [(500, 100, "# The point", 1.0, 0), (500, 120, "p2_delta = 0.0001", 1.0, 0)]
    out, _ = relabel(base, hy, rows)
    assert out == base  # hybrid saw no code: the pipeline code block stays


def test_prose_box_without_code_split():
    base = [blk("code", (190, 82, 858, 178), code_body="(continued)\nSo s (Av) and A(sv) give")]
    hy = [
        blk("text", (193, 93, 288, 109), text="(continued)"),
        blk("text", (190, 114, 856, 174), text="So s (Av) and A(sv) give the same results"),
    ]
    rows = [(500, 140, "So s (Av) and A(sv) give", 0.0, 0), (500, 600, "def f():", 1.0, 1)]
    out, _ = relabel(base, hy, rows)
    assert out == base  # no code part: kept, as for serif pseudocode (the safe side)


def test_plain_code_block_untouched():
    base = [blk("code", (193, 270, 630, 373), code_body="def f():\nreturn 1")]
    hy = [blk("code", (193, 270, 630, 373), code_body="```python\ndef f():\n    return 1\n```")]
    out, st = relabel(base, hy, [(300, 300, "def f():", 1.0, 0)])
    assert out == base and sum(st.values()) == 0


def test_other_pages_ignored():
    base = [blk("equation", (169, 76, 873, 153), page=8, text="$$ x $$")]
    out, _ = relabel(base, [blk("code", (169, 76, 875, 154), page=7, code_body="x")], REPL)
    assert out == base


def test_code_part_without_text_layer_marked_hybrid_only():
    base = [blk("equation", (169, 76, 873, 153), text="$$ x $$")]
    hy = [blk("code", (169, 76, 875, 154), code_body="```python\nx = 1\n```")]
    out, st = relabel(base, hy, [])
    assert out[0].get("_hy_code_only") and st["code_hybrid_only"] == 1
    assert "code from the hybrid VLM only" in m.render(Block.from_dict(out[0]))


def test_pipeline_code_never_replaced_by_vlm_only_code():
    base = [blk("code", (190, 82, 858, 300), code_body="for x in y:\n    f(x)")]
    hy = [
        blk("text", (190, 82, 858, 120), text="Intro"),
        blk("code", (190, 130, 858, 300), code_body="for x in y:\n  f(z)"),
    ]
    rows = [
        (500, 100, "Intro", 0.0, 0),
        (300, 200, "for x in y:", 0.0, 1),
        (300, 220, "    f(x)", 0.0, 1),
        (300, 800, "def g():", 1.0, 2),  # monospace elsewhere on the page
    ]
    out, st = relabel(base, hy, rows)
    assert out == base and st["refused"] == 1


def test_unknown_code_font_refused():
    base = [blk("code", (190, 82, 858, 178), code_body="for x in y:\n    f(x)")]
    hy = [blk("text", (190, 82, 858, 178), text="for x in y: f(x)")]
    rows = [(500, 100, "for x in y:", 0.0, 0), (500, 120, "    f(x)", 0.0, 0)]
    out, _ = relabel(base, hy, rows)
    assert out == base


def test_split_listing_halves_never_duplicated():
    # two pipeline halves of one listing; the hybrid code block lies inside neither half
    base = [
        blk("equation", (169, 76, 873, 112), text="$$ a $$"),
        blk("equation", (169, 114, 873, 153), text="$$ b $$"),
    ]
    out, st = relabel(base, [blk("code", (169, 76, 875, 154), code_body="x")], REPL)
    assert out == base and sum(st.values()) == 0


def test_part_not_reused_by_overlapping_neighbour():
    rows = [
        (300, 150, "def f():", 1.0, 0),
        (300, 250, "    return 1", 1.0, 0),
        (300, 370, "Then call it.", 0.0, 1),
    ]
    base = [
        blk("code", (100, 100, 500, 200), code_body="def f():"),
        blk("code", (100, 180, 500, 420), code_body="return 1 Then call it."),
    ]
    hy = [
        blk("text", (100, 100, 500, 130), text="Intro"),
        blk("code", (100, 135, 500, 300), code_body="def f():"),
        blk("text", (100, 320, 500, 420), text="Then call it."),
    ]
    out, _ = relabel(base, hy, rows)
    bodies = [b.get("code_body") or "" for b in out if b["type"] == "code"]
    assert sum("def f():" in x for x in bodies) == 1


def test_later_pipeline_block_never_dropped():
    base = [
        blk("code", (100, 100, 900, 300), code_body="def f(): pass"),
        blk("code", (150, 305, 800, 335), code_body="x = compute()"),
    ]
    hy = [
        blk("text", (100, 100, 900, 190), text="Intro"),
        blk("code", (100, 200, 900, 290), code_body="def f(): pass"),
    ]
    rows = [
        (500, 150, "Intro", 0.0, 0),
        (300, 250, "def f(): pass", 1.0, 1),
        (300, 320, "x = compute()", 1.0, 2),
    ]
    out, _ = relabel(base, hy, rows)
    assert any(b.get("code_body") == "x = compute()" for b in out)


def test_code_part_reaching_into_neighbour_not_adopted():
    base = [
        blk("text", (100, 100, 900, 180), text="def f(a):"),
        blk("equation", (100, 185, 900, 260), text="$$ r $$"),
    ]
    hy = [blk("code", (100, 100, 900, 260), code_body="def f(a):\n    return a")]
    rows = [(300, 140, "def f(a):", 1.0, 0), (300, 220, "    return a", 1.0, 0)]
    out, _ = relabel(base, hy, rows)
    assert out == base


def test_text_part_reaching_outside_not_adopted():
    base = [
        blk("text", (100, 100, 900, 200), text="Para A"),
        blk("equation", (100, 150, 900, 300), text="$$ x $$"),
    ]
    hy = [
        blk("text", (100, 100, 900, 220), text="Para A"),
        blk("code", (100, 225, 900, 300), code_body="x"),
    ]
    out, _ = relabel(base, hy, [(300, 260, "x = 1", 1.0, 0)])
    assert sum(b.get("text") == "Para A" for b in out) == 1


def test_code_rows_clipped_to_pipeline_block():
    base = [
        blk("code", (100, 100, 900, 300), code_body="..."),
        blk("code", (100, 322, 900, 345), code_body="y = 2"),
    ]
    hy = [
        blk("text", (100, 100, 900, 115), text="Intro"),
        blk("code", (100, 120, 900, 340), code_body="```python\nx = 1\n```"),
    ]
    rows = [(500, 108, "Intro", 0.0, 0), (300, 200, "x = 1", 1.0, 1), (300, 330, "y = 2", 1.0, 2)]
    out, _ = relabel(base, hy, rows)
    assert [b.get("code_body") for b in out if b["type"] == "code"] == ["x = 1", "y = 2"]


def test_margin_note_outside_hybrid_code_box_kept():
    base = [blk("code", (205, 117, 960, 588), code_body="...")]
    hy = [
        blk("text", (207, 127, 875, 247), text="Exercise 5.1 Write a function"),
        blk("code", (210, 265, 881, 457), code_body="```python\ndef f():\n```"),
    ]
    rows = [
        (500, 140, "Exercise 5.1 Write a function", 0.0, 0),
        (300, 300, "def f():", 1.0, 1),
        (930, 300, "Creates the basis", 0.0, 2),
    ]
    out, st = relabel(base, hy, rows)
    assert st["code_split"] == 1 and out[-1].get("text") == "Code annotations: Creates the basis"


def test_serif_comment_line_stays_in_code():
    base = [blk("equation", (169, 76, 873, 153), text="$$ x $$")]
    hy = [blk("code", (169, 76, 875, 154), code_body="```python\nx\n```")]
    rows = [
        (400, 90, "x = 1", 1.0, 0),
        (400, 110, "# the answer", 0.0, 0),
        (850, 100, "Sets x", 0.0, 1),
    ]
    out, _ = relabel(base, hy, rows)
    assert out[0]["code_body"] == "x = 1\n# the answer"
    assert out[1]["text"] == "Code annotations: Sets x"


def test_prose_note_with_inline_code_is_annotation():
    base = [blk("equation", (169, 76, 873, 153), text="$$ x $$")]
    hy = [blk("code", (169, 76, 875, 154), code_body="```python\nx\n```")]
    rows = [(400, 90, "x = f(1)", 1.0, 0), (850, 100, "Calls f twice", 0.1, 1)]
    out, _ = relabel(base, hy, rows)
    assert out[0]["code_body"] == "x = f(1)" and out[1]["text"] == "Code annotations: Calls f twice"


def test_running_header_in_pipeline_box_dropped():
    base = [blk("code", (100, 30, 900, 400), code_body="...")]
    hy = [
        blk("header", (100, 30, 900, 50)),
        blk("text", (100, 60, 900, 120), text="Intro"),
        blk("code", (100, 130, 900, 400), code_body="```python\nx = 1\n```"),
    ]
    rows = [
        (500, 40, "Chapter 18 - Model Object - A Book Title", 0.0, 0),
        (500, 90, "Intro", 0.0, 1),
        (300, 200, "x = 1", 1.0, 2),
    ]
    out, _ = relabel(base, hy, rows)
    assert [b["type"] for b in out] == ["text", "code"]


def test_figure_leftovers_not_called_code_annotations():
    base = [blk("equation", (171, 331, 847, 520), text="$$ g $$")]
    hy = [blk("image", (169, 333, 849, 480), img_path="images/f.jpg")]
    out, st = relabel(base, hy, [(500, 505, "Fourth column", 0.0, 0)])
    assert st["eq_to_figure"] == 1 and out[-1]["text"] == "Figure text: Fourth column"


def test_sub_type_falls_back_to_hybrid_field():
    base = [blk("equation", (169, 76, 873, 153), text="$$ x $$")]
    hy = [blk("code", (169, 76, 875, 154), sub_type="python", code_body=">>> b = 1")]
    out, _ = relabel(base, hy, REPL)
    assert out[0]["sub_type"] == "python"


def test_vlm_only_code_unwrapped():
    base = [blk("equation", (169, 76, 873, 153), text="$$ x $$")]
    body = '<div class="mineru-algorithm" style="x">\nwhile q:\n    q.pop()\n</div>'
    hy = [blk("code", (169, 76, 875, 154), sub_type="algorithm", code_body=body)]
    out, _ = relabel(base, hy, [])
    assert out[0]["code_body"] == "while q:\n    q.pop()" and out[0]["sub_type"] == ""


def test_common_line_elsewhere_does_not_hide_a_lost_one():
    base = [blk("code", (190, 82, 858, 400), code_body="...")]
    hy = [
        blk("code", (190, 82, 858, 150), code_body="```c\nint a;\n}\n```"),
        blk("text", (190, 200, 858, 400), text="} more text"),
    ]
    rows = [(300, 100, "int a;", 1.0, 0), (300, 120, "}", 1.0, 0), (300, 300, "}", 1.0, 1)]
    out, st = relabel(base, hy, rows)
    assert out == base and st["refused"] == 1


def test_code_lines_in_reading_order_and_baseline_joined():
    rows = [
        (300, 330, "    return x", 1.0, 1),
        (250, 300, "def f(a,", 1.0, 1),
        (450, 301, "b):", 1.0, 1),
    ]
    assert m.code_from_rows(rows) == "def f(a, b):\n    return x"


def test_callouts_stripped_from_textlayer_code():
    rows = [(300, 300, "def f():", 1.0, 1), (300, 315, "    return 1 " + chr(0x2776), 1.0, 1)]
    assert m.code_from_rows(rows) == "def f():\n    return 1"


# ---- review round 1 of the port ----


def test_serif_pseudocode_hybrid_calls_text_kept():
    # pipeline: code; hybrid: text only; inline Courier elsewhere on the page
    base = [blk("code", (190, 82, 858, 300), code_body="INSERT(T, z)\n  y = NIL")]
    hy = [blk("text", (190, 82, 858, 300), text="INSERT(T, z) y = NIL")]
    rows = [
        (300, 100, "INSERT(T, z)", 0.0, 0),
        (300, 120, "  y = NIL", 0.0, 0),
        (300, 700, "x", 1.0, 1),
    ]
    out, _ = relabel(base, hy, rows)
    assert out == base


def test_code_part_with_mono_only_outside_clip_refused():
    # the hybrid code box is 85 % inside; its only monospace line lies in the 15 % outside
    base = [blk("code", (100, 100, 900, 300), code_body="x = 1")]
    hy = [
        blk("text", (100, 100, 900, 150), text="Intro"),
        blk("code", (100, 160, 900, 330), code_body="x = l  # VLM"),
    ]
    rows = [(500, 120, "Intro", 0.0, 0), (300, 320, "x = 1", 1.0, 1)]
    out, st = relabel(base, hy, rows)
    assert out == base and st["refused"] == 1


def test_note_in_its_own_text_part_not_repeated():
    # the hybrid code box overlaps a margin note that hybrid also returned as a text block
    base = [blk("code", (100, 100, 960, 400), code_body="...")]
    hy = [
        blk("code", (100, 100, 900, 400), code_body="x = 1"),
        blk("text", (850, 200, 960, 240), text="Sets x"),
    ]
    rows = [(300, 150, "x = 1", 1.0, 0), (900, 220, "Sets x", 0.0, 1)]
    out, _ = relabel(base, hy, rows)
    assert sum("Sets x" in (b.get("text") or "") for b in out) == 1


def test_stray_space_is_not_indentation():
    assert not m._indent_trusted("def f():\n return x\ny = 2")
    assert m._indent_trusted("def f():\n    return x")
    tl = blk("code", (210, 265, 881, 457), code_body="def f():\n return x", _tl_code=True)
    hy = [blk("code", (210, 265, 881, 457), code_body="def f():\n    return x")]
    final, st = m.merge([tl], hy, set())
    assert st["code_textlayer"] == 0 and final[0]["code_body"] == "def f():\n    return x"


def test_empty_hybrid_code_block_not_adopted():
    base = [blk("equation", (169, 76, 873, 153), text="$$ x $$")]
    out, _ = relabel(base, [blk("code", (169, 76, 875, 154), code_body="")], REPL)
    assert out == base


def test_list_inside_box_adopted():
    base = [blk("code", (100, 100, 900, 400), code_body="...")]
    hy = [
        blk("text", (100, 100, 900, 140), text="Steps:"),
        blk("list", (100, 150, 900, 250), list_items=["one", "two"]),
        blk("code", (100, 260, 900, 400), code_body="x = 1"),
    ]
    rows = [(300, 120, "Steps:", 0.0, 0), (300, 200, "one", 0.0, 1), (300, 300, "x = 1", 1.0, 2)]
    out, st = relabel(base, hy, rows)
    assert [b["type"] for b in out] == ["text", "list", "code"] and st["code_split"] == 1


def test_unknown_hybrid_kind_in_region_refused():
    base = [blk("code", (100, 100, 900, 400), code_body="...")]
    hy = [
        blk("text", (100, 100, 900, 140), text="Intro"),
        blk("aside_text", (100, 150, 900, 250), text="Note"),
        blk("code", (100, 260, 900, 400), code_body="x = 1"),
    ]
    rows = [(300, 120, "Intro", 0.0, 0), (300, 200, "Note", 0.0, 1), (300, 300, "x = 1", 1.0, 2)]
    out, st = relabel(base, hy, rows)
    assert out == base and st["refused"] == 1


def test_prose_after_code_in_same_text_block_not_code():
    base = [blk("equation", (169, 76, 873, 153), text="$$ x $$")]
    hy = [blk("code", (169, 76, 875, 154), code_body="x")]
    rows = [(400, 90, "x = 1", 1.0, 0), (400, 130, "This prints the result.", 0.0, 0)]
    out, _ = relabel(base, hy, rows)
    assert out[0]["code_body"] == "x = 1"
    assert out[1]["text"] == "Code annotations: This prints the result."


def test_side_note_follows_its_code():
    base = [blk("code", (100, 100, 960, 400), code_body="...")]
    hy = [
        blk("text", (100, 100, 700, 130), text="Intro"),
        blk("code", (100, 150, 700, 400), code_body="x = 1"),
        blk("text", (720, 148, 960, 200), text="Sets x"),
    ]
    rows = [(300, 115, "Intro", 0.0, 0), (300, 200, "x = 1", 1.0, 1), (840, 170, "Sets x", 0.0, 2)]
    out, _ = relabel(base, hy, rows)
    assert [b.get("text") or b["type"] for b in out] == ["Intro", "code", "Sets x"]


# ---- merge() and render() with relabelled blocks ----


def test_merge_keeps_textlayer_code_exact():
    tl = blk("code", (210, 265, 881, 457), code_body="def f():\n    return 1", _tl_code=True)
    hy = [blk("code", (210, 265, 881, 457), code_body="```python\ndef f():\n  return l\n```")]
    final, st = m.merge([tl], hy, set())
    assert final[0]["code_body"] == "def f():\n    return 1" and st["code_textlayer"] == 1


def test_merge_flat_textlayer_code_still_compared():
    # glyph-positioned indentation: the text layer is flat, so hybrid's indentation is wanted
    tl = blk("code", (210, 265, 881, 457), code_body="def f():\nreturn 1", _tl_code=True)
    hy = [blk("code", (210, 265, 881, 457), code_body="def f():\n    return 1")]
    final, st = m.merge([tl], hy, set())
    assert st["code_textlayer"] == 0 and st["code_verified"] == 1
    assert final[0]["code_body"] == "def f():\n    return 1"


def test_merge_flat_textlayer_keeps_relabel_language():
    tl = blk(
        "code", (210, 265, 881, 457), code_body="def f():\nreturn 1", sub_type="", _tl_code=True
    )
    body = '<div class="mineru-algorithm">\ndef f():\n    return 1\n</div>'
    hy = [blk("code", (210, 265, 881, 457), sub_type="algorithm", code_body=body)]
    final, _ = m.merge([tl], hy, set())
    assert final[0]["sub_type"] == "" and "<div" not in final[0]["code_body"]


def test_flat_textlayer_code_without_match_not_restripped():
    tl = blk("code", (210, 265, 881, 457), code_body="1 2\n3 4\n5 6", _tl_code=True)
    final, st = m.merge([tl], [], set())
    assert final[0]["code_body"] == "1 2\n3 4\n5 6" and st["code_textlayer"] == 1


def test_merge_hybrid_only_code_kept_with_warning():
    b = blk("code", (210, 265, 881, 457), code_body="x = 1", _hy_code_only=True)
    final, st = m.merge([b], [], set())
    assert st["code_hybrid_only"] == 1 and final[0]["_code_path"] == "hybrid_only"
    assert "hybrid VLM only" in m.render(Block.from_dict(final[0]))


# ---- the text layer reader ----


class _Page:
    def __init__(self, rotation):
        self.rotation = rotation

    class rect:
        width, height = 500, 700

    def get_text(self, kind):
        line = {"spans": [{"text": "x = 1", "font": "Courier"}], "bbox": (10, 10, 50, 20)}
        return {"blocks": [{"lines": [line]}]}


class _Doc:
    page_count = 1

    def __init__(self, rotation):
        self.rotation = rotation

    def __getitem__(self, i):
        return _Page(self.rotation)


def test_rotated_page_gives_no_rows():
    said = []
    assert m.page_lines(_Doc(90), 0, {}, said.append) == []
    assert said and "rotated" in said[0]
    rows = m.page_lines(_Doc(0), 0, {}, said.append)
    assert [r[2] for r in rows] == ["x = 1"] and rows[0][3] == 1.0


def test_inside_share():
    assert m._inside([0, 0, 10, 10], [0, 0, 100, 100]) == 1.0
    assert m._inside([0, 0, 10, 10], [5, 0, 100, 100]) == 0.5
    assert m._inside(None, [0, 0, 1, 1]) == 0.0


# ---- review round 2 of the port ----


def test_only_the_algorithm_wrapper_is_stripped():
    html = "<div>\n  <p>hi</p>\n</div>"
    assert m.strip_algorithm_html(html) == html  # real HTML code stays whole
    wrapped = '<div class="mineru-algorithm" style="x">\nfor x in y:\n    f(x)\n</div>'
    assert m.strip_algorithm_html(wrapped) == "for x in y:\n    f(x)"


def test_monospace_flag_counts_without_a_known_font_name():
    class P(_Page):
        def get_text(self, kind):
            span = {"text": "x = 1", "font": "SFTT1000", "flags": 8}  # bit 3: monospaced
            return {"blocks": [{"lines": [{"spans": [span], "bbox": (10, 10, 50, 20)}]}]}

    class D(_Doc):
        def __getitem__(self, i):
            return P(0)

    assert m.page_lines(D(0), 0, {}, print)[0][3] == 1.0
    assert m.MONO_FONT.search("NimbusMonL-Regu") and m.MONO_FONT.search("TeXGyreCursor-Regular")


def test_line_just_outside_the_block_is_not_a_note():
    base = [blk("equation", (169, 76, 873, 153), text="$$ x $$")]
    hy = [blk("code", (169, 76, 873, 120), code_body="x")]  # no part reaches the bottom edge
    rows = [(400, 90, "x = 1", 1.0, 0), (400, 156, "The next paragraph starts here.", 0.0, 1)]
    out, _ = relabel(base, hy, rows)
    assert [b["type"] for b in out] == ["code"] and out[0]["code_body"] == "x = 1"


def test_text_part_partly_outside_not_adopted():
    # 10 % of the text part lies outside the pipeline block: its text could repeat a neighbour
    base = [blk("code", (100, 100, 900, 300), code_body="...")]
    hy = [
        blk("text", (100, 90, 900, 190), text="Intro"),
        blk("code", (100, 200, 900, 300), code_body="x = 1"),
    ]
    out, _ = relabel(base, hy, [(300, 250, "x = 1", 1.0, 0)])
    assert out == base


def test_comment_far_below_the_code_is_not_code():
    base = [blk("equation", (169, 76, 873, 300), text="$$ x $$")]
    hy = [blk("code", (169, 76, 873, 300), code_body="x")]
    rows = [
        (400, 90, "x = 1", 1.0, 0),
        (400, 280, "% of requests that time out is shown below", 0.0, 0),
    ]
    out, _ = relabel(base, hy, rows)
    assert out[0]["code_body"] == "x = 1"
