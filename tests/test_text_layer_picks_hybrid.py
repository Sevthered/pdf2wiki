# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""When the two passes disagree on a code block, the PDF text layer decides (#192). The pipeline
pass can lose characters that the PDF has, and the VLM can invent some. The code comes from the
Python tutorial (code examples: 0BSD), with the errors that MinerU 3.4.2 made on it."""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from pdf2wiki.config import load_config
from pdf2wiki.convert import cloud
from pdf2wiki.convert import merge as m
from pdf2wiki.convert.block import Block

BOX = [100, 100, 900, 200]

PDF = [
    ">>> the_world_is_flat = True",
    ">>> if the_world_is_flat:",
    '...     print("Be careful not to fall off!")',
    "...",
    "Be careful not to fall off!",
]
PIPELINE = (  # as MinerU gives it: prompts lost, markdown escapes, trailing spaces
    ">>> the\\_world\\_is\\_flat = True   \n>>> if the\\_world\\_is\\_flat:   \n"
    'print("Be careful not to fall off!")   \nBe careful not to fall off!'
)
HYBRID = "```txt\n" + "\n".join(PDF) + "\n```"


def code(body, box=BOX):
    return {"type": "code", "code_body": body, "bbox": list(box), "abs_page": 7, "_imgdir": "/x"}


def layer(lines, top=110, step=15):
    """A fake text layer on page 7: one monospace row for each line, from `top` down."""
    rows = [(300, top + i * step, t, 1.0, 0) for i, t in enumerate(lines)]
    return lambda page, bb: [r for r in rows if page == 7 and m._in_box(r, bb)]


def run(pipe, hybrid, lines, **kw):
    lines_at = layer(lines) if lines is not None else None
    final, st = m.merge([code(pipe)], [code(hybrid, **kw)], set(), lines_at=lines_at)
    return Block.from_dict(final[0]), st


def test_the_hybrid_wins_when_only_it_is_the_text_of_the_pdf():
    b, st = run(PIPELINE, HYBRID, PDF)
    assert b.code_body == HYBRID and b.code_path == "hybrid_vouched"
    assert (st["code_hybrid_vouched"], st["code_flagged"]) == (1, 0)
    assert "code-verify" not in m.render(b)  # the PDF confirms the code: nothing to warn about


def test_a_token_that_the_vlm_invented_still_loses():
    pdf = ["fields = struct.unpack('<IIIHH', data[start:start+16])", "start += 16"]
    b, st = run("\n".join(pdf), "\n".join(pdf).replace("<IIIHH", "<IIIIHH"), pdf)
    assert "'<IIIHH'" in b.code_body and b.code_path == "flagged"
    assert (st["code_hybrid_vouched"], st["code_flagged"]) == (0, 1)
    assert "code-verify" in m.render(b)


def test_both_wrong_keeps_the_pipeline_and_the_warning():
    pdf = [">>> 17 / 3  # classic division returns a float", "5.666666666666667"]
    pipe = ">>> 17 3 # classic division returns a float\n5.666666666666667"
    hybrid = ">>> 17 / 3  # classic division returns a float\n5.6666666666666667"
    b, st = run(pipe, hybrid, pdf)
    assert ">>> 17 3 #" in b.code_body and st["code_flagged"] == 1


@pytest.mark.parametrize(
    "hybrid",
    [
        "\n".join(PDF[:3]),  # the hybrid block holds only a part of the listing
        "\n".join([*PDF, ">>> x = 1"]),  # it holds a line of the next listing too
        "\n".join([PDF[0] + PDF[1], *PDF[2:]]),  # it joined two lines
        "\n".join([PDF[1], PDF[0], *PDF[2:]]),  # it has them in another order
    ],
)
def test_the_swap_cannot_lose_repeat_join_or_move_a_line(hybrid):
    b, st = run(PIPELINE, hybrid, PDF)
    assert b.code_path == "flagged" and st["code_hybrid_vouched"] == 0


def test_a_hybrid_block_over_two_listings_replaces_neither():
    """One hybrid block for two pipeline blocks: with a swap, both would become the whole code."""
    pdf = [">>> word[:2] + 'py'", "'Pypy'"]
    a, b = code(">>> word[:2] + 'py", [100, 100, 900, 117]), code("'Pypy", [100, 118, 900, 135])
    final, st = m.merge(
        [a, b],
        [code("\n".join(pdf), [100, 100, 900, 135])],
        set(),
        lines_at=layer(pdf, top=108, step=18),
    )
    assert st["code_hybrid_vouched"] == 0
    assert [x["code_body"].count("Pypy") for x in final] == [0, 1]


@pytest.mark.parametrize("lines", [None, []])  # no text layer given, or none in the box
def test_with_no_text_layer_nothing_changes(lines):
    b, st = run(PIPELINE, HYBRID, lines)
    assert b.code_path == "flagged" and st["code_hybrid_vouched"] == 0


LOST = ("x = 1 / 2", "x = 1 2")  # a line of the PDF, and the same line from the pipeline pass


def test_a_pipeline_line_outside_its_box_is_not_deleted():
    """A listing that runs over a page break: the box holds only the part on the first page."""
    b, st = run(LOST[1] + "\nb = 2\nc = 3", LOST[0] + "\nb = 2", [LOST[0], "b = 2"])
    assert "c = 3" in b.code_body and b.code_path == "flagged"
    assert st["code_hybrid_vouched"] == 0


@pytest.mark.parametrize(
    ("pdf", "vlm"),
    [
        (r"re.compile(r'\[a\]\|\-')", "re.compile(r'[a]|-')"),  # real backslashes are code
        (r"echo \$HOME", "echo $HOME"),
        ("return x", "returnx"),
        ("s = 'a b  c'", "s = 'ab c'"),
    ],
)
def test_a_lost_backslash_or_word_space_is_an_error_of_the_vlm(pdf, vlm):
    b, st = run(f"{pdf}\n{LOST[1]}", f"{vlm}\n{LOST[0]}", [pdf, LOST[0]])
    assert st["code_hybrid_vouched"] == 0 and "code-verify" in m.render(b)


@pytest.mark.parametrize(
    ("pdf", "vlm"),
    [
        ("rm -rf /tmp/x", "rm -rf / tmp/x"),
        ("key: value", "key:value"),
        ("s = 'a b  c'", "s = 'a b c'"),
        (r's = "a\"b,c"', r's = "a\"b, c"'),
        ("a_b = 1", r"a\_b = 1"),  # a markdown escape
        ("a = 1", "a\u00a0=\u200b 1"),
        (r"re.compile(r'\[a\]')", r"re.compile(r'\[a\]')"),
    ],
)
def test_the_code_has_the_characters_of_the_pdf_not_of_the_vlm(pdf, vlm):
    b, st = run(f"{pdf}\n{LOST[1]}", f"```sh\n{vlm}\n\n  {LOST[0]}\n```", [pdf, LOST[0]])
    assert st["code_hybrid_vouched"] == 1
    assert b.code_body == f"```sh\n{pdf}\n\n  {LOST[0]}\n```"  # fence, blank line, indentation


def at(col, y, text, mono=1.0):
    """A fragment that the PDF places at character column `col`: 6 pt for each character."""
    return m.Row(100 + col, y, text, mono, 0, 72 + 6 * col, 6)


@pytest.mark.parametrize("gap", [5, 1])  # the VLM can have the nesting right or wrong
def test_the_nesting_after_a_prompt_is_the_one_on_the_page(gap):
    rows = [at(0, 110, ">>> for x in a:"), at(0, 125, "..."), at(8, 125, "if x:")]
    rows += [at(0, 140, "..."), at(12, 140, "print(x, 'a b')")]
    hybrid = f">>> for x in a:\n...{' ' * gap}if x:\n...{' ' * gap}print(x,'a b')"
    out = m.settle_by_text_layer(">>> for x in a:\nif x:\nprint(x, 'a b')", hybrid, rows)
    assert out == ">>> for x in a:\n...     if x:\n...         print(x, 'a b')"


@pytest.mark.parametrize(
    ("frags", "line"),
    [
        ([at(0, 110, "..."), at(3, 110, "     x = 1")], "...     x = 1"),  # drawn spaces
        ([at(0, 110, "print('a"), at(14, 110, "b')")], "print('a      b')"),  # a gap in a string
        ([at(0, 110, "x   =   1"), at(12, 110, "# c")], "x   =   1   # c"),
        ([at(0, 110, "@", 0.0), at(1, 110, "dataclass")], "@dataclass"),  # a symbol of another font
        ([at(0, 110, "a", 0.0), at(5, 110, "b", 0.0)], "a\x1fb"),  # no character width
    ],
)
def test_a_gap_has_the_length_that_the_page_shows(frags, line):
    assert m.join_fragments(frags) == line


def test_a_gap_of_unknown_length_keeps_the_pipeline_and_the_warning():
    rows = [at(0, 110, "...", 0.0), at(8, 110, "x = 1 / 2", 0.0)]
    assert m.settle_by_text_layer("x = 1 2", "...     x = 1 / 2", rows) is None


@pytest.mark.parametrize("pdf", ["s = 'a  b'", "x = 1  # don't  stop", "...     return x"])
def test_the_length_of_spaces_that_the_pdf_draws_comes_from_the_pdf(pdf):
    vlm = " ".join(pdf.split())
    b, st = run(f"{pdf}\n{LOST[1]}", f"{vlm}\n{LOST[0]}", [pdf, LOST[0]])
    assert st["code_hybrid_vouched"] == 1 and b.code_body.split("\n")[0] == pdf


def test_a_width_that_is_only_an_average_is_not_used():
    code_row = m.Row(100, 95, "y = 2", 1.0, 0, 72, 6)
    mixed = m.Row(100, 110, "x = f(a) (illi)", 0.7, 0, 72, 4.8)  # 72 pt wide, a Times tail
    cjk = m.Row(100, 110, "s = '\u65e5\u672c'", 1.0, 0, 72, 60 / 8)  # 60 pt wide
    for a, end in ((mixed, 144), (cjk, 132)):
        b = m.Row(200, 110, "# c", 0.0, 0, end + 48, 5)  # 48 pt: 8 columns
        assert m.join_fragments([a, b]) == a.text + "\x1f# c"
        assert m.join_fragments([a, b], m._char_width(code_row)) == a.text + " " * 8 + "# c"


def test_a_gap_before_a_callout_marker_does_not_matter():
    rows = [at(0, 110, "x = 1 / 2", 0.0), at(20, 110, "①", 0.0)]
    assert m.settle_by_text_layer("x = 1 2", "x = 1 / 2", rows) == "x = 1 / 2"


def test_a_line_of_zero_width_characters_does_not_cost_the_page():
    def line(text):
        span = {"text": text, "font": "Courier", "flags": 8}
        return {"spans": [span], "bbox": (72, 90, 72 + 6 * len(text), 100)}

    class Page:
        rotation = 0
        rect = type("R", (), {"width": 600, "height": 800})

        def get_text(self, _):
            return {"blocks": [{"lines": [line("x = 1"), line("\u200b")]}]}

    class Doc(list):
        page_count = 1

    said = []
    assert [r.text for r in m.page_lines(Doc([Page()]), 0, {}, said.append)] == ["x = 1"]
    assert not said


def test_the_gap_after_a_printed_line_number_does_not_matter():
    code_lines = ["a = 1 / 2", "b = 2", "c = 3"]
    rows = []
    for i, t in enumerate(code_lines):
        rows += [at(0, 110 + 15 * i, str(i + 1), 0.0), at(4, 110 + 15 * i, t, 0.0)]
    out = m.settle_by_text_layer("a = 1 2\nb = 2\nc = 3", "\n".join(code_lines), rows)
    assert out == "\n".join(code_lines)


def test_an_indentation_that_only_the_vlm_gives_has_a_comment():
    pdf = ["a:", "b: 1 / 2"]
    b, _ = run("a:\nb: 1 2", "a:\n  b: 1 / 2", pdf)
    assert "indentation from the hybrid VLM only" in m.render(b)
    b.text_layer_indent = True  # textlayer_indent confirmed it
    assert "code-verify" not in m.render(b)


def test_a_fence_that_the_book_prints_is_a_code_line():
    pdf = ["Text", "```python", LOST[0], "```"]
    pipe = "\n".join(pdf).replace(*LOST)
    _, st = run(pipe, f"```md\nText\n{LOST[0]}\n```", pdf)
    assert st["code_hybrid_vouched"] == 0
    _, st = run(pipe, "````md\n" + "\n".join(pdf) + "\n````", pdf)
    assert st["code_hybrid_vouched"] == 1


def test_callout_markers_go_and_a_real_last_letter_stays():
    pdf = [LOST[0] + " ①", "return b"]
    b, st = run(f"{LOST[1]} ①\nreturn b", "\n".join(pdf), pdf)
    assert st["code_hybrid_vouched"] == 1 and b.code_body == f"{LOST[0]}\nreturn b"


def test_sup_tags_of_the_pipeline_are_not_text():
    b, st = run("case BNODE<sup>_</sup>NODE:", "case BNODE_NODE:", ["case BNODE_NODE:"])
    assert st["code_hybrid_vouched"] == 1 and b.code_body == "case BNODE_NODE:"


def test_a_block_with_no_box_does_not_stop_the_merge():
    pipe, hybrid = code(PIPELINE), code(HYBRID)
    del pipe["bbox"]
    final, _ = m.merge([pipe], [hybrid], set(), lines_at=layer(PDF))
    assert len(final) == 1


def test_cloud_mode_asks_the_text_layer_too(tmp_path, monkeypatch):
    import pymupdf

    pdf = tmp_path / "book.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page(width=600, height=800)
        for i, line in enumerate(PDF):
            page.insert_text((72, 100 + 14 * i), line, fontname="cour", fontsize=10)
        doc.save(pdf)
    box = [100, 105, 900, 205]  # 0-1000 frame: the five lines are at y 88 to 156 of 800 pt

    def fake_pass(pdf_path, model, token, cfg, dest, say, timeout=None):
        body = PIPELINE if model == "pipeline" else HYBRID
        os.makedirs(os.path.join(dest, "x"), exist_ok=True)
        block = {"type": "code", "sub_type": "code", "bbox": box, "page_idx": 0, "code_body": body}
        with open(os.path.join(dest, "x_content_list.json"), "w") as f:
            json.dump([block], f)
        return dest

    monkeypatch.setattr(cloud, "_run_cloud_pass", fake_pass)
    cfg = load_config()
    cfg.mineru_cloud.token = "t"
    ok, log = cloud.convert_book_cloud_merge(str(pdf), "book", str(tmp_path / "out"), cfg=cfg)
    assert ok, log
    assert "'code_hybrid_vouched': 1" in log
    assert '...     print("Be careful' in (tmp_path / "out" / "book" / "book.md").read_text()
