# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A cached MinerU pass is reused only for the same PDF and the same pass (#145).

The decisions (D1 to D4) are in the issue: the MinerU version is recorded, never compared; a
marker from 0.4.3 or earlier (`ok`) is reused with one note per book; the local hybrid engine and
an offload server are one pass kind; a changed key runs that pass again, and only that pass.

Two rules from earlier work must hold: a cached pass needs no MinerU (a merge-only run works on a
host without it), and a pass is never deleted because the PDF cannot be read.

The fake `mineru` counts its real runs in a file, so each test sees exactly which passes ran.
"""

import json
import os
import subprocess
import sys

import pymupdf
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pdf2wiki.convert.merge as merge_mod
from pdf2wiki.stop import Stopped

RUN = (
    'echo run >> "$(dirname "$0")/runs"; '
    'while [ $# -gt 0 ]; do if [ "$1" = -o ]; then out=$2; fi; shift; done; '
    'mkdir -p "$out/book/txt"; echo "[]" > "$out/book/txt/book_content_list.json"'
)


@pytest.fixture(autouse=True)
def _fresh_versions(monkeypatch):
    monkeypatch.setattr(merge_mod, "_VERSIONS", {})
    monkeypatch.setattr(merge_mod, "_VERSION_LINES", {})


def _mineru(tmp_path, version="mineru, version 3.4.2"):
    d = tmp_path / "bin"
    d.mkdir(parents=True, exist_ok=True)
    m = d / "mineru"
    m.write_text(
        f"#!/bin/sh\nif [ \"$1\" = --version ]; then echo '{version}'; exit 0; fi\n{RUN}\n"
    )
    m.chmod(0o755)
    return str(m)


def _runs(binary):
    f = os.path.join(os.path.dirname(binary), "runs")
    return len(open(f).read().split()) if os.path.exists(f) else 0


def _pdf(path, text="page"):
    d = pymupdf.open()
    d.new_page().insert_text((72, 72), text)
    d.save(str(path))
    d.close()
    return str(path)


def _pass(tmp_path, binary, pdf, backend="pipeline", extra=("-m", "txt"), cache=None, name="p"):
    return merge_mod.run_mineru(
        binary,
        pdf,
        0,
        0,
        backend,
        list(extra),
        str(tmp_path / name),
        str(tmp_path),
        dict(os.environ),
        cache=cache,
    )


def test_a_pass_writes_a_json_key(tmp_path):
    binary, pdf = _mineru(tmp_path), _pdf(tmp_path / "a.pdf")
    _pass(tmp_path, binary, pdf)
    m = json.loads((tmp_path / "p" / ".done").read_text())
    assert m["cache"] == 2
    assert m["pdf_sha256"] == merge_mod.sha256_file(pdf)
    assert m["pass"] == "pipeline" and m["args"] == ["-m", "txt"] and m["pages"] == [0, 0]
    assert m["recorded"]["mineru"] == "3.4"


def test_the_same_pdf_and_pass_is_reused_without_mineru(tmp_path):
    binary, pdf = _mineru(tmp_path), _pdf(tmp_path / "a.pdf")
    _pass(tmp_path, binary, pdf)
    os.remove(binary)  # a merge-only run on a host with no MinerU
    _pass(tmp_path, "/nonexistent/mineru", pdf)
    assert _runs(binary) == 1


def test_a_new_pdf_under_the_same_folder_runs_the_pass_again(tmp_path, capsys):
    binary = _mineru(tmp_path)
    _pass(tmp_path, binary, _pdf(tmp_path / "a.pdf", "first edition"))
    _pass(tmp_path, binary, _pdf(tmp_path / "a.pdf", "second edition"))
    assert _runs(binary) == 2
    assert "pdf_sha256 changed" in capsys.readouterr().out


def test_a_new_effort_runs_the_hybrid_pass_again(tmp_path, capsys):
    binary, pdf = _mineru(tmp_path), _pdf(tmp_path / "a.pdf")
    _pass(tmp_path, binary, pdf, "hybrid-engine", ("--effort", "medium"), name="hy")
    _pass(tmp_path, binary, pdf, "hybrid-engine", ("--effort", "high"), name="hy")
    assert _runs(binary) == 2
    assert "args changed" in capsys.readouterr().out


def test_the_offload_server_and_the_local_engine_share_a_hybrid_pass(tmp_path):
    # D3: hybrid-engine and hybrid-http-client -u URL run the same VLM
    binary, pdf = _mineru(tmp_path), _pdf(tmp_path / "a.pdf")
    _pass(tmp_path, binary, pdf, "hybrid-engine", ("--effort", "high"), name="hy")
    _pass(
        tmp_path,
        binary,
        pdf,
        "hybrid-http-client",
        ("--effort", "high", "-u", "http://box:30000"),
        name="hy",
    )
    assert _runs(binary) == 1


def test_the_recorded_backend_and_server_are_kept(tmp_path):
    binary, pdf = _mineru(tmp_path), _pdf(tmp_path / "a.pdf")
    _pass(
        tmp_path,
        binary,
        pdf,
        "hybrid-http-client",
        ("--effort", "high", "-u", "http://box:30000"),
        name="hy",
    )
    m = json.loads((tmp_path / "hy" / ".done").read_text())
    assert m["pass"] == "hybrid" and m["args"] == ["--effort", "high"]
    assert m["recorded"]["backend"] == "hybrid-http-client"
    assert m["recorded"]["server"] == "http://box:30000"


def test_the_recorded_server_keeps_no_credentials(tmp_path):
    binary, pdf = _mineru(tmp_path), _pdf(tmp_path / "a.pdf")
    url = "https://user:token@gpu:30000/v1?key=secret"
    _pass(tmp_path, binary, pdf, "hybrid-http-client", ("--effort", "high", "-u", url), name="hy")
    m = json.loads((tmp_path / "hy" / ".done").read_text())
    assert m["recorded"]["server"] == "https://gpu:30000"


def test_another_backend_is_its_own_pass_kind(tmp_path):
    binary, pdf = _mineru(tmp_path), _pdf(tmp_path / "a.pdf")
    _pass(tmp_path, binary, pdf, "hybrid-engine", ("--effort", "high"), name="hy")
    _pass(tmp_path, binary, pdf, "vlm-engine", ("--effort", "high"), name="hy")
    assert _runs(binary) == 2


def test_two_formats_of_one_version_are_one_version(tmp_path):
    pdf = _pdf(tmp_path / "a.pdf")
    cache = merge_mod.PassCache.for_pdf(pdf)
    _pass(tmp_path, _mineru(tmp_path / "x", "mineru, version 3.4.2"), pdf, cache=cache, name="p1")
    _pass(tmp_path, _mineru(tmp_path / "y", "MinerU version 3.4"), pdf, cache=cache, name="p2")
    assert cache.versions == {"3.4"} and cache.notes() == []


def test_a_failed_new_pass_puts_the_old_pass_back(tmp_path):
    # review #145: a changed key must not cost the cached pass when the new one cannot run
    binary, pdf = _mineru(tmp_path), _pdf(tmp_path / "a.pdf")
    _pass(tmp_path, binary, pdf, "hybrid-engine", ("--effort", "medium"), name="hy")
    before = (tmp_path / "hy" / ".done").read_text()
    with pytest.raises(merge_mod.PassFailed, match="mineru CLI is not found"):
        _pass(tmp_path, "", pdf, "hybrid-engine", ("--effort", "high"), name="hy")
    assert (tmp_path / "hy" / ".done").read_text() == before
    assert not (tmp_path / "hy.replaced").exists()


def test_an_unreadable_pdf_with_a_changed_pass_keeps_the_cache(tmp_path):
    binary, pdf = _mineru(tmp_path), _pdf(tmp_path / "a.pdf")
    _pass(tmp_path, binary, pdf, "hybrid-engine", ("--effort", "medium"), name="hy")
    os.remove(pdf)
    with pytest.raises(merge_mod.PassFailed, match="cached pass .* is kept"):
        _pass(tmp_path, binary, pdf, "hybrid-engine", ("--effort", "high"), name="hy")
    assert (tmp_path / "hy" / ".done").exists() and _runs(binary) == 1


def test_a_partial_new_pass_from_a_killed_run_never_harms_the_cached_pass(tmp_path):
    binary, pdf = _mineru(tmp_path), _pdf(tmp_path / "a.pdf")
    _pass(tmp_path, binary, pdf)
    (tmp_path / "p.new" / "half").mkdir(parents=True)  # killed while MinerU wrote, no .done
    _pass(tmp_path, binary, pdf)
    assert _runs(binary) == 1 and (tmp_path / "p" / ".done").exists()


def test_a_finished_new_pass_from_a_killed_run_is_used(tmp_path):
    # killed after the new pass wrote .done, before the swap: that pass is used, not run again
    binary, pdf = _mineru(tmp_path), _pdf(tmp_path / "a.pdf")
    _pass(tmp_path, binary, pdf, "hybrid-engine", ("--effort", "high"), name="hy")  # the old pass
    _pass(tmp_path, binary, pdf, "hybrid-engine", ("--effort", "medium"), name="src")
    os.rename(tmp_path / "src", tmp_path / "hy.new")  # the new, complete, not swapped in
    _pass(tmp_path, binary, pdf, "hybrid-engine", ("--effort", "medium"), name="hy")
    assert _runs(binary) == 2  # no third run
    assert json.loads((tmp_path / "hy" / ".done").read_text())["args"] == ["--effort", "medium"]
    assert not (tmp_path / "hy.new").exists()


def test_a_failed_new_pass_leaves_the_cached_pass_and_its_own_output(tmp_path):
    binary, pdf = _mineru(tmp_path), _pdf(tmp_path / "a.pdf")
    _pass(tmp_path, binary, pdf, "hybrid-engine", ("--effort", "medium"), name="hy")
    before = (tmp_path / "hy" / ".done").read_text()
    bad = tmp_path / "bad"
    bad.mkdir()
    fail = bad / "mineru"
    fail.write_text(
        "#!/bin/sh\nif [ \"$1\" = --version ]; then echo 'mineru, version 3.4.2'; exit 0; fi\n"
        'while [ $# -gt 0 ]; do if [ "$1" = -o ]; then out=$2; fi; shift; done\n'
        'mkdir -p "$out/partial"; echo boom; exit 1\n'
    )
    fail.chmod(0o755)
    with pytest.raises(merge_mod.PassFailed, match="exit 1"):
        _pass(tmp_path, str(fail), pdf, "hybrid-engine", ("--effort", "high"), name="hy")
    assert (tmp_path / "hy" / ".done").read_text() == before  # old pass untouched
    assert (tmp_path / "hy.new" / "partial").exists()  # evidence kept until the next run


def test_ctrl_c_kills_the_mineru_process_group(tmp_path, monkeypatch):
    killed = {}

    class Proc:
        pid = 4242

        def wait(self, timeout=None):
            if "done" not in killed:
                killed["done"] = True
                raise KeyboardInterrupt
            return -9

    monkeypatch.setattr(merge_mod, "require_supported_mineru", lambda *a, **k: None)
    monkeypatch.setattr(merge_mod.subprocess, "Popen", lambda *a, **k: Proc())
    monkeypatch.setattr(merge_mod.os, "getpgid", lambda pid: pid)
    monkeypatch.setattr(merge_mod.os, "killpg", lambda pg, sig: killed.setdefault("pg", pg))
    with pytest.raises(KeyboardInterrupt):
        _pass(tmp_path, "mineru", _pdf(tmp_path / "a.pdf"))
    assert killed["pg"] == 4242


@pytest.mark.parametrize(
    ("url", "origin"),
    [
        ("http://[::1]:8000/v1", "http://[::1]:8000"),
        ("http://gpu:notaport/", "http://gpu"),
        ("https://user:pw@gpu/x?k=1", "https://gpu"),
        ("localhost:30000", "localhost:30000"),
    ],
)
def test_the_server_origin(url, origin):
    assert merge_mod._server_origin(url) == origin


def test_a_symlinked_pass_folder_can_run_again(tmp_path):
    binary, pdf = _mineru(tmp_path), _pdf(tmp_path / "a.pdf")
    real = tmp_path / "elsewhere"
    real.mkdir()
    (tmp_path / "p").symlink_to(real)  # a partial pass moved to another disk
    blocks, _ = _pass(tmp_path, binary, pdf)
    assert blocks == [] and _runs(binary) == 1


def test_a_done_with_no_content_list_says_why_it_runs(tmp_path, capsys):
    binary, pdf = _mineru(tmp_path), _pdf(tmp_path / "a.pdf")
    _pass(tmp_path, binary, pdf)
    for f in (tmp_path / "p").rglob("*content_list.json"):
        f.unlink()
    _pass(tmp_path, binary, pdf)
    assert ".done has no content list" in capsys.readouterr().out


def test_an_old_ok_marker_is_reused_and_counted(tmp_path):
    binary, pdf = _mineru(tmp_path), _pdf(tmp_path / "a.pdf")
    out = tmp_path / "p" / "book" / "txt"
    out.mkdir(parents=True)
    (out / "book_content_list.json").write_text("[]")
    (tmp_path / "p" / ".done").write_text("ok\n")
    cache = merge_mod.PassCache.for_pdf(pdf)
    _pass(tmp_path, binary, pdf, cache=cache)
    assert _runs(binary) == 0
    assert cache.legacy == [str(tmp_path / "p")]


@pytest.mark.parametrize("marker", ["", "garbage", '{"cache": 2}', "[]", "ok ok"])
def test_a_damaged_marker_is_never_trusted(tmp_path, marker, capsys):
    binary, pdf = _mineru(tmp_path), _pdf(tmp_path / "a.pdf")
    _pass(tmp_path, binary, pdf)
    (tmp_path / "p" / ".done").write_text(marker)
    _pass(tmp_path, binary, pdf)
    assert _runs(binary) == 2
    assert ".done is not valid" in capsys.readouterr().out


def test_a_partial_pass_folder_is_cleared_before_the_run(tmp_path):
    binary, pdf = _mineru(tmp_path), _pdf(tmp_path / "a.pdf")
    stale = tmp_path / "p" / "old" / "txt"
    stale.mkdir(parents=True)
    (stale / "old_content_list.json").write_text('[{"type": "text", "text": "stale"}]')
    blocks, _ = _pass(tmp_path, binary, pdf)  # no .done: an interrupted pass
    assert blocks == []  # the stale content list was not read
    assert not stale.exists()


def test_an_unreadable_pdf_never_deletes_a_cached_pass(tmp_path):
    binary, pdf = _mineru(tmp_path), _pdf(tmp_path / "a.pdf")
    _pass(tmp_path, binary, pdf)
    os.remove(pdf)
    _pass(tmp_path, binary, pdf)  # a direct caller with a wrong path: no hash, so no comparison
    assert _runs(binary) == 1
    assert (tmp_path / "p" / ".done").exists()


def test_the_book_reports_mixed_mineru_versions(tmp_path):
    pdf = _pdf(tmp_path / "a.pdf")
    old = _mineru(tmp_path / "old", "mineru, version 3.4.2")
    new = _mineru(tmp_path / "new", "mineru, version 3.5.0")
    cache = merge_mod.PassCache.for_pdf(pdf)
    _pass(tmp_path, old, pdf, cache=cache, name="p1")
    _pass(tmp_path, new, pdf, cache=cache, name="p2")
    assert cache.versions == {"3.4", "3.5"}
    assert any("mixes" in n for n in cache.notes())


def test_one_note_for_old_passes(tmp_path):
    cache = merge_mod.PassCache("0" * 64)
    cache.legacy = ["a", "b", "c"]
    notes = cache.notes()
    assert len(notes) == 1 and "3 cached pass(es)" in notes[0]


def _book_mineru(tmp_path):
    """A `mineru` that writes one text block per page of its `-s`..`-e` range, and counts runs."""
    d = tmp_path / "bookbin"
    d.mkdir()
    m = d / "mineru"
    m.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "a = sys.argv[1:]\n"
        "if a == ['--version']:\n"
        "    print('mineru, version 3.4.2'); sys.exit(0)\n"
        "open(os.path.join(os.path.dirname(__file__), 'runs'), 'a').write('run\\n')\n"
        "out, s, e = a[a.index('-o') + 1], int(a[a.index('-s') + 1]), int(a[a.index('-e') + 1])\n"
        "os.makedirs(os.path.join(out, 'book', 'txt'), exist_ok=True)\n"
        "blocks = [{'type': 'text', 'page_idx': i, 'bbox': [0, 0, 9, 9], 'text': f'page {s + i}'}\n"
        "          for i in range(e - s + 1)]\n"
        "json.dump(blocks, open(os.path.join(out, 'book', 'txt', 'book_content_list.json'), 'w'))\n"
    )
    m.chmod(0o755)
    return str(m)


def _book_pdf(tmp_path, text="body text with enough characters to count as a real page"):
    d = pymupdf.open()
    for i in range(3):
        d.new_page().insert_text((72, 100), f"Page {i} {text}")
    p = tmp_path / "book.pdf"
    d.save(str(p))
    d.close()
    return str(p)


def _book_cfg(tmp_path, binary):
    from pdf2wiki.config import Config

    cfg = Config()
    cfg.mineru.binary = binary
    cfg.convert.workdir = str(tmp_path / "run")
    return cfg


def test_convert_book_reruns_nothing_for_the_same_book_even_without_mineru(tmp_path):
    from pdf2wiki.convert.merge import convert_book

    binary, pdf = _book_mineru(tmp_path), _book_pdf(tmp_path)
    ok, _ = convert_book(pdf, "b", str(tmp_path / "out"), cfg=_book_cfg(tmp_path, binary))
    assert ok and _runs(binary) == 1  # 3 plain-text pages: one pipeline pass, no hybrid run
    ok, log = convert_book(pdf, "b", str(tmp_path / "out"), cfg=_book_cfg(tmp_path, "/nonexistent"))
    assert ok, log  # a merge-only run: every pass is cached, no MinerU is needed
    assert _runs(binary) == 1


def test_convert_book_runs_the_passes_again_for_a_new_edition(tmp_path, capsys):
    from pdf2wiki.convert.merge import convert_book

    binary = _book_mineru(tmp_path)
    cfg = _book_cfg(tmp_path, binary)
    convert_book(_book_pdf(tmp_path), "b", str(tmp_path / "out"), cfg=cfg)
    capsys.readouterr()
    new = _book_pdf(tmp_path, "second edition text, long enough to count as a page")
    ok, _ = convert_book(new, "b", str(tmp_path / "out"), cfg=cfg)
    assert ok and _runs(binary) == 2
    assert "pdf_sha256 changed since the cached pass" in capsys.readouterr().out


def test_convert_book_gives_one_note_for_old_passes(tmp_path):
    from pdf2wiki.convert.merge import convert_book

    binary, pdf = _book_mineru(tmp_path), _book_pdf(tmp_path)
    cfg = _book_cfg(tmp_path, binary)
    convert_book(pdf, "b", str(tmp_path / "out"), cfg=cfg)
    for done in (tmp_path / "out" / "b").glob("*/.done"):
        done.write_text("ok\n")  # as pdf2wiki 0.4.3 wrote it
    ok, log = convert_book(pdf, "b", str(tmp_path / "out"), cfg=cfg)
    assert ok and _runs(binary) == 1
    assert log.count("come from pdf2wiki 0.4.3 or earlier") == 1


def test_convert_book_stops_on_an_unreadable_pdf_and_keeps_the_cache(tmp_path):
    from pdf2wiki.convert.merge import convert_book

    binary, pdf = _book_mineru(tmp_path), _book_pdf(tmp_path)
    cfg = _book_cfg(tmp_path, binary)
    convert_book(pdf, "b", str(tmp_path / "out"), cfg=cfg)
    os.chmod(pdf, 0)
    try:
        ok, log = convert_book(pdf, "b", str(tmp_path / "out"), cfg=cfg)
    finally:
        os.chmod(pdf, 0o644)
    assert not ok
    assert "cannot read PDF" in log
    assert list((tmp_path / "out" / "b").glob("*/.done"))  # nothing deleted


def test_a_merge_only_run_needs_no_mineru_on_path_or_in_the_config(tmp_path, monkeypatch):
    from pdf2wiki.convert.merge import convert_book

    binary, pdf = _book_mineru(tmp_path), _book_pdf(tmp_path)
    convert_book(pdf, "b", str(tmp_path / "out"), cfg=_book_cfg(tmp_path, binary))
    cfg = _book_cfg(tmp_path, "")
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))  # no `mineru` anywhere
    ok, log = convert_book(pdf, "b", str(tmp_path / "out"), cfg=cfg)
    assert ok, log
    assert _runs(binary) == 1


def test_the_reason_a_pass_runs_again_is_in_the_convert_log(tmp_path):
    from pdf2wiki.convert.merge import convert_book

    binary = _book_mineru(tmp_path)
    cfg = _book_cfg(tmp_path, binary)
    convert_book(_book_pdf(tmp_path), "b", str(tmp_path / "out"), cfg=cfg)
    new = _book_pdf(tmp_path, "second edition text, long enough to count as a page")
    ok, log = convert_book(new, "b", str(tmp_path / "out"), cfg=cfg)
    assert ok and "pdf_sha256 changed since the cached pass" in log


def test_the_notes_appear_when_the_book_fails(tmp_path, monkeypatch):
    from pdf2wiki.convert.merge import convert_book

    binary, pdf = _book_mineru(tmp_path), _book_pdf(tmp_path)
    cfg = _book_cfg(tmp_path, binary)
    convert_book(pdf, "b", str(tmp_path / "out"), cfg=cfg)
    for done in (tmp_path / "out" / "b").glob("*/.done"):
        done.write_text("ok\n")  # as pdf2wiki 0.4.3 wrote it
    monkeypatch.setattr(merge_mod, "coverage_gaps", lambda *a, **k: [1])  # the book fails
    ok, log = convert_book(pdf, "b", str(tmp_path / "out"), cfg=cfg)
    assert not ok and "FAILED" in log
    assert "come from pdf2wiki 0.4.3 or earlier" in log


def test_a_done_with_a_recorded_field_of_the_wrong_type_is_damaged_not_a_crash(tmp_path, capsys):
    binary, pdf = _mineru(tmp_path), _pdf(tmp_path / "a.pdf")
    _pass(tmp_path, binary, pdf)
    done = tmp_path / "p" / ".done"
    m = json.loads(done.read_text())
    m["recorded"] = "3.4.2"
    done.write_text(json.dumps(m))
    _pass(tmp_path, binary, pdf)
    assert _runs(binary) == 2
    assert ".done is not valid" in capsys.readouterr().out


def test_a_failed_pass_output_is_removed_when_the_cache_is_used(tmp_path):
    binary, pdf = _mineru(tmp_path), _pdf(tmp_path / "a.pdf")
    _pass(tmp_path, binary, pdf)
    (tmp_path / "p.new" / "partial").mkdir(parents=True)
    _pass(tmp_path, binary, pdf)
    assert not (tmp_path / "p.new").exists()


def test_a_missing_mineru_says_how_to_install_it(tmp_path):
    with pytest.raises(merge_mod.PassFailed, match=r"Install: .*mineru\[all\]"):
        _pass(tmp_path, "", _pdf(tmp_path / "a.pdf"))


def test_sigterm_during_a_pass_kills_the_mineru_process_group(tmp_path, monkeypatch):
    import signal

    killed = {}

    class Proc:
        pid = 4343

        def wait(self, timeout=None):
            if "sent" not in killed:
                killed["sent"] = True
                os.kill(os.getpid(), signal.SIGTERM)  # as the remote `timeout` does
            return -9

    monkeypatch.setattr(merge_mod, "require_supported_mineru", lambda *a, **k: None)
    monkeypatch.setattr(merge_mod.subprocess, "Popen", lambda *a, **k: Proc())
    monkeypatch.setattr(merge_mod.os, "getpgid", lambda pid: pid)
    monkeypatch.setattr(merge_mod.os, "killpg", lambda pg, sig: killed.setdefault("pg", pg))
    before = signal.getsignal(signal.SIGTERM)
    with pytest.raises(Stopped):
        _pass(tmp_path, "mineru", _pdf(tmp_path / "a.pdf"))
    assert killed["pg"] == 4343
    assert signal.getsignal(signal.SIGTERM) == before  # the handler is put back


def test_an_ignored_sighup_stays_ignored_during_a_pass():
    # `nohup pdf2wiki convert ...`: a lost ssh session must not stop hours of GPU work
    import signal

    old_hup = signal.signal(signal.SIGHUP, signal.SIG_IGN)
    try:
        with merge_mod._signals_raise():
            assert signal.getsignal(signal.SIGHUP) is signal.SIG_IGN
            assert signal.getsignal(signal.SIGTERM) is not signal.SIG_DFL
        assert signal.getsignal(signal.SIGHUP) is signal.SIG_IGN
    finally:
        signal.signal(signal.SIGHUP, old_hup)


def test_a_failed_rerun_keeps_the_log_of_the_cached_pass(tmp_path):
    binary, pdf = _mineru(tmp_path), _pdf(tmp_path / "a.pdf")
    _pass(tmp_path, binary, pdf, "hybrid-engine", ("--effort", "medium"), name="hy")
    (tmp_path / "hy.log").write_text("the log of the cached pass\n")
    bad = tmp_path / "bad"
    bad.mkdir()
    fail = bad / "mineru"
    fail.write_text(
        "#!/bin/sh\nif [ \"$1\" = --version ]; then echo 'mineru, version 3.4.2'; exit 0; fi\n"
        "echo boom; exit 1\n"
    )
    fail.chmod(0o755)
    with pytest.raises(merge_mod.PassFailed, match=r"hy\.new\.log"):
        _pass(tmp_path, str(fail), pdf, "hybrid-engine", ("--effort", "high"), name="hy")
    assert (tmp_path / "hy.log").read_text() == "the log of the cached pass\n"
    assert "boom" in (tmp_path / "hy.new.log").read_text()


def test_a_successful_rerun_moves_its_log_over_the_old_one(tmp_path):
    binary, pdf = _mineru(tmp_path), _pdf(tmp_path / "a.pdf")
    _pass(tmp_path, binary, pdf, "hybrid-engine", ("--effort", "medium"), name="hy")
    (tmp_path / "hy.log").write_text("old\n")
    _pass(tmp_path, binary, pdf, "hybrid-engine", ("--effort", "high"), name="hy")
    assert (tmp_path / "hy.log").read_text() != "old\n"
    assert not (tmp_path / "hy.new.log").exists()


def test_an_unparsable_server_url_records_nothing_and_never_fails():
    assert merge_mod._server_origin("http://[fd00::5:30000") == ""
    # a password with an unescaped `/`: the text before it is not a host
    assert merge_mod._server_origin("https://SECRET/x@gpu:30000") == ""


def test_an_output_path_with_glob_characters_finds_its_pass(tmp_path):
    binary, pdf = _mineru(tmp_path), _pdf(tmp_path / "a.pdf")
    blocks, _ = _pass(tmp_path, binary, pdf, name="books [2026]")
    _pass(tmp_path, binary, pdf, name="books [2026]")
    assert blocks == [] and _runs(binary) == 1


def test_a_signal_during_convert_book_is_logged_before_it_stops(tmp_path, monkeypatch, capsys):
    from pdf2wiki.convert.merge import convert_book

    def stopped(*a, **k):
        raise Stopped(15)

    monkeypatch.setattr(merge_mod, "run_pipeline_chunks", stopped)
    pdf = _book_pdf(tmp_path)
    with pytest.raises(Stopped):
        convert_book(pdf, "b", str(tmp_path / "out"), cfg=_book_cfg(tmp_path, "/bin/true"))
    assert "FAILED: stopped by signal 15" in capsys.readouterr().out


def test_a_finished_new_pass_is_never_adopted_when_the_pdf_cannot_be_read(tmp_path):
    binary, pdf = _mineru(tmp_path), _pdf(tmp_path / "a.pdf")
    _pass(tmp_path, binary, pdf, name="p")
    _pass(tmp_path, binary, _pdf(tmp_path / "b.pdf", "other edition"), name="src")
    os.rename(tmp_path / "src", tmp_path / "p.new")
    before = (tmp_path / "p" / ".done").read_text()
    _pass(tmp_path, binary, str(tmp_path / "missing.pdf"), name="p")
    assert (tmp_path / "p" / ".done").read_text() == before


def test_a_handler_not_set_from_python_is_restored_as_the_default(monkeypatch):
    # signal.signal returns None for a handler set outside Python; restoring None raises TypeError
    import signal

    calls = []

    def fake_signal(s, h):
        calls.append(h)
        return None  # as for a handler that C code set

    monkeypatch.setattr(merge_mod.signal, "getsignal", lambda s: signal.SIG_DFL)
    monkeypatch.setattr(merge_mod.signal, "signal", fake_signal)
    with merge_mod._signals_raise():
        pass
    restores = calls[len(calls) // 2 :]
    assert restores and all(h is signal.SIG_DFL for h in restores)


def test_a_failed_pass_log_goes_when_the_cache_is_used(tmp_path):
    binary, pdf = _mineru(tmp_path), _pdf(tmp_path / "a.pdf")
    _pass(tmp_path, binary, pdf)
    (tmp_path / "p.new.log").write_text("an old failure\n")
    _pass(tmp_path, binary, pdf)
    assert not (tmp_path / "p.new.log").exists()


def test_every_pass_logs_beside_new_while_it_runs_and_keeps_the_log_after(tmp_path):
    binary, pdf = _mineru(tmp_path), _pdf(tmp_path / "a.pdf")
    _pass(tmp_path, binary, pdf)
    assert (tmp_path / "p.log").exists() and not (tmp_path / "p.new.log").exists()


def _signal_inside_popen(monkeypatch, sig):
    """Popen gets the signal after the fork, before it returns: `proc` is not set yet (#166)."""
    import signal

    killed = {}

    class Proc:
        pid = 4545

        def wait(self, timeout=None):
            killed.setdefault("waited", True)
            return -9

    def popen(*a, **k):
        os.kill(os.getpid(), sig)
        killed["started"] = True  # the handler must not raise before Popen returns
        return Proc()

    monkeypatch.setattr(merge_mod, "require_supported_mineru", lambda *a, **k: None)
    monkeypatch.setattr(merge_mod.subprocess, "Popen", popen)
    monkeypatch.setattr(merge_mod.os, "getpgid", lambda pid: pid)
    monkeypatch.setattr(merge_mod.os, "killpg", lambda pg, s: killed.setdefault("pg", pg))
    return killed, signal.getsignal(sig)


def test_a_sigterm_inside_popen_still_kills_mineru(tmp_path, monkeypatch):
    import signal

    killed, before = _signal_inside_popen(monkeypatch, signal.SIGTERM)
    with pytest.raises(Stopped) as e:
        _pass(tmp_path, "mineru", _pdf(tmp_path / "a.pdf"))
    assert e.value.signum == signal.SIGTERM
    assert killed["started"] and killed["pg"] == 4545
    assert signal.getsignal(signal.SIGTERM) == before


def test_a_ctrl_c_inside_popen_still_kills_mineru(tmp_path, monkeypatch):
    import signal

    killed, before = _signal_inside_popen(monkeypatch, signal.SIGINT)
    with pytest.raises(KeyboardInterrupt):
        _pass(tmp_path, "mineru", _pdf(tmp_path / "a.pdf"))
    assert killed["started"] and killed["pg"] == 4545
    assert signal.getsignal(signal.SIGINT) is before  # Ctrl-C raises again after the start


def test_a_stop_outranks_a_ctrl_c_held_while_mineru_starts():
    import signal

    def hold_three(gate):
        with gate.held():
            gate.record(signal.SIGINT, None)
            gate.stop(signal.SIGTERM, None)  # held: it records and does not raise here
            gate.record(signal.SIGINT, None)

    with merge_mod._signals_raise() as gate:
        with pytest.raises(Stopped) as e:
            hold_three(gate)
        assert e.value.signum == signal.SIGTERM


def test_mineru_starts_with_no_signal_blocked(tmp_path):
    # the gate only holds the stop back in Python: MinerU must still get a SIGTERM of its own
    import signal

    with merge_mod._signals_raise() as gate, gate.held():
        out = subprocess.run(
            [
                sys.executable,
                "-c",
                "import signal; print(sorted(int(s) for s in signal.pthread_sigmask(signal.SIG_BLOCK, [])))",
            ],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    blocked = json.loads(out)
    assert int(signal.SIGTERM) not in blocked and int(signal.SIGHUP) not in blocked


def test_off_the_main_thread_the_gate_holds_nothing():
    import threading

    seen = {}

    def run():
        with merge_mod._signals_raise() as gate, gate.held():
            seen["armed"] = gate.armed

    t = threading.Thread(target=run)
    t.start()
    t.join()
    assert seen == {"armed": False}


def test_a_second_ctrl_c_does_not_cut_the_kill_of_mineru_short(tmp_path, monkeypatch):
    import signal

    killed = {}

    class Proc:
        pid = 4646

        def wait(self, timeout=None):
            if "first" not in killed:
                killed["first"] = True
                raise KeyboardInterrupt
            return -9

    def getpgid(pid):
        os.kill(os.getpid(), signal.SIGINT)  # the second Ctrl-C, inside the kill, before killpg
        return pid

    monkeypatch.setattr(merge_mod, "require_supported_mineru", lambda *a, **k: None)
    monkeypatch.setattr(merge_mod.subprocess, "Popen", lambda *a, **k: Proc())
    monkeypatch.setattr(merge_mod.os, "getpgid", getpgid)
    monkeypatch.setattr(merge_mod.os, "killpg", lambda pg, s: killed.setdefault("pg", pg))
    with pytest.raises(KeyboardInterrupt):
        _pass(tmp_path, "mineru", _pdf(tmp_path / "a.pdf"))
    assert killed["pg"] == 4646


def test_a_sigterm_during_a_timeout_kill_still_stops_the_run(tmp_path, monkeypatch):
    # the kill is held, not the stop: after the kill, the SIGTERM ends the run, not a PassFailed
    import signal

    killed = {}

    class Proc:
        pid = 4747

        def wait(self, timeout=None):
            if "first" not in killed:
                killed["first"] = True
                raise subprocess.TimeoutExpired("mineru", timeout or 1)
            return -9

    def getpgid(pid):
        os.kill(os.getpid(), signal.SIGTERM)
        return pid

    monkeypatch.setattr(merge_mod, "require_supported_mineru", lambda *a, **k: None)
    monkeypatch.setattr(merge_mod.subprocess, "Popen", lambda *a, **k: Proc())
    monkeypatch.setattr(merge_mod.os, "getpgid", getpgid)
    monkeypatch.setattr(merge_mod.os, "killpg", lambda pg, s: killed.setdefault("pg", pg))
    with pytest.raises(Stopped):
        _pass(tmp_path, "mineru", _pdf(tmp_path / "a.pdf"))
    assert killed["pg"] == 4747


def test_a_stop_during_the_restore_leaves_no_handler_behind(monkeypatch):
    import signal

    before = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGHUP)}
    real = signal.signal
    sent = []

    def restore_with_a_hup(s, h):
        if (
            s == signal.SIGTERM
            and h is not None
            and not sent
            and getattr(h, "__self__", None) is None
        ):
            sent.append(True)
            os.kill(os.getpid(), signal.SIGHUP)  # SIGHUP still has the gate's handler here
        return real(s, h)

    with pytest.raises(Stopped) as e, merge_mod._signals_raise():
        monkeypatch.setattr(merge_mod.signal, "signal", restore_with_a_hup)
    assert e.value.signum == signal.SIGHUP and sent
    assert {s: signal.getsignal(s) for s in before} == before


def test_a_terminal_that_is_gone_does_not_hide_the_stop_in_convert_book(tmp_path, monkeypatch):
    import builtins

    from pdf2wiki.convert.merge import convert_book

    def print_eio(*a, **k):
        raise OSError(5, "Input/output error")

    def stopped(*a, **k):  # the SIGHUP came, and the terminal is gone with it
        monkeypatch.setattr(builtins, "print", print_eio)
        raise Stopped(1)

    monkeypatch.setattr(merge_mod, "run_pipeline_chunks", stopped)
    pdf = _book_pdf(tmp_path)
    with pytest.raises(Stopped):
        convert_book(pdf, "b", str(tmp_path / "out"), cfg=_book_cfg(tmp_path, "/bin/true"))
