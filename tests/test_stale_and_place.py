# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Old chapter files after a new split (#147) and a failed copy at the end of a batch (#148).

#147: a new split can find other chapter boundaries. The chapter files of the old split must not
stay in `chapters/`, and the vault must at least say which of its files the new split did not write.
Only pdf2wiki's own chapter files of the same book are touched: a file with another `book:`, a file
with no frontmatter, and the book index page are never stale.

#148: the image copy and the vault copy run after phase 5. A file error there must mark the book
`place_failed` and let the batch continue.
"""

import os
import shutil
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from test_batch_flow import BOOK_MD, FakeLocal, _books_toml, _cfg

import pdf2wiki.batch as batch
import pdf2wiki.cli as cli
from pdf2wiki.phase5 import chapter_split

ONE_CHAPTER = """Front matter line.

# Chapter 1. Everything

All of the book in one chapter.
"""


def _chapter(book, title="Old"):
    return (
        f'---\ntitle: "{title}"\nbook: "{book}"\nchapter: 3\nsource: "b.pdf"\ntags: [book]\n---\n\n'
        f"# {title}\n"
    )


def _md(tmp_path, text=BOOK_MD):
    md = tmp_path / "conv" / "book.md"
    md.parent.mkdir(exist_ok=True)
    md.write_text(text, encoding="utf-8")
    return md


def test_stale_files_finds_only_old_chapters_of_the_same_book(tmp_path):
    d = tmp_path / "chapters"
    d.mkdir()
    (d / "01-keep.md").write_text(_chapter("bk"))  # planned again: not stale
    (d / "05-old-title.md").write_text(_chapter("bk"))  # stale
    (d / "06-other-book.md").write_text(_chapter("other"))  # another book: never
    (d / "07-notes.md").write_text("# my notes\n")  # no frontmatter: never
    (d / "bk-index.md").write_text(_chapter("bk"))  # the index page: never
    (d / "README.md").write_text(_chapter("bk"))  # not an NN- name: never
    planned = [str(d / "01-keep.md")]
    assert chapter_split.stale_files(str(d), planned, "bk") == [str(d / "05-old-title.md")]


def test_stale_files_of_a_missing_folder_is_empty(tmp_path):
    assert chapter_split.stale_files(str(tmp_path / "none"), [], "bk") == []


def test_phase5_apply_removes_the_chapters_of_an_old_split(tmp_path, capsys):
    md = _md(tmp_path)
    out = tmp_path / "conv" / "chapters"
    assert cli.main(["phase5", str(md), "--book", "bk", "--apply"]) == 0
    two = sorted(p.name for p in out.glob("0*.md"))
    assert len(two) == 3  # front matter + two chapters
    capsys.readouterr()

    md.write_text(ONE_CHAPTER, encoding="utf-8")  # the new split finds one chapter
    assert cli.main(["phase5", str(md), "--book", "bk", "--apply"]) == 0
    now = sorted(p.name for p in out.glob("0*.md"))
    assert now == ["00-front-matter.md", "01-chapter-1-everything.md"]
    assert "removed 2 stale chapter file(s)" in capsys.readouterr().out


def test_phase5_dry_run_lists_stale_chapters_and_removes_nothing(tmp_path, capsys):
    md = _md(tmp_path)
    out = tmp_path / "conv" / "chapters"
    assert cli.main(["phase5", str(md), "--book", "bk", "--apply"]) == 0
    md.write_text(ONE_CHAPTER, encoding="utf-8")
    capsys.readouterr()
    assert cli.main(["phase5", str(md), "--book", "bk"]) == 0
    text = capsys.readouterr().out
    assert "would remove 2 stale chapter file(s)" in text
    assert len(list(out.glob("0*.md"))) == 3  # untouched


def test_batch_reports_vault_files_that_the_new_split_did_not_write(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(batch, "LocalExecutor", FakeLocal)
    vault = tmp_path / "vault"
    dest = vault / "d" / "book-0"
    dest.mkdir(parents=True)
    old = dest / "09-old-chapter.md"
    old.write_text(_chapter("book-0"))
    mine = dest / "my-notes.md"
    mine.write_text("# notes\n")

    manifest = batch.run_batch(
        _books_toml(tmp_path, 1), _cfg(tmp_path), str(tmp_path / "stage"), vault=str(vault)
    )
    entry = manifest["book-0"]
    assert entry["status"] == "done"
    assert entry["vault_stale"] == ["09-old-chapter.md"]
    assert old.exists() and mine.exists()  # the vault is never cleaned, only reported
    assert "09-old-chapter.md" in capsys.readouterr().out


def test_batch_vault_entry_has_no_stale_key_when_nothing_is_stale(tmp_path, monkeypatch):
    monkeypatch.setattr(batch, "LocalExecutor", FakeLocal)
    manifest = batch.run_batch(
        _books_toml(tmp_path, 1),
        _cfg(tmp_path),
        str(tmp_path / "stage"),
        vault=str(tmp_path / "vault"),
    )
    assert "vault_stale" not in manifest["book-0"]


def test_a_failed_vault_copy_marks_the_book_and_the_batch_continues(tmp_path, monkeypatch):
    # #148
    monkeypatch.setattr(batch, "LocalExecutor", FakeLocal)
    real = shutil.copytree
    calls = []

    def flaky(src, dst, *a, **k):  # copytree calls itself for each subfolder
        calls.append(dst)
        if len(calls) == 1:
            raise OSError(28, "No space left on device")
        return real(src, dst, *a, **k)

    monkeypatch.setattr(batch.shutil, "copytree", flaky)
    manifest = batch.run_batch(
        _books_toml(tmp_path, 2), _cfg(tmp_path), str(tmp_path / "stage"), vault=str(tmp_path / "v")
    )
    assert manifest["book-0"]["status"] == "place_failed"
    assert manifest["book-0"]["error_class"] == "place"
    assert "No space left" in manifest["book-0"]["error"]
    assert manifest["book-1"]["status"] == "done"  # the batch went on


def test_a_failed_image_copy_marks_the_book_and_the_batch_continues(tmp_path, monkeypatch):
    monkeypatch.setattr(batch, "LocalExecutor", FakeLocal)
    real = shutil.copy
    seen = []

    def flaky(src, dst, *a, **k):
        seen.append(dst)
        if "book-0" in str(dst):
            raise PermissionError(13, "Permission denied")
        return real(src, dst, *a, **k)

    monkeypatch.setattr(batch.shutil, "copy", flaky)
    manifest = batch.run_batch(_books_toml(tmp_path, 2), _cfg(tmp_path), str(tmp_path / "stage"))
    assert manifest["book-0"]["status"] == "place_failed"
    assert manifest["book-1"]["status"] == "done"


def test_stale_files_never_lists_a_planned_name_in_another_unicode_form_or_case(tmp_path):
    import unicodedata

    d = tmp_path / "chapters"
    d.mkdir()
    nfd = unicodedata.normalize("NFD", "05-café.md")
    (d / nfd).write_text(_chapter("bk"))
    (d / "06-Upper.md").write_text(_chapter("bk"))
    planned = [str(d / unicodedata.normalize("NFC", "05-café.md")), str(d / "06-upper.md")]
    assert chapter_split.stale_files(str(d), planned, "bk") == []


def test_phase5_with_an_out_folder_lists_stale_files_and_removes_nothing(tmp_path, capsys):
    # an --out folder (a vault, for example) can hold later edits (#147 review)
    md = _md(tmp_path)
    out = tmp_path / "vault-book"
    assert cli.main(["phase5", str(md), "--book", "bk", "--out", str(out), "--apply"]) == 0
    md.write_text(ONE_CHAPTER, encoding="utf-8")
    capsys.readouterr()
    assert cli.main(["phase5", str(md), "--book", "bk", "--out", str(out), "--apply"]) == 0
    assert "found (not removed" in capsys.readouterr().out
    names = sorted(p.name for p in out.glob("0*.md"))
    assert "01-chapter-1-beginnings.md" in names and "02-chapter-2-endings.md" in names  # kept


def test_a_stale_file_that_cannot_be_removed_does_not_fail_phase5(tmp_path, monkeypatch, capsys):
    md = _md(tmp_path)
    assert cli.main(["phase5", str(md), "--book", "bk", "--apply"]) == 0
    md.write_text(ONE_CHAPTER, encoding="utf-8")
    capsys.readouterr()

    def denied(path):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr("pdf2wiki.phase5.os.remove", denied)
    assert cli.main(["phase5", str(md), "--book", "bk", "--apply"]) == 0
    assert "could not remove" in capsys.readouterr().out


def test_a_failing_vault_stale_report_still_marks_the_book_done(tmp_path, monkeypatch):
    import builtins

    monkeypatch.setattr(batch, "LocalExecutor", FakeLocal)
    vault = tmp_path / "v"
    for i in (0, 1):
        dest = vault / "d" / f"book-{i}"
        dest.mkdir(parents=True)
        (dest / "09-old.md").write_text(_chapter(f"book-{i}"))
    real_print = builtins.print

    def cp1252_print(*a, **k):  # a stdout that cannot encode the warning sign
        if any("earlier split" in str(x) for x in a):
            raise UnicodeEncodeError("cp1252", "\u26a0", 0, 1, "character maps to <undefined>")
        return real_print(*a, **k)

    monkeypatch.setattr(builtins, "print", cp1252_print)
    manifest = batch.run_batch(
        _books_toml(tmp_path, 2), _cfg(tmp_path), str(tmp_path / "stage"), vault=str(vault)
    )
    assert manifest["book-0"]["status"] == "done"
    assert manifest["book-1"]["status"] == "done"
