# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The single cloud pass, the default of `--mineru-cloud`, must not lose a page with no message."""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from pdf2wiki.config import Config
from pdf2wiki.convert import cloud

TEXT = "Real text of a page, long enough to count as text of the book. "


@pytest.fixture
def convert(tmp_path, monkeypatch):
    """Convert a PDF of three pages of text and one blank page. `pages` are the pages with a block
    in the answer, and `blocks` replaces the whole block list (None: the result has none)."""
    import pymupdf

    pdf = tmp_path / "book.pdf"
    with pymupdf.open() as d:
        for i in range(4):
            page = d.new_page()
            if i != 3:
                page.insert_text((72, 100), TEXT)
        d.save(pdf)

    def run(pages=(0, 1, 2), blocks="", model=None, before_check=lambda: None):
        def cloud_pass(pdf_path, model_version, token, cfg, dest_dir, say, timeout=None):
            os.makedirs(dest_dir, exist_ok=True)
            with open(os.path.join(dest_dir, "full.md"), "w", encoding="utf-8") as f:
                f.write("# Book\n")
            data = blocks
            if data == "":
                data = json.dumps([{"type": "text", "text": "x", "page_idx": p} for p in pages])
            if data is not None:
                with open(os.path.join(dest_dir, "u_content_list.json"), "w") as f:
                    f.write(data)
            before_check()
            return dest_dir

        monkeypatch.setattr(cloud, "_run_cloud_pass", cloud_pass)
        cfg = Config()
        cfg.mineru_cloud.token = "t"
        ok, log = cloud.convert_book_cloud(
            str(pdf), "book", str(tmp_path / "out"), cfg=cfg, model_version=model
        )
        return ok, log, tmp_path / "out" / "book"

    run.pdf = pdf
    return run


@pytest.mark.parametrize("model", ["pipeline", "vlm"])
def test_a_lost_page_stops_the_conversion(convert, model):
    ok, log, work = convert(pages=(0, 2), model=model)
    assert ok is False
    last = log.splitlines()[-1]
    assert "FAILED coverage" in last and "[1]" in last and "the first page is 0" in last
    assert not (work / "book.md").exists()  # a short book looks complete to every later step
    assert (work / f"_cloud_{model}" / "full.md").exists() and f"_cloud_{model}" in last


def test_a_complete_result_is_written(convert):
    ok, log, work = convert()
    assert ok is True and (work / "book.md").exists()
    assert "coverage: 3/4 pages produced blocks; text-bearing gaps=0" in log  # page 4 is blank


def test_a_result_without_a_block_list_says_that_it_is_not_checked(convert):
    ok, log, work = convert(blocks=None)
    assert ok is True and (work / "book.md").exists()
    assert "WARNING" in log and "lost page" in log


def test_a_damaged_block_list_stops_the_conversion(convert):
    ok, log, work = convert(blocks="{")
    assert ok is False and not (work / "book.md").exists()
    assert "Delete the folder" in log


def test_a_pdf_that_is_gone_is_a_message(convert):
    ok, log, _ = convert(before_check=lambda: os.remove(convert.pdf))
    assert ok is False and "cannot open PDF" in log


def test_the_merge_mode_names_the_pages_in_the_same_way(convert, tmp_path):
    convert()  # sets the fake pass
    convert_pages = (0, 2)

    def run():
        cfg = Config()
        cfg.mineru_cloud.token = "t"
        return cloud.convert_book_cloud_merge(
            str(convert.pdf), "book", str(tmp_path / "out"), cfg=cfg
        )

    real = cloud._load_cloud_content_list
    cloud._load_cloud_content_list = lambda d: [
        b for b in real(d) if b["page_idx"] in convert_pages
    ]
    try:
        ok, log = run()
    finally:
        cloud._load_cloud_content_list = real
    assert ok is False and "[1]" in log.splitlines()[-1]
