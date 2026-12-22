# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A glyph with no character: the page decides if the Markdown shows a mark.

The Python tutorial PDF draws three "missing glyph" boxes in a dictionary key, because its code font
has no such characters. The text layer gives U+0000 for each. Phase 5 drops a U+0000, so the key
became `''` with no sign. The characters are not in the PDF, so nothing can restore them: a visible
glyph becomes U+FFFD. *Modern C++ Tutorial* p55 has two that print as nothing. These stay U+0000 for
phase 5 to drop.
"""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pdf2wiki.convert.cloud as cloud
import pdf2wiki.convert.merge as cm
from pdf2wiki.config import Config
from pdf2wiki.phase5 import illegal_codepoints

NUL = "\x00"
LOST = "\ufffd"
CODE = f"users = {{'Hans': 'active', '{NUL * 3}': 'active'}}"
MARKED = CODE.replace(NUL, LOST)
SHOWN, BLANK, MIXED, NONE = "shown", "blank", "mixed", "none"  # what a page of the test PDF draws


def _pdf(tmp_path, *kinds, rotate=0):
    """A real PDF with one page for each item. The code font does not have three characters, as in
    the tutorial: its text layer gives U+0000 for each. The built-in font prints nothing for them, so
    a visible one gets a box drawn at its place. The lines above and below are 10 pt away, so their
    letters reach into the box of each glyph."""
    import pymupdf

    doc = pymupdf.open()
    for kind in kinds:
        page = doc.new_page()
        page.insert_text((72, 60), "Body text with enough characters to count. " * 2, fontsize=9)
        for y in (90, 110):
            page.insert_text((72, y), "gjpqy|" * 4, fontname="cour", fontsize=10)
        page.insert_font(fontname="F0", fontbuffer=pymupdf.Font("cour").buffer)
        glyphs = "" if kind == NONE else chr(0x1F9FF) * 3
        page.insert_text((72, 100), f"'Hans', '{glyphs}'", fontname="F0", fontsize=10)
        if kind in (SHOWN, MIXED):
            for i in range(9, 12 if kind == SHOWN else 11):  # 6 pt for each character
                page.draw_rect((72 + 6 * i + 1, 93, 72 + 6 * i + 5, 100), width=0.6)
        page.set_rotation(rotate)
    doc.save(str(tmp_path / "book.pdf"))
    return str(tmp_path / "book.pdf")


def _block(page=0, **kw):
    return {"page_idx": page, "abs_page": page, "bbox": [0, 0, 900, 900], **kw}


def _mark(path, blocks):
    import pymupdf

    said: list[str] = []
    with pymupdf.open(path) as doc:
        return cm.mark_unreadable(blocks, doc, said.append), said


def test_the_test_pdf_gives_nul(tmp_path):
    import pymupdf

    with pymupdf.open(_pdf(tmp_path, SHOWN, BLANK)) as doc:
        assert [p.get_text().count(NUL) for p in doc] == [3, 3]


def test_each_written_field_is_marked_on_a_page_that_shows_the_glyph(tmp_path):
    blocks = [
        _block(type="text", text=f"a{NUL}b"),
        _block(type="list", list_items=[f"{NUL}x", "y"]),
        _block(type="table", table_body=f"<td>{NUL}</td>", table_caption=[f"T{NUL}"]),
        _block(type="image", img_path=f"i{NUL}.png"),
        _block(type="chart", content=f"| {NUL} |"),
    ]
    count, said = _mark(_pdf(tmp_path, SHOWN), blocks)
    assert count == 5
    assert blocks[4]["content"] == f"| {LOST} |"
    assert blocks[0]["text"] == f"a{LOST}b"
    assert blocks[1]["list_items"] == [f"{LOST}x", "y"]
    assert blocks[2]["table_body"] == f"<td>{LOST}</td>"
    assert blocks[2]["table_caption"] == [f"T{LOST}"]
    # a path is not text: collect_images refuses a NUL there, and must still see it
    assert blocks[3]["img_path"] == f"i{NUL}.png"
    assert len(said) == 1 and "5 unreadable character(s) on page(s) 1:" in said[0]


def test_a_blank_glyph_stays_for_phase5_to_drop(tmp_path):
    blocks = [_block(type="code", code_body=CODE)]
    assert _mark(_pdf(tmp_path, BLANK), blocks) == (0, [])
    assert blocks[0]["code_body"] == CODE
    assert illegal_codepoints.strip(CODE)[0] == CODE.replace(NUL, "")


def test_each_page_decides_alone(tmp_path):
    blocks = [_block(p, type="code", code_body=CODE) for p in (0, 1)]
    count, said = _mark(_pdf(tmp_path, BLANK, SHOWN), blocks)
    assert count == 3 and "page(s) 2:" in said[0]
    assert [b["code_body"] for b in blocks] == [CODE, MARKED]


def test_a_nul_that_the_pdf_does_not_have_stays_and_is_said(tmp_path):
    blocks = [_block(type="text", text=NUL), _block(9, type="text", text=NUL)]
    count, said = _mark(_pdf(tmp_path, NONE), blocks)
    assert count == 0 and [b["text"] for b in blocks] == [NUL, NUL]
    assert len(said) == 1 and "2 unreadable character(s) on page(s) 1, 10 stay" in said[0]


@pytest.mark.parametrize("rotate", [90, 180, 270])
@pytest.mark.parametrize(("kind", "count"), [(SHOWN, 3), (BLANK, 0)])
def test_a_rotated_page(tmp_path, rotate, kind, count):
    blocks = [_block(type="code", code_body=CODE)]
    assert _mark(_pdf(tmp_path, kind, rotate=rotate), blocks)[0] == count


def test_a_page_with_both_kinds_changes_nothing_and_is_said(tmp_path):
    blocks = [_block(type="code", code_body=CODE)]
    count, said = _mark(_pdf(tmp_path, MIXED), blocks)
    assert count == 0 and blocks[0]["code_body"] == CODE
    assert len(said) == 1 and "3 unreadable character(s) on page(s) 1 stay" in said[0]


def test_a_block_that_runs_over_a_page_break(tmp_path):
    blocks = [_block(0, type="text", text=f"a{NUL}")]
    count, said = _mark(_pdf(tmp_path, NONE, SHOWN), blocks)
    assert count == 1 and "page(s) 2:" in said[0]


def test_a_block_with_no_page_does_not_take_the_first_page(tmp_path):
    blocks = [_block(None, type="text", text=NUL)]
    count, said = _mark(_pdf(tmp_path, SHOWN), blocks)
    assert count == 0 and blocks[0]["text"] == NUL
    assert len(said) == 1 and "1 unreadable character(s) stay" in said[0]


def test_a_page_that_cannot_be_read_is_said(tmp_path, monkeypatch):
    def broken(page):
        raise RuntimeError("damaged")

    monkeypatch.setattr(cm, "unreadable_glyphs", broken)
    blocks = [_block(type="text", text=NUL)]
    count, said = _mark(_pdf(tmp_path, SHOWN), blocks)
    assert count == 0 and blocks[0]["text"] == NUL
    assert "page 1 not checked" in said[0] and "stay" in said[-1]


def test_a_clean_book_does_not_open_a_page():
    class NoPages:
        page_count = 1

        def __getitem__(self, i):
            raise AssertionError("a page was read")

    blocks = [_block(type="code", code_body="a\n\tb"), _block(type="text", text=None)]
    assert cm.mark_unreadable(blocks, NoPages(), print) == 0


def test_a_watermark_with_a_nul_is_still_removed():
    wm = {f"Licensed to Jos{NUL} P"}
    md = f"A caption Licensed to Jos{LOST} P\n\nLicensed to Jos{NUL} P\n"
    assert "Licensed" not in cm.scrub_watermarks(md, cm.watermark_forms(wm))


def _cloud_cfg():
    cfg = Config()
    cfg.mineru_cloud.token = "t"
    return cfg


def _local(tmp_path, monkeypatch, pdf):
    base = [_block(type="code", sub_type="python", code_body=CODE, _imgdir=str(tmp_path))]
    monkeypatch.setattr(cm, "run_pipeline_chunks", lambda *a, **k: (base, ""))
    monkeypatch.setattr(cm, "run_mineru", lambda *a, **k: ([], ""))
    cfg = Config()
    cfg.mineru.binary = "/bin/true"
    cfg.convert.workdir = str(tmp_path / "run")
    return cm.convert_book(pdf, "book", str(tmp_path / "out"), cfg=cfg)


def _cloud_merge(tmp_path, monkeypatch, pdf):
    def fake_pass(pdf_path, model_version, token, cfg, dest_dir, say, timeout=None):
        os.makedirs(dest_dir, exist_ok=True)
        blocks = [_block(type="code", sub_type="python", code_body=CODE)]
        with open(os.path.join(dest_dir, "u_content_list.json"), "w", encoding="utf-8") as f:
            json.dump(blocks if model_version == "pipeline" else [], f)
        return dest_dir

    monkeypatch.setattr(cloud, "_run_cloud_pass", fake_pass)
    return cloud.convert_book_cloud_merge(pdf, "book", str(tmp_path / "out"), cfg=_cloud_cfg())


def _single_cloud(tmp_path, monkeypatch, pdf):
    def fake_pass(pdf_path, model_version, token, cfg, dest_dir, say, timeout=None):
        os.makedirs(dest_dir, exist_ok=True)
        with open(os.path.join(dest_dir, "full.md"), "w", encoding="utf-8") as f:
            f.write(f"```python\n{CODE}\n```\n")
        return dest_dir

    monkeypatch.setattr(cloud, "_run_cloud_pass", fake_pass)
    return cloud.convert_book_cloud(pdf, "book", str(tmp_path / "out"), cfg=_cloud_cfg())


@pytest.mark.parametrize("convert", [_local, _cloud_merge, _single_cloud])
@pytest.mark.parametrize(("kind", "body"), [(SHOWN, MARKED), (BLANK, CODE)])
def test_every_mode_writes_the_mark_only_for_a_visible_glyph(
    tmp_path, monkeypatch, convert, kind, body
):
    ok, log = convert(tmp_path, monkeypatch, _pdf(tmp_path, kind))
    assert ok, log
    md = (tmp_path / "out" / "book" / "book.md").read_text(encoding="utf-8")
    assert body in md
    assert ("3 unreadable character(s) on page(s) 1:" in log) == (kind == SHOWN)


def test_single_cloud_pass_with_both_kinds_changes_nothing(tmp_path, monkeypatch):
    # full.md has no pages, so the converter cannot tell which U+0000 is which
    ok, log = _single_cloud(tmp_path, monkeypatch, _pdf(tmp_path, SHOWN, BLANK))
    assert ok, log
    assert CODE in (tmp_path / "out" / "book" / "book.md").read_text(encoding="utf-8")
    assert "3 unreadable character(s) on page(s) 1 stay U+0000" in log


def test_single_cloud_pass_with_a_page_that_cannot_be_read(tmp_path, monkeypatch):
    real = cm.unreadable_glyphs

    def second_fails(page):
        if page.number == 1:
            raise RuntimeError("damaged")
        return real(page)

    monkeypatch.setattr(cm, "unreadable_glyphs", second_fails)
    ok, log = _single_cloud(tmp_path, monkeypatch, _pdf(tmp_path, SHOWN, BLANK))
    assert ok, log
    assert CODE in (tmp_path / "out" / "book" / "book.md").read_text(encoding="utf-8")
    assert "not checked" in log and "stay U+0000" in log
