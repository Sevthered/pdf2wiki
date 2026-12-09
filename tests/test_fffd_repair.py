# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Tests for repair_fffd: MinerU's text extraction writes U+FFFD for math letters above U+FFFF,
and the PDF text layer has the real character. Also: math boxes in the layout relabel (a boxed
theorem that the pipeline called code), and the shared text-layer reader. The block shapes are reduced from real pages of a published linear algebra book."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from pdf2wiki.convert import merge as m

R = chr(0xFFFD)  # what MinerU writes
# math italic T E k n W, math bold F
T, E, K, N, W, BOLD_F = (chr(c) for c in (0x1D447, 0x1D438, 0x1D458, 0x1D45B, 0x1D44A, 0x1D405))
STAR, IFF, ELEM = chr(0x2217), chr(0x27FA), chr(0x2208)


def fix(text, ref):
    return m.repair_fffd_string(text, ref)


# ---------- repair_fffd_string ----------


def test_simple_letters():
    new, n, left = fix(
        f"(a) {R} is injective {IFF} 0 is not a singular value of $T ;$",
        f"(a) {T}is injective {IFF}0 is not a singular value of {T};",
    )
    assert new.startswith("(a) T is injective") and (n, left) == (1, 0), (new, n, left)


def test_sup_tags_do_not_break_alignment():
    new, _, left = fix(f"dim E(9, {R}<sup>{STAR}</sup>{R}) = 2", f"dim {E}(9,{T}{STAR}{T}) = 2")
    assert new == f"dim E(9, T<sup>{STAR}</sup>T) = 2" and left == 0, new


def test_letter_next_to_inline_formula():
    new, _, left = fix(
        f"If {R} $\\in \\{{ 1 , . . . , n \\}}$ and $k > m$", f"If {K}{ELEM}{{1,...,{N}}} and {K}>m"
    )
    assert new.startswith("If k $") and left == 0, new


def test_markdown_escape_and_several_on_one_line():
    new, n, _ = fix(f"dim range {R} = dim {R} \\- dim null", f"dim range {T}= dim {W}- dim null")
    assert new == "dim range T = dim W \\- dim null" and n == 2, new


def test_each_position_needs_a_character_above_ffff():
    # the counts agree (one each), but the U+FFFD is opposite an ASCII 'c': nothing is guessed
    assert fix(f"{R}b", f"c{T}") == (f"{R}b", 0, 1)


def test_only_characters_above_ffff_are_put_in():
    # the text layer has an ordinary 'x' there: MinerU did not lose it, so nothing is guessed
    new, n, left = fix(f"a {R} b", "a x b")
    assert new == f"a {R} b" and (n, left) == (0, 1), new


def test_unalignable_stays():
    _, n, left = fix(f"{R} totally different words", f"{T} nothing in common at all here")
    assert left + n == 1


def test_no_fffd_untouched():
    assert fix("plain text", T) == ("plain text", 0, 0)


def test_angle_brackets_and_dollars_in_prose_are_not_hidden():
    # '0 < x ... y > 2' is no tag and '$5 ... $10' no formula: the U+FFFD between is repaired
    new, n, left = fix(
        f"if 0 < x then {R} maps, and y > 2 so {R}", f"if 0<x then {T} maps, and y>2 so {W}"
    )
    assert (n, left) == (2, 0), new
    new, n, left = fix(f"costs $5 when {R} and $10 later", f"costs $5 when {T} and $10 later")
    assert (n, left) == (1, 0), new


def test_less_than_letter_in_prose_is_not_a_tag():
    new, n, left = fix(f"if a<b and {R} c>d", f"if a<b and {T} c>d")
    assert (n, left) == (1, 0), new


def test_code_keeps_the_original_character():
    new, n, _ = m.repair_fffd_string(f"x = {R}", f"x = {BOLD_F}", fold=False)
    assert new == f"x = {BOLD_F}" and n == 1, new


# ---------- repair_fffd over blocks ----------


def test_repair_fffd_on_blocks():
    final = [
        {
            "type": "text",
            "text": f"The linear map {R} is injective",
            "bbox": [0, 0, 100, 10],
            "abs_page": 3,
        },
        {
            "type": "list",
            "list_items": [f"{R} is surjective", "ok"],
            "bbox": [0, 20, 100, 30],
            "abs_page": 3,
        },
        {"type": "text", "text": f"no box {R}", "abs_page": 3},
        {"type": "text", "text": "clean", "bbox": [0, 40, 100, 50], "abs_page": 3},
    ]
    rows = {(0, 0): f"The linear map {T}is injective", (0, 20): f"{T}is surjective"}

    def lines_at(page, bb):
        key = (bb[0], bb[1])
        return [(50, 5, rows[key], 0.0, 0)] if key in rows else []

    st = m.repair_fffd(final, lines_at)
    assert final[0]["text"] == "The linear map T is injective", final[0]
    assert final[1]["list_items"] == ["T is surjective", "ok"], final[1]
    assert st == {"blocks": 3, "fixed": 2, "left": 1, "left_in_table_caption_equation": 0}, st


def test_left_counts_tables():
    final = [
        {
            "type": "table",
            "table_body": f"<table><tr><td>{R}</td></tr></table>",
            "bbox": [0, 0, 1, 1],
            "abs_page": 1,
        }
    ]
    assert m.repair_fffd(final, lambda p, bb: [])["left_in_table_caption_equation"] == 1


def test_code_body_repaired_with_the_original_character():
    final = [
        {
            "type": "code",
            "code_body": f"1.6 notation: {R}\nThroughout this book, {R} stands for",
            "bbox": [0, 0, 9, 9],
            "abs_page": 1,
        }
    ]
    rows = [
        (5, 2, f"1.6 notation: {BOLD_F}", 0.0, 0),
        (5, 4, f"Throughout this book, {BOLD_F} stands for", 0.0, 0),
    ]
    st = m.repair_fffd(final, lambda p, bb: rows)
    # code stays byte-exact: the math bold F is not folded to 'F'
    assert (
        final[0]["code_body"]
        == f"1.6 notation: {BOLD_F}\nThroughout this book, {BOLD_F} stands for"
    ), final
    assert st["fixed"] == 2, st


def test_code_body_unaligned_or_bmp_stays():
    final = [{"type": "code", "code_body": f"x = {R}", "bbox": [0, 0, 9, 9], "abs_page": 1}]
    st = m.repair_fffd(final, lambda p, bb: [])  # no text layer
    assert final[0]["code_body"] == f"x = {R}" and st["left"] == 1, st
    st = m.repair_fffd(final, lambda p, bb: [(5, 5, "x = y", 1.0, 0)])  # a BMP char is never put in
    assert final[0]["code_body"] == f"x = {R}" and st["left"] == 1, st


def test_captions_and_equations_never_aligned_but_counted():
    final = [
        {
            "type": "image",
            "image_caption": [f"Figure 7.3 The map {R}"],
            "bbox": [0, 0, 9, 9],
            "abs_page": 1,
        },
        {"type": "image", "image_caption": f"Figure 1 {R}", "bbox": [0, 0, 9, 9], "abs_page": 1},
        {"type": "equation", "text": f"$${R}^{{*}}{R}$$", "bbox": [0, 0, 9, 9], "abs_page": 1},
    ]
    st = m.repair_fffd(
        final, lambda p, bb: [(5, 5, f"Figure 7.3 The map {T}", 0.0, 0)]
    )  # would align
    assert st["fixed"] == 0 and st["left_in_table_caption_equation"] == 4, st
    assert final[1]["image_caption"] == f"Figure 1 {R}"  # a string caption is never split up


# ---------- math boxes in the layout relabel ----------


def blk(t, bb, page=7, **kw):
    d = {"type": t, "bbox": list(bb), "abs_page": page, "_imgdir": "/x"}
    d.update(kw)
    return d


def layer(rows):
    return lambda page, bb: [r for r in rows if page == 7 and m._in_box(r, bb)]


V = chr(0x1D449)
SCRIPT_L = chr(0x2112)
BOX_BODY = (
    "7.65 definition: singular values\n"
    "Suppose $T \\in L(V, W)$ The singular values of $T$ are the nonnegative square\n"
    "roots of the eigenvalues of $T ^ { * } T$ , listed in decreasing order, each included as\n"
    "many times as the dimension of the corresponding eigenspace of $T ^ { * } T$"
)
BOX_ROWS = [
    (500, 92, "7.65 definition: singular values", 0.0, 0),
    (
        500,
        150,
        f"Suppose {T} {ELEM} {SCRIPT_L}({V}, {W}). The singular values of {T} are the nonnegative square",
        0.0,
        1,
    ),
    (
        500,
        170,
        f"roots of the eigenvalues of {T}{STAR}{T}, listed in decreasing order, each included as",
        0.0,
        1,
    ),
    (
        500,
        190,
        f"many times as the dimension of the corresponding eigenspace of {T}{STAR}{T}.",
        0.0,
        1,
    ),
    (500, 600, "elsewhere", 0.0, 2),
]
BOX_HY = [
    blk("text", (192, 85, 858, 100), text="7.65 definition: singular values", text_level=2),
    blk(
        "text",
        (192, 110, 858, 290),
        text="Suppose $T \\in \\mathcal{L}(V, W)$. The singular values of $T$ are "
        "the nonnegative square roots of the eigenvalues of $T^*T$, listed in decreasing order, each "
        "included as many times as the dimension of the corresponding eigenspace of $T^*T$.",
    ),
]
BOX = (190, 80, 860, 300)
ALPHA, BETA = chr(0x3B1), chr(0x3B2)
TITLED_FORMULA = "$\\alpha + \\beta = \\beta + \\alpha$ for all $\\alpha , \\beta \\in C$"
TITLED_ROWS = [
    (500, 92, "1.3 properties of complex arithmetic", 0.0, 0),
    (500, 150, "commutativity", 0.0, 1),
    (500, 170, f"{ALPHA} + {BETA} = {BETA} + {ALPHA} for all {ALPHA}, {BETA} {ELEM} C", 0.0, 1),
    (500, 190, "associativity", 0.0, 1),
]
TITLED_HY = [
    blk("text", (192, 85, 858, 100), text="1.3 properties of complex arithmetic", text_level=2),
    blk(
        "text",
        (192, 110, 858, 290),
        text=f"commutativity {TITLED_FORMULA} associativity",
    ),
]


def test_theorem_box_becomes_hybrid_text():
    base = [blk("code", BOX, sub_type="algorithm", code_body=BOX_BODY)]
    out, st = m.relabel_from_hybrid(base, BOX_HY, layer(BOX_ROWS))
    assert [b["type"] for b in out] == ["text", "text"] and st["box_to_text"] == 1, (st, out)
    assert st["code_split"] == 0, st
    # the title is bold, never a heading
    assert out[0]["text"] == "**7.65 definition: singular values**" and "text_level" not in out[0]


def test_bold_title_is_stripped():
    hy = [dict(BOX_HY[0], text="7.65 definition: singular values "), BOX_HY[1]]
    out, _ = m.relabel_from_hybrid([blk("code", BOX, code_body=BOX_BODY)], hy, layer(BOX_ROWS))
    assert out[0]["text"] == "**7.65 definition: singular values**", out[0]


def test_pseudocode_with_math_stays_code():
    # short-line serif pseudocode that hybrid writes with $...$ is not a prose box
    base = [blk("code", BOX, code_body="INSERT(T, z)\n  $y = NIL$\n  x = T.root\n  while x != NIL")]
    hy = [blk("text", BOX, text="INSERT(T, z) $y = \\mathrm{NIL}$ x = T.root while x != NIL")]
    rows = [
        (500, 100, "INSERT(T, z)", 0.0, 0),
        (500, 120, "y = NIL", 0.0, 0),
        (500, 140, "x = T.root", 0.0, 0),
        (500, 160, "while x != NIL", 0.0, 0),
    ]  # every word is the text layer's
    out, _ = m.relabel_from_hybrid(base, hy, layer(rows))
    assert out == base


def test_box_refused_when_hybrid_words_are_not_the_text_layers():
    # VLM prose that differs from the PDF never replaces it
    text = (
        BOX_HY[1]["text"]
        .replace("nonnegative square roots", "positive cube roots")
        .replace("decreasing order", "random sequence")
        .replace("eigenspace", "subspace")
    )
    hy = [BOX_HY[0], dict(BOX_HY[1], text=text)]
    base = [blk("code", BOX, code_body=BOX_BODY)]
    out, _ = m.relabel_from_hybrid(base, hy, layer(BOX_ROWS))
    assert out == base


def test_box_without_math_stays_code():
    base = [blk("code", BOX, code_body="INSERT(T, z)\n  y = NIL")]
    hy = [blk("text", BOX, text="INSERT(T, z) y = NIL")]
    out, _ = m.relabel_from_hybrid(base, hy, layer([(500, 100, "INSERT(T, z)", 0.0, 0)]))
    assert out == base


def test_box_with_monospace_stays_code():
    # a line that is partly monospace (an inline code name in a hybrid text part) is code: the
    # box passes every other rule, so only the monospace rule keeps the fence
    rows = [BOX_ROWS[0], (*BOX_ROWS[1][:3], 0.6, 1), *BOX_ROWS[2:]]
    base = [blk("code", BOX, code_body=BOX_BODY)]
    out, _ = m.relabel_from_hybrid(base, BOX_HY, layer(rows))
    assert out == base


def test_box_with_hybrid_table_becomes_table():
    body = (
        "list of eigenvalues list of singular values defined only for linear maps\n"
        "context: vector spaces context: inner product spaces $T$ and more words here"
    )
    base = [blk("code", BOX, code_body=body)]
    hy = [
        blk(
            "table",
            (192, 85, 858, 290),
            table_body="<table><tr><td>list of eigenvalues</td></tr></table>",
        )
    ]
    out, st = m.relabel_from_hybrid(base, hy, layer([(500, 100, "list of eigenvalues", 0.0, 0)]))
    assert [b["type"] for b in out] == ["table"] and st["box_to_text"] == 1, (st, out)


def test_box_with_no_words_to_check_is_refused():
    base = [blk("code", BOX, code_body=BOX_BODY)]
    hy = [blk("equation", (192, 110, 858, 290), text="$$ x $$")]
    out, _ = m.relabel_from_hybrid(base, hy, layer(BOX_ROWS))
    assert out == base


def test_table_cells_are_word_checked():
    base = [blk("code", BOX, code_body=BOX_BODY)]
    bad = blk(
        "table",
        (192, 85, 858, 290),
        table_body="<table><tr><td>cube roots in random sequence of subspace</td></tr></table>",
    )
    out, _ = m.relabel_from_hybrid(base, [bad], layer(BOX_ROWS))
    assert out == base


def test_neighbour_monospace_row_does_not_block_a_box():
    rows = [*BOX_ROWS, (300, 303, "x = 1", 1.0, 9)]  # a listing's first row, 3 units below
    out, st = m.relabel_from_hybrid([blk("code", BOX, code_body=BOX_BODY)], BOX_HY, layer(rows))
    assert st["box_to_text"] == 1, (st, out)


def test_box_prose_outside_hybrid_parts_is_box_text():
    # a text-layer row that no hybrid part covers goes into one 'Box text' paragraph
    rows = [*BOX_ROWS, (180, 295, "aside", 0.0, 5)]
    out, st = m.relabel_from_hybrid(
        [blk("code", (100, 80, 860, 300), code_body=BOX_BODY)], BOX_HY, layer(rows)
    )
    assert st["box_to_text"] == 1, (st, out)
    assert out[-1]["text"] == "Box text: aside", out[-1]


def test_titled_list_box_becomes_text():
    # a numbered result with short list lines ('commutativity', a formula) is still a math box
    body = f"1.3 properties of complex arithmetic\ncommutativity\n{TITLED_FORMULA}\nassociativity"
    out, st = m.relabel_from_hybrid(
        [blk("code", BOX, code_body=body)], TITLED_HY, layer(TITLED_ROWS)
    )
    assert st["box_to_text"] == 1, (st, out)


def test_fenced_titled_box_still_titled():
    body = f"```latex\n1.3 properties of complex arithmetic\ncommutativity\n{TITLED_FORMULA}\nassociativity"
    out, st = m.relabel_from_hybrid(
        [blk("code", BOX, code_body=body)], TITLED_HY, layer(TITLED_ROWS)
    )
    assert st["box_to_text"] == 1, (st, out)


def test_lost_math_letter_counts_as_math():
    body = f"1.6 notation: {R}\nThroughout this book, {R} stands for either {R} or {R}."
    hy = [
        blk(
            "text",
            (192, 85, 858, 290),
            text="1.6 notation: F Throughout this book, F stands for either R or C.",
        )
    ]
    rows = [
        (500, 92, f"1.6 notation: {BOLD_F}", 0.0, 0),
        (500, 150, "Throughout this book, F stands for either R or C.", 0.0, 1),
    ]
    out, st = m.relabel_from_hybrid([blk("code", BOX, code_body=body)], hy, layer(rows))
    assert st["box_to_text"] == 1, (st, out)


def test_lost_glyph_that_is_no_math_letter_is_no_math():
    # an emoji or a dingbat that MinerU lost: the text layer holds no math letter there
    body = f"1.6 notation: {R}\nThroughout this book, {R} stands for either R or C."
    hy = [
        blk(
            "text",
            (192, 85, 858, 290),
            text="1.6 notation: Throughout this book, stands for either R or C.",
        )
    ]
    rows = [
        (500, 92, "1.6 notation: " + chr(0x1F600), 0.0, 0),
        (500, 150, "Throughout this book, " + chr(0x2605) + " stands for either R or C.", 0.0, 1),
    ]
    out, _ = m.relabel_from_hybrid([blk("code", BOX, code_body=body)], hy, layer(rows))
    assert [b["type"] for b in out] == ["code"]


def test_short_untitled_pseudocode_still_code():
    # flush-left, so only the prose-length rule keeps the fence: short lines and no result title
    body = "BFS(G, s)\nfor each u in G.V\nu.d = $\\infty$"
    hy = [blk("text", BOX, text="BFS(G, s) for each u in G.V u.d = $\\infty$")]
    rows = [
        (500, 100, "BFS(G, s)", 0.0, 0),
        (500, 120, "for each u in G.V", 0.0, 0),
        (500, 140, "u.d = " + chr(0x221E), 0.0, 0),
    ]
    out, _ = m.relabel_from_hybrid([blk("code", BOX, code_body=body)], hy, layer(rows))
    assert [b["type"] for b in out] == ["code"]


def test_title_rule_needs_the_numbered_lowercase_style():
    assert m.RESULT_TITLE.match("1.20 definition: vector space")
    assert m.RESULT_TITLE.match("Theorem 3.1 Rank")
    assert not m.RESULT_TITLE.match("2.1 Introduction")
    assert not m.RESULT_TITLE.match("Chapter 2")


def test_two_math_letters_for_one_fffd_stay():
    # ambiguous: one U+FFFD, two characters above U+FFFF in the text layer
    bold_a, bold_b = chr(0x1D400), chr(0x1D401)
    assert m.repair_fffd_string(f"a {R} b", f"a {bold_a}{bold_b} b") == (f"a {R} b", 0, 1)
    # trailing run, the same rule
    assert m.repair_fffd_string(f"$x^{{2}}$ {R}", f"x2 {bold_a}{bold_b}") == (
        f"$x^{{2}}$ {R}",
        0,
        1,
    )


def test_box_refused_when_the_vlm_skips_a_line():
    text = BOX_HY[1]["text"].replace(
        "roots of the eigenvalues of $T^*T$, listed in decreasing order, each included ", ""
    )
    hy = [BOX_HY[0], dict(BOX_HY[1], text=text)]
    base = [blk("code", BOX, code_body=BOX_BODY)]
    out, _ = m.relabel_from_hybrid(base, hy, layer(BOX_ROWS))
    assert out == base


def test_box_refused_when_the_vlm_changes_a_number():
    hy = [dict(BOX_HY[0], text="7.66 definition: singular values"), BOX_HY[1]]
    base = [blk("code", BOX, code_body=BOX_BODY)]
    out, _ = m.relabel_from_hybrid(base, hy, layer(BOX_ROWS))
    assert out == base
    # a number inside a formula counts too
    body = "1.3 properties: for n > 2 we have $x ^ { 2 } \\geq n$ and more words to make it long"
    geq = chr(0x2265)
    rows = [
        (
            500,
            100,
            f"1.3 properties: for n > 2 we have x2 {geq} n and more words to make it long",
            0.0,
            0,
        )
    ]
    good = [
        blk(
            "text",
            BOX,
            text="1.3 properties: for n > 2 we have $x^{2} \\geq n$ and more words to make it long",
        )
    ]
    out, st = m.relabel_from_hybrid([blk("code", BOX, code_body=body)], good, layer(rows))
    assert st["box_to_text"] == 1, (st, out)
    bad = [dict(good[0], text=good[0]["text"].replace("n > 2", "n > 3"))]
    out, _ = m.relabel_from_hybrid([blk("code", BOX, code_body=body)], bad, layer(rows))
    assert [b["type"] for b in out] == ["code"]


def test_shell_transcript_box_stays_code():
    # shell variables are no math: '$HOME_DIR', '$1', '${PATH}'. One '$' per line, so only the
    # LaTeX-span rule can tell this box from math
    lines = [
        "$HOME_DIR/build holds the files that the build step writes there",
        "run the script with ./run.sh and the first argument becomes $1 there",
        "the search path for the commands of the shell is in ${PATH} always",
    ]
    body = "\n".join(lines)
    rows = [(500, 100 + 20 * i, ln, 0.0, i) for i, ln in enumerate(lines)]
    hy = [blk("text", (192, 90 + 20 * i, 858, 110 + 20 * i), text=ln) for i, ln in enumerate(lines)]
    out, _ = m.relabel_from_hybrid([blk("code", BOX, code_body=body)], hy, layer(rows))
    assert [b["type"] for b in out] == ["code"]


def test_box_refused_when_the_vlm_adds_words():
    # every PDF word is there, but the VLM wrote more: its prose never replaces the PDF's
    extra = " This holds because every operator has an adjoint and the adjoint is linear too."
    hy = [BOX_HY[0], dict(BOX_HY[1], text=BOX_HY[1]["text"] + extra)]
    base = [blk("code", BOX, code_body=BOX_BODY)]
    out, _ = m.relabel_from_hybrid(base, hy, layer(BOX_ROWS))
    assert out == base


def test_box_with_no_words_on_either_side_is_refused():
    # a box of formulas only: no word of 3+ letters in the hybrid parts or the text layer
    body = "$x ^ { 2 } + y ^ { 2 } = z ^ { 2 } , a + b = c , d + e = f , g + h = i$"
    rows = [(500, 100, "x2 + y2 = z2, a + b = c, d + e = f, g + h = i", 0.0, 0)]
    hy = [blk("equation", BOX, text="$$x^2 + y^2 = z^2, a + b = c, d + e = f, g + h = i$$")]
    out, _ = m.relabel_from_hybrid([blk("code", BOX, code_body=body)], hy, layer(rows))
    assert [b["type"] for b in out] == ["code"]


def test_fenced_one_line_prose_box_is_prose():
    # the ``` lines of a fenced body are no prose lines: they must not pull the median down
    line = "Suppose $T \\in L(V)$ is a linear map and every eigenvalue of the map is real."
    rows = [
        (
            500,
            150,
            f"Suppose {T} {ELEM} L(V) is a linear map and every eigenvalue of the map is real.",
            0.0,
            0,
        )
    ]
    hy = [
        blk(
            "text",
            BOX,
            text="Suppose $T \\in \\mathcal{L}(V)$ is a linear map and every eigenvalue of the map is real.",
        )
    ]
    out, st = m.relabel_from_hybrid(
        [blk("code", BOX, code_body=f"```\n{line}\n```")], hy, layer(rows)
    )
    assert st["box_to_text"] == 1, (st, out)


def test_running_header_in_the_box_is_ignored():
    # the pipeline box swallowed the running header 'Chapter 7 Operators 223'; hybrid typed it a
    # header. Its words and its page number must not count against the box
    rows = [(500, 82, "Chapter 7 Operators on Inner Product Spaces 223", 0.0, 9), *BOX_ROWS]
    hy = [
        blk("header", (190, 78, 860, 86), text="Chapter 7 Operators on Inner Product Spaces 223"),
        *BOX_HY,
    ]
    out, st = m.relabel_from_hybrid([blk("code", BOX, code_body=BOX_BODY)], hy, layer(rows))
    assert st["box_to_text"] == 1, (st, out)
    assert not any("223" in (b.get("text") or "") for b in out), out


def test_two_prices_are_no_formula():
    assert not m.LATEX_SPAN.search("costs $5 and x^2 for $10")
    assert not m.LATEX_SPAN.search("a $ x^2 $ b")  # a space after the opening '$'
    assert not m.LATEX_SPAN.search("a $ x^2$ b")  # only after the opening '$'
    assert m.LATEX_SPAN.search("$T \\in L(V, W)$") and m.LATEX_SPAN.search("$2^{n}$ steps")


def test_text_layer_log_names_no_step():
    # page_lines serves the relabel and the U+FFFD repair: its messages name neither
    class Page:
        rotation = 90

    class Doc:
        page_count = 2

        def __getitem__(self, i):
            if i == 1:
                raise RuntimeError("broken page")
            return Page()

    said = []
    assert m.page_lines(Doc(), 0, {}, said.append) == []
    assert m.page_lines(Doc(), 1, {}, said.append) == []
    assert said[0].startswith("text layer: page 0 is rotated 90"), said
    assert said[1].startswith("text layer: page 1 unreadable, skipped"), said


def test_indented_pseudocode_with_long_lines_stays_code():
    # MERGE-SORT: long lines and one formula, but indented: pseudocode, never one prose paragraph
    lines = [
        "MERGE-SORT(A, p, r) sorts the subarray A[p..r] of the input array in place",
        "    if p < r then the subarray has at least two elements and we split it",
        "        q = $\\lfloor (p + r) / 2 \\rfloor$ is the midpoint of the subarray A[p..r]",
        "        MERGE-SORT(A, p, q) and MERGE-SORT(A, q + 1, r) sort the two halves",
    ]
    floor_l, floor_r = chr(0x230A), chr(0x230B)
    rows = [
        (500, 100, lines[0], 0.0, 0),
        (520, 120, lines[1].strip(), 0.0, 0),
        (
            540,
            140,
            f"q = {floor_l}(p + r) / 2{floor_r} is the midpoint of the subarray A[p..r]",
            0.0,
            0,
        ),
        (540, 160, lines[3].strip(), 0.0, 0),
    ]
    hy = [blk("text", BOX, text=" ".join(x.strip() for x in lines))]
    body = "\n".join(lines)
    out, _ = m.relabel_from_hybrid([blk("code", BOX, code_body=body)], hy, layer(rows))
    assert [b["type"] for b in out] == ["code"]
    # the same lines flush-left are a prose box
    flush = "\n".join(x.strip() for x in lines)
    out, st = m.relabel_from_hybrid([blk("code", BOX, code_body=flush)], hy, layer(rows))
    assert st["box_to_text"] == 1, (st, out)


def test_prices_do_not_hide_a_lost_letter():
    # '$5 and x^2 for ... and $' is two prices, not a formula: the U+FFFD between is repaired
    new, n, left = fix(f"costs $5 and x^2 for {R} and $10", f"costs $5 and x2 for {T} and $10")
    assert (n, left) == (1, 0), new


def test_shell_line_is_no_formula():
    assert not m.LATEX_SPAN.search("grep '^foo' $FILE | sed 's/^/x/' $OUT")


def test_equal_length_stretch_needs_the_same_count():
    # two U+FFFD against one math letter and one ASCII letter: no one-to-one guess
    assert fix(f"a {R}{R} b", f"a {T}y b") == (f"a {R}{R} b", 0, 2)
    assert fix(f"a {R}{R} b", f"a {T}{W} b") == ("a TW b", 2, 0)


def test_closing_fence_line_does_not_count():
    # one short and one long prose line: the closing ``` line would pull the median down to 'Sketch.'
    line = "Suppose $T \\in L(V)$ is a linear map and every eigenvalue of the map is real."
    rows = [
        (500, 130, "Sketch.", 0.0, 0),
        (
            500,
            150,
            f"Suppose {T} {ELEM} L(V) is a linear map and every eigenvalue of the map is real.",
            0.0,
            0,
        ),
    ]
    hy = [
        blk(
            "text",
            BOX,
            text="Sketch. Suppose $T \\in \\mathcal{L}(V)$ is a linear map and every eigenvalue of the map is real.",
        )
    ]
    body = f"```\nSketch.\n{line}\n```"
    out, st = m.relabel_from_hybrid([blk("code", BOX, code_body=body)], hy, layer(rows))
    assert st["box_to_text"] == 1, (st, out)


# ---------- real-book regression: a whole-book re-merge of a linear algebra book ----------


def _one_row_box(layer_text, hy_text):
    rows = [(500, 100, layer_text, 0.0, 0)]
    hy = [blk("text", BOX, text=hy_text)]
    return m.relabel_from_hybrid([blk("code", BOX, code_body=hy_text)], hy, layer(rows))


def test_words_inside_hybrid_formulas_count():
    # the text layer reads 'dim null T', the hybrid writes '$\dim \operatorname{null} T$'
    out, st = _one_row_box(
        "Suppose T is an operator on V and dim null T = dim range T for this map",
        "Suppose $T$ is an operator on $V$ and $\\dim \\operatorname{null} T = \\dim "
        "\\operatorname{range} T$ for this map",
    )
    assert st["box_to_text"] == 1, (st, out)


def test_spaced_letters_in_braces_are_a_word():
    # MinerU writes '\mathrm { s y m }': the letters are one word, 'sym'
    out, st = _one_row_box(
        "Suppose V sym is the set of symmetric forms on the space V for this book",
        "Suppose $V_{\\mathrm { s y m }}$ is the set of symmetric forms on the space $V$ for this book",
    )
    assert st["box_to_text"] == 1, (st, out)


def test_line_end_hyphen_is_joined():
    rows = [
        (500, 100, f"Suppose {T} {ELEM} L(V) is a linear map and v is a vec-", 0.0, 0),
        (500, 120, "tor in the domain of the map T here", 0.0, 0),
    ]
    body = "Suppose $T \\in L(V)$ is a linear map and $v$ is a vec-\ntor in the domain of the map $T$ here"
    text = "Suppose $T \\in L(V)$ is a linear map and $v$ is a vector in the domain of the map $T$ here"
    out, st = m.relabel_from_hybrid(
        [blk("code", BOX, code_body=body)], [blk("text", BOX, text=text)], layer(rows)
    )
    assert st["box_to_text"] == 1, (st, out)


def test_a_number_on_one_side_only_is_no_change():
    # an equation tag '(7.28)' in the margin that the hybrid left out
    rows = [*BOX_ROWS, (850, 200, "(7.28)", 0.0, 3)]
    out, st = m.relabel_from_hybrid([blk("code", BOX, code_body=BOX_BODY)], BOX_HY, layer(rows))
    assert st["box_to_text"] == 1, (st, out)


def test_digits_are_compared_one_by_one():
    # the text layer runs a subscript into a superscript ('x12'); the hybrid writes x _ { 1 } ^ { 2 }
    out, st = _one_row_box(
        "Suppose x12 + y12 = 1 holds for the unit circle in this plane",
        "Suppose $x _ { 1 } ^ { 2 } + y _ { 1 } ^ { 2 } = 1$ holds for the unit circle in this plane",
    )
    assert st["box_to_text"] == 1, (st, out)


def test_braced_formula_opening_is_math_but_shell_is_not():
    assert m.LATEX_SPAN.search("If ${ \\textbf { F } } = { \\textbf { R } }$ then")
    assert not m.LATEX_SPAN.search("cp ${HOME}/x^2$")


# ---------- margin rows, plain-$ formulas, digit tokens, hyphens in one column ----------


def test_margin_note_rows_do_not_count_against_the_box():
    # the pipeline box swallowed a margin note that no hybrid part covers: its words and numbers are
    # not the hybrid's to match. The note is kept as 'Box text'
    note = "The result in 1.30 involves the additive identity of V and scalar multiplication"
    rows = [*BOX_ROWS, (150, 200, note, 0.0, 5)]
    base = [blk("code", (100, 80, 860, 300), code_body=BOX_BODY)]
    out, st = m.relabel_from_hybrid(base, BOX_HY, layer(rows))
    assert st["box_to_text"] == 1, (st, out)
    assert out[-1]["text"] == "Box text: " + note, out[-1]


def test_plain_dollar_formula_is_math():
    # MinerU often writes a formula with no command: '$a + b = b + a$', '$U$', '$x_1$'
    body = "1.3 properties of complex arithmetic\ncommutativity\n$a + b = b + a$ for all a, b\nassociativity"
    hy = [
        blk("text", (192, 85, 858, 100), text="1.3 properties of complex arithmetic", text_level=2),
        blk(
            "text",
            (192, 110, 858, 290),
            text="commutativity $a + b = b + a$ for all a, b associativity",
        ),
    ]
    rows = [
        (500, 92, "1.3 properties of complex arithmetic", 0.0, 0),
        (500, 150, "commutativity", 0.0, 1),
        (500, 170, "a + b = b + a for all a, b", 0.0, 1),
        (500, 190, "associativity", 0.0, 1),
    ]
    out, st = m.relabel_from_hybrid([blk("code", BOX, code_body=body)], hy, layer(rows))
    assert st["box_to_text"] == 1, (st, out)
    for t in ("the subspace $U$ of V", "the entry $x_1$ here", "if $a " + chr(0x2264) + " b$ then"):
        assert m.LATEX_SPAN.search(t), t
    for t in ("price $5 and $", "echo $HOME$PATH"):
        assert not m.LATEX_SPAN.search(t), t


def test_table_cell_digits_are_not_glued():
    body = "matrix entries 1 2 3 4 of the operator T in the standard basis of the space V"
    table = (
        "<table><tr><td>matrix entries</td><td>1</td><td>2</td></tr><tr><td>3</td><td>4</td>"
        "<td>of the operator T in the standard basis of the space V</td></tr></table>"
    )
    rows = [(500, 100, body, 0.0, 0)]
    hy = [blk("table", BOX, table_body=table)]
    out, st = m.relabel_from_hybrid([blk("code", BOX, code_body=body)], hy, layer(rows))
    assert st["box_to_text"] == 1, (st, out)


def test_superscript_and_math_bold_digits_match_latex():
    # the layer has '10' + superscript 2 (NFKC: '102') and math-bold digits; LaTeX has 10^{2}, \mathbf{10}
    out, st = _one_row_box(
        "Suppose the volume is 10" + chr(0xB2) + " cubic units for this solid here",
        "Suppose the volume is $10^{2}$ cubic units for this solid here",
    )
    assert st["box_to_text"] == 1, (st, out)
    bold_10 = chr(0x1D7CF) + chr(0x1D7CE)
    out, st = _one_row_box(
        f"the vector {bold_10} is the sum of the basis vectors in this space",
        "the vector $\\mathbf{10}$ is the sum of the basis vectors in this space",
    )
    assert st["box_to_text"] == 1, (st, out)


def test_hyphen_joined_within_one_column_only():
    # a margin column interleaves with the main column by height: 'dis-' must not take the main
    # column's next line ('space'), but its own ('tributive')
    rows = [
        (300, 100, f"Suppose {T} {ELEM} L(V) is a linear map on the", 0.0, 0),
        (800, 102, "The only part of the dis-", 0.0, 5),
        (300, 120, "space V and every vector v satisfies this rule", 0.0, 0),
        (800, 122, "tributive property matters", 0.0, 5),
    ]
    main = "Suppose $T \\in L(V)$ is a linear map on the space $V$ and every vector $v$ satisfies this rule"
    hy = [
        blk("text", (192, 90, 600, 130), text=main),
        blk("text", (700, 90, 858, 130), text="The only part of the distributive property matters"),
    ]
    body = main + "\nThe only part of the distributive property matters here"
    out, st = m.relabel_from_hybrid([blk("code", BOX, code_body=body)], hy, layer(rows))
    assert st["box_to_text"] == 1, (st, out)
