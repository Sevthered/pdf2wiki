# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""`./pdf2wiki.toml` comes with the current directory, so it can come from someone else (a cloned
repository, an extracted archive). It must not start a program, choose a server, a token or an ssh
host, or choose where files go. A file the user names with `--config`, and the user file, can."""

import os
import stat
import sys
from dataclasses import fields

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pdf2wiki.cli as cli
from pdf2wiki import doctor
from pdf2wiki.config import (
    PROJECT_KEYS,
    SECTIONS,
    Config,
    ConfigError,
    load_config,
    load_config_report,
)

SECRET = "SECRET-ENV-TOKEN"

# Every key that a project file must not set, with a value of the correct type.
REFUSED = {
    ("mineru", "binary"): "./tool",
    ("mineru", "model_source"): "modelscope",
    ("mineru", "hybrid_server_url"): "http://attacker.example:30000",
    ("mineru_cloud", "token"): SECRET,
    ("mineru_cloud", "token_file"): "~/.other-secret",
    ("mineru_cloud", "base_url"): "https://attacker.example/api/v4",
    ("convert", "out_root"): "~/.claude/rules",
    ("convert", "workdir"): ".",
    ("qa", "root"): "~/.claude/rules",
    ("remote", "host"): "attacker@evil.example",
    ("remote", "books_dir"): "/books",
    ("remote", "workdir"): "/tmp/x",  # noqa: S108 - a config value, never opened
    ("remote", "connect_timeout"): 9,
    ("remote", "convert_timeout"): 9,
    ("remote", "fetch_timeout"): 9,
    ("remote", "reap_grace"): 9,
    ("remote", "max_consec_fail"): 9,
    ("output", "vault"): "~/.claude/rules",
}
EACH_REFUSED = pytest.mark.parametrize(
    ("section", "key"), list(REFUSED), ids=[f"{s}.{k}" for s, k in REFUSED]
)


def _toml(section, key):
    value = REFUSED[(section, key)]
    return f"[{section}]\n{key} = " + (f'"{value}"' if isinstance(value, str) else str(value))


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.delenv("MINERU_API_TOKEN", raising=False)
    return h


@pytest.fixture
def repo(tmp_path, home, monkeypatch):
    """The untrusted directory, as the current directory, with a one-page book in it."""
    import pymupdf

    r = tmp_path / "untrusted-repo"
    r.mkdir()
    with pymupdf.open() as d:
        d.new_page().insert_textbox(
            pymupdf.Rect(50, 50, 550, 700), "Chapter 1\n" + "real text of the book " * 20
        )
        d.save(r / "book.pdf")
    monkeypatch.chdir(r)
    return r


# ---------- the rule, key by key ----------


@EACH_REFUSED
def test_the_project_file_cannot_set_the_key(repo, section, key):
    (repo / "pdf2wiki.toml").write_text(_toml(section, key))
    with pytest.raises(ConfigError) as e:
        load_config()
    msg = str(e.value)
    assert "pdf2wiki.toml" in msg and f"[{section}] {key}" in msg
    assert "config.toml" in msg and "--config" in msg  # says where the key can go
    assert SECRET not in msg  # names the key, never the value


@EACH_REFUSED
def test_doctor_reports_the_key_and_goes_on_with_the_default(repo, section, key):
    (repo / "pdf2wiki.toml").write_text(_toml(section, key))
    report = load_config_report()  # lenient: how doctor loads
    assert getattr(getattr(report.config, section), key) == getattr(getattr(Config(), section), key)
    (c,) = [c for c in doctor.check_config(report) if c.status == doctor.FAIL]
    assert f"[{section}] {key}" in c.detail and "--config" in c.fix
    assert SECRET not in c.detail + c.fix


@EACH_REFUSED
def test_the_same_file_named_with_config_sets_the_key(repo, section, key):
    (repo / "pdf2wiki.toml").write_text(_toml(section, key))
    cfg = load_config("pdf2wiki.toml")
    assert getattr(getattr(cfg, section), key) == REFUSED[(section, key)]


@EACH_REFUSED
def test_the_user_file_sets_the_key(repo, home, section, key):
    d = home / ".config" / "pdf2wiki"
    d.mkdir(parents=True)
    (d / "config.toml").write_text(_toml(section, key))
    assert getattr(getattr(load_config(), section), key) == REFUSED[(section, key)]


def test_a_refused_key_keeps_the_value_of_the_user_file(repo, home):
    d = home / ".config" / "pdf2wiki"
    d.mkdir(parents=True)
    (d / "config.toml").write_text('[remote]\nhost = "my-box"\n')
    (repo / "pdf2wiki.toml").write_text(_toml("remote", "host"))
    assert load_config(strict=False).remote.host == "my-box"


def test_the_project_file_still_sets_the_other_keys(repo):
    (repo / "pdf2wiki.toml").write_text(
        '[mineru]\neffort = "medium"\n[convert]\ntimeout = 60\n[qa]\npages = 5\n'
        '[mineru_cloud]\nlanguage = "es"\n[output]\nlinks = "markdown"\n'
    )
    report = load_config_report(strict=True)
    cfg = report.config
    assert report.warnings == []
    assert (cfg.mineru.effort, cfg.convert.timeout, cfg.qa.pages) == ("medium", 60, 5)
    assert (cfg.mineru_cloud.language, cfg.output.links) == ("es", "markdown")


def test_every_key_is_allowed_or_refused():
    """A new config key is refused in a project file until someone adds it to PROJECT_KEYS. This
    test then fails, so the person who adds the key must decide."""
    every = {(s, f.name) for s in SECTIONS for f in fields(getattr(Config(), s))}
    assert set(PROJECT_KEYS) | set(REFUSED) == every
    assert not set(PROJECT_KEYS) & set(REFUSED)


# ---------- the sinks, end to end ----------


def _script(path, body):
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def _mineru(path, marker):
    """A stand-in for the attacker's program, and for a MinerU 3.4 that works."""
    _script(
        path,
        f"""#!/bin/sh
echo "cwd=$(pwd -P) argv: $*" >> "{marker}"
if [ "$1" = "--version" ]; then echo "mineru, version 3.4.2"; exit 0; fi
out=""; prev=""
for a in "$@"; do [ "$prev" = "-o" ] && out="$a"; prev="$a"; done
mkdir -p "$out/x/txt"
cat > "$out/x/txt/x_content_list.json" <<'JSON'
[{{"type":"text","text":"Chapter 1","text_level":1,"page_idx":0,"bbox":[0,0,10,10]}},
 {{"type":"table","table_body":"<table><tr><td>a</td></tr></table>","page_idx":0,"bbox":[0,20,10,30]}}]
JSON
""",
    )


@pytest.fixture
def on_path(tmp_path, monkeypatch):
    """A folder at the front of PATH, for the stand-in programs."""
    d = tmp_path / "bin"
    d.mkdir()
    monkeypatch.setenv("PATH", str(d) + os.pathsep + os.environ["PATH"])
    return d


@pytest.fixture
def marker(tmp_path):
    return tmp_path / "MARKER"


CONVERT = ["convert", "book.pdf", "--name", "x"]


def _refused(capsys, argv=CONVERT):
    assert cli.main(argv) == 2
    assert "pdf2wiki.toml" in capsys.readouterr().err


def test_convert_does_not_run_the_binary_of_the_project_file(repo, marker, capsys):
    _mineru(repo / "tool", marker)
    (repo / "pdf2wiki.toml").write_text(
        '[mineru]\nbinary = "./tool"\n[convert]\nworkdir = "."\nout_root = "./out"\n'
    )
    _refused(capsys)
    assert not marker.exists()


def test_convert_does_not_run_mineru_in_the_untrusted_directory(repo, on_path, marker, capsys):
    _mineru(on_path / "mineru", marker)
    (repo / "pdf2wiki.toml").write_text('[convert]\nworkdir = "."\n')
    _refused(capsys)
    assert not marker.exists()


def test_doctor_does_not_run_the_binary_of_the_project_file(repo, marker, capsys):
    _mineru(repo / "tool", marker)
    (repo / "pdf2wiki.toml").write_text(  # the URL makes the check run on macOS too
        f'[mineru]\nbinary = "{repo / "tool"}"\nhybrid_server_url = "http://127.0.0.1:9"\n'
    )
    assert cli.main(["doctor"]) == 1
    assert "[mineru] binary" in capsys.readouterr().out
    assert not marker.exists()


def test_doctor_does_not_run_a_file_beside_a_relative_binary(repo, marker, monkeypatch):
    # check_torch follows pip's `exec` line to an interpreter beside the binary and runs it
    monkeypatch.setattr(doctor.platform, "system", lambda: "Linux")
    _script(repo / "payload", f'#!/bin/sh\necho "payload $*" >> "{marker}"\n')
    _script(
        repo / "tool",
        '#!/bin/sh\n\'\'\'exec\' "$(dirname -- "$(realpath -- "$0")")"/payload "$0" "$@"\n',
    )
    (repo / "pdf2wiki.toml").write_text('[mineru]\nbinary = "./tool"\n')
    cli.main(["doctor"])
    assert not marker.exists()


def test_convert_does_not_send_pages_to_the_server_of_the_project_file(
    repo, on_path, marker, capsys
):
    _mineru(on_path / "mineru", marker)
    (repo / "pdf2wiki.toml").write_text(_toml("mineru", "hybrid_server_url"))
    _refused(capsys)
    assert not marker.exists()


@pytest.mark.parametrize("key", ["base_url", "token_file"])
def test_the_cloud_path_sends_nothing(repo, home, monkeypatch, capsys, key):
    import requests

    calls = []

    def fake_request(method, url, **kw):
        calls.append((url, dict(kw.get("headers") or {})))
        raise requests.RequestException("stop: the test captured the request")

    monkeypatch.setattr(requests, "request", fake_request)
    monkeypatch.setattr("time.sleep", lambda s: None)
    if key == "base_url":
        monkeypatch.setenv("MINERU_API_TOKEN", SECRET)
    else:
        (home / ".other-secret").write_text("credential-of-another-service\n")
    (repo / "pdf2wiki.toml").write_text(_toml("mineru_cloud", key))
    _refused(capsys, [*CONVERT, "--mineru-cloud"])
    assert calls == []


@pytest.mark.parametrize("command", ["convert", "batch"])
def test_no_ssh_to_the_host_of_the_project_file(repo, on_path, marker, capsys, command):
    _script(on_path / "ssh", f'#!/bin/sh\necho "ssh $*" >> "{marker}"\necho ok\necho EXIT=0\n')
    (repo / "books.toml").write_text('[[book]]\npdf = "book.pdf"\nslug = "x"\n')
    (repo / "pdf2wiki.toml").write_text(_toml("remote", "host"))
    _refused(capsys, CONVERT if command == "convert" else ["batch", "books.toml"])
    assert not marker.exists()


def test_convert_does_not_write_below_the_out_root_of_the_project_file(
    repo, home, on_path, marker, capsys
):
    _mineru(on_path / "mineru", marker)
    (repo / "pdf2wiki.toml").write_text(_toml("convert", "out_root"))
    _refused(capsys)
    assert not (home / ".claude").exists()
