# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""An unknown config key or section must give a warning, not silence (#152)."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pdf2wiki.cli as cli
from pdf2wiki import doctor
from pdf2wiki.config import load_config_report

# ---------- #152: unknown config keys and sections ----------


def _toml(tmp_path, text):
    p = tmp_path / "c.toml"
    p.write_text(text, encoding="utf-8")
    return str(p)


def test_an_unknown_key_is_a_warning_with_a_suggestion(tmp_path):
    r = load_config_report(_toml(tmp_path, "[convert]\ntimout = 100\n"), strict=True)
    (w,) = r.warnings
    assert w.kind == "unknown" and w.section == "convert" and w.key == "timout"
    assert "timeout" in w.message  # did you mean
    assert r.config.convert.timeout != 100


def test_an_unknown_section_is_a_warning(tmp_path):
    r = load_config_report(_toml(tmp_path, "[convrt]\ntimeout = 100\n"), strict=True)
    (w,) = r.warnings
    assert w.kind == "unknown" and w.section == "convrt" and not w.key
    assert "convert" in w.message


def test_book_tables_are_not_reported(tmp_path):
    text = '[[book]]\npdf = "a.pdf"\nslug = "a"\n'
    assert load_config_report(_toml(tmp_path, text), strict=True).warnings == []


def test_a_known_config_has_no_warning(tmp_path):
    r = load_config_report(_toml(tmp_path, "[convert]\ntimeout = 100\n"), strict=True)
    assert r.warnings == [] and r.config.convert.timeout == 100


def test_the_cli_prints_the_warning_and_still_runs(tmp_path, capsys):
    cfg = _toml(tmp_path, "[convert]\ntimout = 100\n")
    assert cli.main(["--config", cfg, "scan", str(tmp_path)]) == 0
    err = capsys.readouterr().err
    assert "warning:" in err and "timout" in err


def test_doctor_shows_the_warning(tmp_path):
    report = load_config_report(_toml(tmp_path, "[convert]\ntimout = 100\n"))
    warns = [c for c in doctor.check_config(report, True) if c.status == doctor.WARN]
    assert len(warns) == 1 and "timout" in warns[0].detail
