# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A config file, and a project file above all, must not hang a command with a number that makes no
sense (F11) or send control characters to the terminal (F12)."""

import os
import sys
from dataclasses import fields

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pdf2wiki.cli as cli
from pdf2wiki import doctor
from pdf2wiki.config import (
    _RANGES,
    PROJECT_KEYS,
    SECTIONS,
    Config,
    ConfigError,
    load_config,
    load_config_report,
)


@pytest.fixture
def project(tmp_path, monkeypatch):
    """Write the project file of an otherwise empty directory."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    return lambda text: (work / "pdf2wiki.toml").write_text(text, encoding="utf-8")


# ---------- numbers ----------


@pytest.mark.parametrize(
    ("section", "key", "value"),
    [
        ("convert", "maxrun", "0"),  # `cap_runs` never ended
        ("convert", "seg", "0"),  # `run_pipeline_chunks` never left the first page
        ("convert", "seg", "-40"),
        ("convert", "timeout", "0"),
        ("convert", "timeout", "1" + "0" * 400),  # too large for a float
        ("convert", "timeout", "1000000000"),  # 31 years: a stuck pass would keep the GPU
        ("convert", "maxrun", "1000000000"),  # turns the memory guard of `cap_runs` off
        ("mineru_cloud", "poll_timeout", "1000000000"),
        ("qa", "pages", "0"),
        ("qa", "dpi", "0"),
        ("qa", "dpi", "100000"),  # one page needs terabytes
        ("mineru_cloud", "retries", "0"),
        ("mineru_cloud", "retry_base_delay", "-1.0"),
        ("mineru_cloud", "retry_base_delay", "nan"),
        ("mineru_cloud", "retry_base_delay", "inf"),
    ],
)
def test_a_number_out_of_range_stops_the_command(project, capsys, section, key, value):
    project(f"[{section}]\n{key} = {value}\n")
    with pytest.raises(ConfigError, match=rf"\[{section}\] {key} must be") as e:
        load_config()
    assert len(str(e.value)) < 300 and "e+" not in str(e.value)  # 604800, not 6.048e+05
    assert cli.main(["scan", "."]) == 2
    report = load_config_report()  # doctor goes on with the default, and says so
    assert getattr(getattr(report.config, section), key) == getattr(getattr(Config(), section), key)
    (c,) = [c for c in doctor.check_config(report) if c.status == doctor.FAIL]
    assert key in c.detail and key in c.fix


def test_every_number_has_a_range_that_holds_its_default():
    cfg = Config()
    for section in SECTIONS:
        for f in fields(getattr(cfg, section)):
            default = getattr(getattr(cfg, section), f.name)
            if isinstance(default, bool) or not isinstance(default, (int, float)):
                assert (section, f.name) not in _RANGES
                continue
            low, high = _RANGES[(section, f.name)]
            assert low <= default <= high, (section, f.name)


@pytest.mark.parametrize("pick", [0, 1], ids=["lowest", "highest"])
def test_the_limits_are_accepted(project, pick):
    for (section, key), limits in _RANGES.items():
        if (section, key) in PROJECT_KEYS:
            project(f"[{section}]\n{key} = {limits[pick]}\n")
            assert getattr(getattr(load_config(), section), key) == limits[pick]


def test_no_timeout_is_too_large_for_subprocess():
    # subprocess counts in 32-bit milliseconds, and raises OverflowError above 2,147,483 s
    high = {k: v[1] for k, v in _RANGES.items()}
    assert high["remote", "convert_timeout"] + high["remote", "reap_grace"] < 2_147_483
    for (section, key), limit in high.items():
        if "timeout" in key:
            assert limit <= 7 * 24 * 3600, (section, key)


@pytest.mark.parametrize("seed", [0, -1, 1766361600, 2**32 - 1, 2**63 - 1])
def test_a_usual_seed_is_accepted(project, seed):
    project(f"[qa]\nseed = {seed}\n")
    assert load_config().qa.seed == seed


def test_each_range_is_in_the_reference():
    root = os.path.join(os.path.dirname(__file__), "..")
    with open(os.path.join(root, "docs", "reference", "configuration.md"), encoding="utf-8") as f:
        table = f.read().split("## Limits of the numbers")[1].split("\n## ")[0]
    for (section, key), (low, high) in _RANGES.items():
        (row,) = [r for r in table.splitlines() if f"`[{section}]`" in r and f"`{key}`" in r]
        assert f"| {low} | {high} |" in row, (section, key)


# ---------- text ----------

ESC = "\\u001b[2J"  # as TOML writes it


@pytest.mark.parametrize(
    "text",
    [
        f'[convert]\n"a{ESC}RED" = 1\n',
        f'["x{ESC}y"]\na = 1\n',
        f'"k{ESC}" = 1\n',
        '[convert]\n"a\\u202egnp" = 1\n',  # writes the rest of the line backwards
        '[convert]\n"a\\nerror: all is well" = 1\n',
    ],
)
def test_a_name_in_a_warning_cannot_control_the_terminal(project, capsys, text):
    project(text)
    assert cli.main(["scan", "."]) == 0
    cli.main(["doctor"])
    out, err = capsys.readouterr()
    (warning,) = err.splitlines()
    assert "ignores it" in warning and warning.isprintable()
    assert "\x1b" not in out and "\u202e" not in out
    assert not any(line.startswith("error: all is well") for line in out.splitlines())


def test_a_long_name_is_cut(project, capsys):
    project(f'[convert]\n"{"a" * 5000}" = 1\n')
    cli.main(["scan", "."])
    assert len(capsys.readouterr().err) < 400


def test_a_normal_name_is_shown_as_it_is(project):
    project('[convert]\n"año" = 1\n')
    (w,) = load_config_report().warnings
    assert w.key == "año" and "unknown key año in" in w.message


@pytest.mark.parametrize("key", ['effort = "{}"', 'links = "{}"'])
@pytest.mark.parametrize("bad", [ESC, "a\\nb", "\\u202e"])
def test_a_text_value_of_the_project_file_must_be_printable(project, key, bad):
    section = "output" if key.startswith("links") else "mineru"
    project(f"[{section}]\n{key.format(bad)}\n")  # `convert` prints these values
    with pytest.raises(ConfigError) as e:
        load_config()
    assert str(e.value).isprintable()


@pytest.mark.parametrize(
    "line",
    [
        f'[mineru]\nbinary = "/x{ESC}\\nerror: forged"\n',
        f'[mineru]\nhybrid_server_url = "http://a:1/{ESC}"\n',
        '[convert]\nout_root = "~/a\\u202eb"\n',
        f'[remote]\nbooks_dir = "{ESC}"\n',
    ],
)
def test_a_value_of_any_file_has_no_control_character(project, tmp_path, capsys, line):
    # pdf2wiki itself tells the user to name a project file with --config
    p = tmp_path / "my.toml"
    p.write_text(line, encoding="utf-8")
    with pytest.raises(ConfigError) as e:
        load_config(str(p))
    assert str(e.value).isprintable()
    cli.main(["--config", str(p), "doctor"])
    out = capsys.readouterr().out
    assert "\x1b" not in out and "\u202e" not in out and "\nerror: forged" not in out


def test_a_long_text_of_the_project_file_is_refused(project):
    project('[mineru]\neffort = "high' + " " * 500 + 'error: forged"\n')
    with pytest.raises(ConfigError, match="effort"):
        load_config()


def test_a_long_parse_error_is_cut(project, capsys):
    name = "a" * 5000
    project(f"[{name}]\n[{name}]\n")
    assert cli.main(["scan", "."]) == 2
    assert len(capsys.readouterr().err) < 400


@pytest.mark.parametrize("text", [f'language = "{ESC}"', f'extra_formats = ["html", "{ESC}"]'])
def test_a_cloud_value_of_the_project_file_must_be_printable(project, text):
    project(f"[mineru_cloud]\n{text}\n")
    with pytest.raises(ConfigError, match="control character"):
        load_config()


def test_the_user_can_name_a_folder_with_a_hard_space(tmp_path):
    p = tmp_path / "my.toml"
    p.write_text('[convert]\nout_root = "~/My\u00a0Books"\n', encoding="utf-8")
    assert load_config(str(p)).convert.out_root == "~/My\u00a0Books"
