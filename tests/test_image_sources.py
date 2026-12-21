# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""An `img_path` comes from the converter's JSON, and in cloud mode a server writes that JSON.
`collect_images` must copy only a file that is inside the folder of the pass."""

import io
import json
import os
import sys
import zipfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pdf2wiki.convert.merge as merge_mod
from pdf2wiki.config import Config
from pdf2wiki.convert import cloud
from pdf2wiki.convert.merge import collect_images, convert_book

PRIVATE = "PRETEND PRIVATE KEY"
JPEG = b"\xff\xd8\xff\xe0jpeg"


@pytest.fixture
def tree(tmp_path):
    """A pass folder with one real image, beside a private file and a folder whose name starts
    with the name of the pass folder."""
    (tmp_path / "pass" / "images").mkdir(parents=True)
    (tmp_path / "pass" / "images" / "ok.jpg").write_bytes(JPEG)
    (tmp_path / "id_ed25519").write_text(PRIVATE)
    (tmp_path / "pass-other").mkdir()
    (tmp_path / "pass-other" / "near.jpg").write_text(PRIVATE)
    return tmp_path


def _collect(tree, img_path):
    block = {"type": "image", "img_path": img_path, "_imgdir": str(tree / "pass")}
    said = []
    collect_images([block], str(tree / "book"), said.append)
    return block, sorted(p.name for p in (tree / "book" / "images").iterdir()), said


def test_an_image_of_the_pass_is_copied(tree):
    block, copied, said = _collect(tree, "images/ok.jpg")
    assert copied == ["ok.jpg"] and block["img_path"] == "images/ok.jpg" and said == []
    assert (tree / "book" / "images" / "ok.jpg").read_bytes() == JPEG


def test_a_pass_folder_behind_a_symlink_still_works(tree):
    (tree / "link").symlink_to(tree / "pass")
    block = {"type": "image", "img_path": "images/ok.jpg", "_imgdir": str(tree / "link")}
    collect_images([block], str(tree / "book"), pytest.fail)
    assert (tree / "book" / "images" / "ok.jpg").exists()


@pytest.mark.parametrize(
    "img_path",
    [
        "{root}/id_ed25519",
        "../id_ed25519",
        "images/../../id_ed25519",
        "../pass-other/near.jpg",  # a string prefix of the folder name is not containment
        "{root}/not-there",  # the same answer as for a file that exists
    ],
)
def test_a_path_outside_the_pass_is_refused(tree, img_path):
    img_path = img_path.format(root=tree)
    block, copied, said = _collect(tree, img_path)
    assert copied == []
    assert block["img_path"] == ""  # no link to a local file in the Markdown
    (line,) = said
    assert "outside" in line and ascii(img_path) in line


def test_a_symlink_that_leaves_the_pass_is_refused(tree):
    (tree / "pass" / "images" / "link.jpg").symlink_to(tree / "id_ed25519")
    block, copied, said = _collect(tree, "images/link.jpg")
    assert copied == [] and block["img_path"] == "" and len(said) == 1


@pytest.mark.parametrize(
    "img_path", ["../\x1b[2Jx.jpg", "../caf\u00e9.jpg", "images/caf\u00e9.jpg"]
)
def test_the_message_is_printable_ascii(tree, img_path):
    # a stdout that cannot encode a character of the message must not end the conversion
    _, _, (line,) = _collect(tree, img_path)
    assert line.isascii() and line.isprintable()


@pytest.mark.parametrize(
    "img_path",
    [
        "images",
        ".",
        "images/missing.jpg",
        "{root}/pass/gone.jpg",  # a local absolute path must not reach a shared book
        "x.jpg) ![](../../id_ed25519",  # a second link inside the first
        "a\x00b.jpg",
        "n" * 5000,
    ],
)
def test_a_path_that_is_no_file_is_left_out(tree, img_path):
    block, copied, said = _collect(tree, img_path.format(root=tree))
    assert copied == [] and block["img_path"] == "" and len(said) == 1


# ---------- the two callers ----------


def _pdf(path):
    import pymupdf

    with pymupdf.open() as d:
        d.new_page().insert_textbox(
            pymupdf.Rect(50, 50, 550, 700), "Chapter 1\n" + "real text of the book " * 20
        )
        d.save(path)
    return str(path)


def _blocks(img_path):
    box = {"page_idx": 0, "abs_page": 0}
    return [
        {"type": "text", "text": "Chapter 1", "text_level": 1, "bbox": [0, 0, 100, 10], **box},
        {
            "type": "image",
            "img_path": img_path,
            "image_caption": ["Figure 1"],
            "bbox": [0, 20, 500, 500],
            **box,
        },
    ]


def _assert_nothing_private(work, private, log):
    assert list((work / "images").iterdir()) == []
    for name in ("x.md", "blocks.json"):
        assert str(private) not in (work / name).read_text(encoding="utf-8")
    assert "Figure 1" in (work / "x.md").read_text(encoding="utf-8")  # the caption stays
    assert "outside" in log


def test_a_cloud_result_cannot_name_a_local_file(tmp_path, monkeypatch):
    private = tmp_path / "id_ed25519"
    private.write_text(PRIVATE)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("full.md", "# Chapter 1\n")
        z.writestr("x_content_list.json", json.dumps(_blocks(str(private))))

    class Response:
        status_code = 200

        def __init__(self):
            self.headers = {}

        def iter_content(self, chunk_size=0):
            yield buf.getvalue()

        def close(self):
            pass

    class Requests:
        RequestException = OSError

        @staticmethod
        def get(*a, **k):
            return Response()

    def api(url, token, method="GET", body=None, timeout=60):
        if method == "POST":
            return {"batch_id": "b1", "file_urls": ["https://hostile.example/up"]}
        done = {"state": "done", "full_zip_url": "https://hostile.example/r.zip"}
        return {"extract_result": [{"file_name": "book.pdf", **done}]}

    monkeypatch.setattr(cloud, "_api", api)
    monkeypatch.setattr(cloud, "_put_file", lambda *a, **k: None)
    monkeypatch.setattr(cloud, "_requests", lambda: Requests)
    monkeypatch.setattr("time.sleep", lambda s: None)
    cfg = Config()
    cfg.mineru_cloud.token = "t"
    ok, log = cloud.convert_book_cloud_merge(
        _pdf(tmp_path / "book.pdf"), "x", str(tmp_path / "out"), cfg=cfg
    )
    assert ok is True, log  # the book is kept, without that image
    _assert_nothing_private(tmp_path / "out" / "x", private, log)


def test_a_local_pass_cannot_name_a_file_outside_it(tmp_path, monkeypatch):
    private = tmp_path / "id_ed25519"
    private.write_text(PRIVATE)
    passdir = tmp_path / "pass"
    passdir.mkdir()
    base = [{**b, "_imgdir": str(passdir)} for b in _blocks(str(private))]
    monkeypatch.setattr(merge_mod, "run_pipeline_chunks", lambda *a, **k: (base, None))
    monkeypatch.setattr(merge_mod, "run_mineru", lambda *a, **k: ([], ""))
    cfg = Config()
    cfg.mineru.binary = "/bin/true"
    cfg.convert.workdir = str(tmp_path / "run")
    ok, log = convert_book(_pdf(tmp_path / "book.pdf"), "x", str(tmp_path / "out"), cfg=cfg)
    assert ok is True, log
    _assert_nothing_private(tmp_path / "out" / "x", private, log)
