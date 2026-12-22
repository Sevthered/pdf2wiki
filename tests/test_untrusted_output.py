# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Gaps that the review of the assurance case found: a saved password that went to a host of the
server's choice, and text from a remote host, a result ZIP or a books file that reached the terminal
with its control characters."""

import http.server
import io
import json
import os
import subprocess
import sys
import threading
import zipfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pdf2wiki.cli as cli
from pdf2wiki import doctor, executor
from pdf2wiki.convert import cloud
from pdf2wiki.executor import ExecutionError, SSHExecutor
from pdf2wiki.plaintext import plain_lines

ESC = "\x1b[2J"


def test_plain_lines_keeps_the_layout_and_escapes_the_rest():
    text = "a\tb\nué – 文\r\n10%\r20%\n"
    assert plain_lines(text) == "a\tb\nué – 文\n10%\n20%\n"
    bad = f"x{ESC}y\x07\x9b31m\u202ez\u2066\x00"
    out = plain_lines(bad)
    assert out == "x\\u001b[2Jy\\u0007\\u009b31m\\u202ez\\u2066\\u0000"


# ---------- .netrc ----------


def test_no_request_carries_a_password_of_the_netrc_file(tmp_path, monkeypatch):
    seen = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def _any(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            seen.append((self.command, self.headers.get("Authorization")))
            body = b'{"code": 0, "data": {}}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_PUT = do_POST = _any

        def log_message(self, *a):
            pass

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, args=(0.01,), daemon=True).start()
    netrc = tmp_path / ".netrc"
    netrc.write_text("machine 127.0.0.1 login me password HUNTER2\n")
    netrc.chmod(0o600)
    monkeypatch.setenv("NETRC", str(netrc))
    monkeypatch.setenv("NO_PROXY", "*")
    monkeypatch.setattr(cloud, "_require_https", lambda u, what: u)
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"x")
    url = f"http://127.0.0.1:{httpd.server_port}"
    try:
        cloud._put_file(f"{url}/up", str(pdf))
        cloud._fetch("GET", f"{url}/r.zip", "download", limit=1000, timeout=5)
        cloud._api(f"{url}/api", "TOKEN")
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert seen == [("PUT", None), ("GET", None), ("GET", "Bearer TOKEN")]


# ---------- the terminal ----------


@pytest.mark.parametrize("name", ["x_content_list.json", "full.md"])
def test_the_name_of_a_zip_member_cannot_control_the_terminal(tmp_path, monkeypatch, name):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(f"{ESC}dir/{name}", b"\xff{")
    dest = tmp_path / "pass"
    cloud._safe_extract(buf.getvalue(), str(dest))
    if name == "full.md":
        import pymupdf

        from pdf2wiki.config import Config

        pdf = tmp_path / "a.pdf"
        with pymupdf.open() as d:
            d.new_page()
            d.save(pdf)
        monkeypatch.setattr(cloud, "_run_cloud_pass", lambda *a, **k: str(dest))
        cfg = Config()
        cfg.mineru_cloud.token = "t"
        ok, message = cloud.convert_book_cloud(str(pdf), "x", str(tmp_path / "out"), cfg=cfg)
        assert ok is False
    else:
        with pytest.raises(cloud.CloudError) as e:
            cloud._load_cloud_content_list(str(dest))
        message = str(e.value)
    assert "\x1b" not in message and name in message and str(dest) in message


def _remote(monkeypatch, module, stdout="", stderr="", returncode=0):
    def run(cmd, **kw):
        return subprocess.CompletedProcess(cmd, returncode, stdout, stderr)

    monkeypatch.setattr(module.subprocess, "run", run)


def test_the_log_of_a_remote_host_cannot_control_the_terminal(monkeypatch):
    _remote(monkeypatch, executor, stdout=f"line 1{ESC}\nEXIT=0\n")
    ok, log = SSHExecutor("box", "/b", "~/w").convert("a.pdf", "x", "out")
    assert ok is True and "\x1b" not in log and log.startswith("line 1\\u001b[2J\nEXIT")


def test_an_error_of_ssh_cannot_control_the_terminal(monkeypatch):
    _remote(monkeypatch, executor, stderr=f"banner{ESC}", returncode=255)
    with pytest.raises(ExecutionError) as e:
        SSHExecutor("box", "/b", "~/w").check()
    assert "\x1b" not in str(e.value)


def test_doctor_shows_the_text_of_a_program_without_control_characters(monkeypatch):
    _remote(monkeypatch, doctor, stdout=f"9.9{ESC}", stderr=ESC)
    _, out, err = doctor._run(["ssh"], 5)
    assert "\x1b" not in out + err


def test_bytes_that_are_not_text_do_not_end_the_command():
    code = "import sys; sys.stdout.buffer.write(b'a\\xffb')"
    r = SSHExecutor("box", "/b", "~/w")._run([sys.executable, "-c", code])
    assert r.stdout == "a\ufffdb"
    assert doctor._run([sys.executable, "-c", code], 20)[1] == "a\ufffdb"


@pytest.mark.parametrize("pdf", ['"\\u001b[2Jx.pdf"', '"a\\nerror: forged"', "7"])
def test_a_books_file_with_a_bad_pdf_path_is_refused(tmp_path, capsys, monkeypatch, pdf):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "books.toml").write_text(f'[[book]]\npdf = {pdf}\nslug = "a"\n')
    assert cli.main(["batch", "books.toml", "--stage", str(tmp_path / "stage")]) == 2
    err = capsys.readouterr().err
    assert "pdf" in err and "\x1b" not in err and "\nerror: forged" not in err
    assert not (tmp_path / "stage").exists()


# ---------- all prints of a command ----------


def test_a_command_prints_the_text_of_a_book_without_control_characters(tmp_path, capsys):
    md = tmp_path / "a.md"
    md.write_text(f"# One {ESC}\u202e\n\ntext\n\n# Two\n\ntext\n", encoding="utf-8")
    (tmp_path / "book.json").write_text('{"title": "T", "sources": {"title": "\\u001b[2Jsrc"}}')
    assert cli.main(["phase5", str(md), "--book", "x"]) == 0
    blocks = [{"type": "code", "_code_flag": "x", "abs_page": 1, "code_body": ESC, "sub_type": ESC}]
    (tmp_path / "blocks.json").write_text(json.dumps(blocks))
    cli.main(["qa", "flags", str(tmp_path / "blocks.json")])
    cli.main(["qa", "flags", str(tmp_path / f"no{ESC}file")])  # and stderr
    out, err = capsys.readouterr()
    assert "One" in out and "\x1b" not in out + err and "\u202e" not in out + err
    assert "no\\u001b[2Jfile" in err


def test_the_output_of_a_command_keeps_other_characters(tmp_path, capsys):
    md = tmp_path / "a.md"
    md.write_text("# Año – 文 π\n\ntext\n\n# Two\n\ntext\n", encoding="utf-8")
    cli.main(["phase5", str(md), "--book", "x"])
    assert "Año – 文 π" in capsys.readouterr().out


def test_json_output_stays_valid(tmp_path, capsys):
    (tmp_path / "01-a.md").write_text(
        "---\nbook: x\nchapter: 1\n---\n# A\n\n```a\x7fb\nx = 1\n```\n", encoding="utf-8"
    )
    assert cli.main(["listings", str(tmp_path), "--json"]) == 0
    out = capsys.readouterr().out
    assert "\x7f" not in out
    assert "a\x7fb" in json.dumps(json.loads(out), ensure_ascii=False)


# ---------- images of a remote book ----------

LOCALE = "bash: warning: setlocale: LC_ALL: cannot change locale (en_US.UTF-8)"
GONE = "No such file or directory"


def _scp(monkeypatch, error="", names=()):
    """A stand-in for scp: it copies `names` as the images, and then prints `error`."""

    def run(cmd, **kw):
        source, target = cmd[-2:]
        if target.endswith(".md"):
            with open(target, "w") as f:
                f.write("# x")
        elif source.endswith("/images"):
            into = os.path.join(target, "images") if os.path.isdir(target) else target  # as scp -r
            for name in names:
                os.makedirs(into, exist_ok=True)
                with open(os.path.join(into, name), "w") as f:
                    f.write("jpeg")
            return subprocess.CompletedProcess(cmd, int(bool(error)), "", error)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(executor.subprocess, "run", run)


@pytest.mark.parametrize(
    ("out_root", "error", "ok"),
    [
        ("out", f"scp: out/x/images: {GONE}", True),  # a book with no figure
        ("out", f"scp: images: {GONE}", True),
        ("~/images/out", f"scp: images/out/x/images: {GONE}", True),
        ("/data/page-images/o", f"scp: /data/page-images/o/x/images: {GONE}", True),
        ("out", f"{LOCALE}\nscp: out/x/images: {GONE}", True),
        ("out", f"scp: /home/u/out/x/images/a.jpg: {GONE}", False),
        ("out", f'scp: download "/home/u/out/x/images/a b.jpg": {GONE}', False),
        ("out", f"{LOCALE}\nscp: out/x/images/a.jpg: {GONE}", False),
        ("out", "scp: out/x/images/a.jpg: Permission denied", False),
        ("out", "Connection closed", False),
    ],
)
def test_only_a_lost_image_fails_the_book(tmp_path, monkeypatch, capsys, out_root, error, ok):
    _scp(monkeypatch, error)
    assert SSHExecutor("box", "/b", "~/w").fetch("x", out_root, str(tmp_path / "x")) is ok
    assert ok or error.splitlines()[-1] in capsys.readouterr().err  # says why


def test_a_new_run_after_a_lost_image_gets_a_clean_folder(tmp_path, monkeypatch):
    ex, book = SSHExecutor("box", "/b", "~/w"), tmp_path / "x"
    _scp(monkeypatch, f"scp: out/x/images/b.jpg: {GONE}", names=["a.jpg"])
    assert ex.fetch("x", "out", str(book)) is False
    _scp(monkeypatch, names=["a.jpg", "b.jpg"])
    assert ex.fetch("x", "out", str(book)) is True
    assert sorted(p.name for p in book.rglob("*") if p.is_file()) == ["a.jpg", "b.jpg", "x.md"]
    assert sorted(p.name for p in (book / "images").iterdir()) == ["a.jpg", "b.jpg"]
    _scp(monkeypatch, names=["c.jpg"])  # the book changed: no image of the old one stays
    assert ex.fetch("x", "out", str(book)) is True
    assert [p.name for p in (book / "images").iterdir()] == ["c.jpg"]


@pytest.mark.parametrize("host", ["box\u009b31m", "box\u202e", "bo\x1bx"])
def test_a_host_name_with_a_control_character_is_refused(host):
    with pytest.raises(executor.InvalidHostError):
        SSHExecutor(host, "/b", "~/w")
