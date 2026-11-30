# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Input hardening: a book slug cannot leave its output root, a cloud ZIP has limits, and
`qa flags` reports a bad file as an error.

Each CLI test checks the real file system: a refused slug must write nothing outside the root, and
the exit code must be 2 with an `error:` line, the same as a bad `--remote` host.
"""

import io
import json
import os
import sys
import zipfile

import pymupdf
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pdf2wiki.cli as cli
from pdf2wiki import batch
from pdf2wiki.convert import cloud
from pdf2wiki.phase5.book_index import index_name
from pdf2wiki.slug import InvalidSlugError, check_slug

GOOD = ["my-book", "50-algorithms", "modern-cmake-for-cpp", "a", "Book_2.0", "x.y-z_1", "a" * 100]
BAD = [
    "",
    "..",
    "../x",
    "a/../b",
    "a/b",
    "/abs",
    "a\\b",
    ".hidden",
    "-flag",
    "_x",
    "a b",
    "a..b",
    "book\n",
    "café",
    "a\x00b",
    "a" * 101,
]


@pytest.mark.parametrize("value", GOOD)
def test_check_slug_accepts_real_slugs(value):
    assert check_slug(value, "--name") == value


@pytest.mark.parametrize("value", BAD)
def test_check_slug_refuses_unsafe_values(value):
    with pytest.raises(InvalidSlugError) as e:
        check_slug(value, "--name")
    assert "--name" in str(e.value)


def test_invalid_slug_error_is_a_value_error():
    assert issubclass(InvalidSlugError, ValueError)


def _pdf(path, pages=3):
    d = pymupdf.open()
    for _ in range(pages):
        d.new_page(width=200, height=200)
    d.save(path)
    d.close()


def _entries(path):
    return sorted(os.listdir(path))


def test_qa_sample_refuses_a_traversing_name(tmp_path, capsys):
    pdf = str(tmp_path / "t.pdf")
    _pdf(pdf)
    root = tmp_path / "qa"
    before = _entries(tmp_path)
    rc = cli.main(["qa", "sample", pdf, "../escaped", "--qa-root", str(root), "-n", "1"])
    assert rc == 2
    assert "error:" in capsys.readouterr().err
    assert _entries(tmp_path) == before  # no escaped/, no escaped_sample.pdf, no qa/


def test_qa_review_name_is_not_checked_because_it_only_reads(tmp_path):
    # review.txt always goes to qa_dir; the name only builds a READ path, so an old run whose name
    # has a space must still be reviewable
    qa = tmp_path / "qa"
    blocks = qa / "out" / "Old Book_sample" / "blocks.json"
    blocks.parent.mkdir(parents=True)
    blocks.write_text("[]", encoding="utf-8")
    (qa / "mapping.json").write_text("[]", encoding="utf-8")
    assert cli.main(["qa", "review", str(qa), "Old Book"]) == 0
    assert (qa / "review.txt").exists()


def test_convert_refuses_a_traversing_name_before_any_work(tmp_path, capsys):
    pdf = str(tmp_path / "t.pdf")
    _pdf(pdf)
    before = _entries(tmp_path)
    rc = cli.main(["convert", pdf, "--name", "../x", "--out", str(tmp_path / "out")])
    assert rc == 2
    assert "error:" in capsys.readouterr().err
    assert _entries(tmp_path) == before


def test_convert_refuses_a_traversing_name_in_cloud_mode(tmp_path, capsys):
    pdf = str(tmp_path / "t.pdf")
    _pdf(pdf)
    rc = cli.main(
        ["convert", pdf, "--name", "a/b", "--out", str(tmp_path / "out"), "--mineru-cloud"]
    )
    assert rc == 2
    assert "error:" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("book", ["../x", "a/b", "/abs", "..", "..\\x", "Sample Book"])
def test_phase5_book_never_reaches_a_path_unslugified(book):
    # `phase5 --book` is free text (a title is fine), so it is not checked as a slug. It reaches the
    # file system only through index_name(), whose slugify() must keep it one plain file name.
    name = index_name(book)
    assert "/" not in name and "\\" not in name
    assert not name.startswith(".")
    assert check_slug(name, "index name") == name


@pytest.mark.parametrize(
    "entry",
    [
        'slug = "../x"\ndomain = "d"',
        'slug = "ok"\ndomain = "../d"',
        'slug = "ok"\ndomain = "a/b"',
    ],
)
def test_batch_refuses_an_unsafe_slug_or_domain_before_any_book(tmp_path, capsys, entry):
    toml = tmp_path / "books.toml"
    toml.write_text(f'[[book]]\npdf = "x.pdf"\n{entry}\n', encoding="utf-8")
    stage = tmp_path / "stage"
    rc = cli.main(["batch", str(toml), "--stage", str(stage)])
    assert rc == 2
    assert "error:" in capsys.readouterr().err
    assert not stage.exists()  # the books file is checked before the stage folder is made


def test_batch_checks_the_books_file_before_it_contacts_the_remote_host(tmp_path, monkeypatch):
    toml = tmp_path / "books.toml"
    toml.write_text('[[book]]\npdf = "x.pdf"\nslug = "../x"\n', encoding="utf-8")

    def no_ssh(*a, **k):
        raise AssertionError("ssh must not run for a bad books file")

    monkeypatch.setattr(batch.SSHExecutor, "check", no_ssh)
    stage = tmp_path / "stage"
    rc = cli.main(["batch", str(toml), "--stage", str(stage), "--remote", "gpu-box"])
    assert rc == 2
    assert not stage.exists()


def test_batch_refuses_slugs_that_differ_only_in_case(tmp_path, capsys):
    # macOS APFS is case-insensitive: `Go` and `go` would share one folder
    toml = tmp_path / "books.toml"
    toml.write_text(
        '[[book]]\npdf = "a.pdf"\nslug = "Go"\n[[book]]\npdf = "b.pdf"\nslug = "go"\n',
        encoding="utf-8",
    )
    assert cli.main(["batch", str(toml), "--stage", str(tmp_path / "stage")]) == 2
    assert "more than one book" in capsys.readouterr().err


def test_batch_refuses_a_duplicate_slug(tmp_path, capsys):
    toml = tmp_path / "books.toml"
    toml.write_text(
        '[[book]]\npdf = "a.pdf"\nslug = "same"\n[[book]]\npdf = "b.pdf"\nslug = "same"\n',
        encoding="utf-8",
    )
    rc = cli.main(["batch", str(toml), "--stage", str(tmp_path / "stage")])
    assert rc == 2
    err = capsys.readouterr().err
    assert "error:" in err and "'same'" in err and "more than one book" in err


def test_load_books_accepts_an_empty_domain(tmp_path):
    toml = tmp_path / "books.toml"
    toml.write_text('[[book]]\npdf = "x.pdf"\nslug = "ok"\n', encoding="utf-8")
    assert batch.load_books(str(toml))[0]["slug"] == "ok"


def test_qa_flags_reports_a_missing_file_as_an_error(tmp_path, capsys):
    rc = cli.main(["qa", "flags", str(tmp_path / "missing" / "blocks.json")])
    assert rc == 2
    err = capsys.readouterr().err
    assert err.startswith("error:")
    assert "Traceback" not in err


def test_qa_flags_reports_invalid_json_as_an_error(tmp_path, capsys):
    p = tmp_path / "blocks.json"
    p.write_text("{not json", encoding="utf-8")
    assert cli.main(["qa", "flags", str(p)]) == 2
    assert capsys.readouterr().err.startswith("error:")


def test_qa_flags_reports_a_directory_as_an_error(tmp_path, capsys):
    assert cli.main(["qa", "flags", str(tmp_path)]) == 2
    assert capsys.readouterr().err.startswith("error:")


@pytest.mark.parametrize("data", [{"a": 1}, 42, None, ["x"], [{"type": "code"}, 3]])
def test_qa_flags_reports_json_of_the_wrong_shape_as_an_error(tmp_path, capsys, data):
    p = tmp_path / "blocks.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    assert cli.main(["qa", "flags", str(p)]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error:")
    assert "ValueError" in err


def test_qa_flags_reports_a_field_of_the_wrong_type_as_an_error(tmp_path, capsys):
    p = tmp_path / "blocks.json"
    p.write_text(json.dumps([{"type": "code", "_code_flag": True, "abs_page": None}]), "utf-8")
    assert cli.main(["qa", "flags", str(p)]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error:")
    assert "Traceback" not in err


@pytest.mark.parametrize(
    "text",
    [
        '[{"type": "code", "_code_flag": true, "abs_page": 1e400}]',
        "[" * 100_000 + "]" * 100_000,
    ],
)
def test_qa_flags_reports_overflow_and_deep_nesting_as_errors(tmp_path, capsys, text):
    p = tmp_path / "blocks.json"
    p.write_text(text, encoding="utf-8")
    assert cli.main(["qa", "flags", str(p)]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error:") and "ValueError" in err


def test_qa_flags_reports_the_good_files_when_one_file_is_bad(tmp_path, capsys):
    good = tmp_path / "good-book" / "blocks.json"
    good.parent.mkdir()
    good.write_text(json.dumps([{"type": "text", "text": "x", "page_idx": 0}]), encoding="utf-8")
    rc = cli.main(["qa", "flags", str(good), str(tmp_path / "missing.json")])
    assert rc == 2
    out, err = capsys.readouterr()
    assert "good-book" in out
    assert err.startswith("error:") and "missing.json" in err


def test_qa_flags_still_reads_a_valid_block_list(tmp_path, capsys):
    p = tmp_path / "book" / "blocks.json"
    p.parent.mkdir()
    p.write_text(json.dumps([{"type": "text", "text": "x", "page_idx": 0}]), encoding="utf-8")
    assert cli.main(["qa", "flags", str(p)]) == 0
    assert "book" in capsys.readouterr().out


def _zip(members):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in members:
            z.writestr(name, data)
    return buf.getvalue()


def test_safe_extract_refuses_too_many_members(tmp_path, monkeypatch):
    monkeypatch.setattr(cloud, "MAX_MEMBERS", 3)
    dest = tmp_path / "d"
    with pytest.raises(cloud.CloudError) as e:
        cloud._safe_extract(_zip([(f"f{i}.txt", b"x") for i in range(4)]), str(dest))
    assert not e.value.transient
    assert not dest.exists() or _entries(dest) == []


def test_safe_extract_refuses_a_large_uncompressed_total(tmp_path, monkeypatch):
    monkeypatch.setattr(cloud, "MAX_UNZIPPED_BYTES", 1000)
    dest = tmp_path / "d"
    with pytest.raises(cloud.CloudError) as e:
        cloud._safe_extract(_zip([("big.md", b"a" * 1001)]), str(dest))  # compresses to ~20 bytes
    assert not e.value.transient
    assert not dest.exists() or _entries(dest) == []


def test_safe_extract_accepts_a_zip_at_the_limits(tmp_path, monkeypatch):
    monkeypatch.setattr(cloud, "MAX_MEMBERS", 2)
    monkeypatch.setattr(cloud, "MAX_UNZIPPED_BYTES", 10)
    dest = tmp_path / "d"
    cloud._safe_extract(_zip([("a.md", b"12345"), ("b.md", b"67890")]), str(dest))
    assert _entries(dest) == ["a.md", "b.md"]


class _Resp:
    def __init__(self, chunks, headers=None):
        self.status_code = 200
        self.headers = headers or {}
        self._chunks = chunks
        self.closed = False

    def iter_content(self, chunk_size=1):
        yield from self._chunks

    def close(self):
        self.closed = True


def test_read_capped_returns_the_body_under_the_limit():
    r = _Resp([b"ab", b"cd"])
    assert cloud._read_capped(r, 4, "u") == b"abcd"


def test_read_capped_refuses_a_body_over_the_limit():
    r = _Resp([b"ab", b"cd", b"e"])
    with pytest.raises(cloud.CloudError) as e:
        cloud._read_capped(r, 4, "u")
    assert not e.value.transient


@pytest.mark.parametrize("header", ["\u00b2", "", "abc", "-1", " 3"])
def test_read_capped_ignores_a_malformed_content_length(header):
    r = _Resp([b"ab"], headers={"Content-Length": header})
    assert cloud._read_capped(r, 4, "u") == b"ab"
    assert r.closed


def test_executors_refuse_an_unsafe_slug_on_fetch(tmp_path):
    from pdf2wiki.executor import LocalExecutor, SSHExecutor

    with pytest.raises(InvalidSlugError):
        LocalExecutor().fetch("../x", str(tmp_path), str(tmp_path))
    with pytest.raises(InvalidSlugError):
        LocalExecutor().artifacts_dir("../x", str(tmp_path))
    with pytest.raises(InvalidSlugError):
        SSHExecutor("gpu-box", "books", "work").fetch("../x", "out", str(tmp_path))


def test_read_capped_refuses_a_declared_length_over_the_limit_before_reading():
    def boom(chunk_size=1):
        raise AssertionError("body must not be read")

    r = _Resp([], headers={"Content-Length": "5"})
    r.iter_content = boom
    with pytest.raises(cloud.CloudError):
        cloud._read_capped(r, 4, "u")
