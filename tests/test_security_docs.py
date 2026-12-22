# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The security documents named a function that was gone and an old version. These tests check what a machine can check. A person must still check that the text is true."""

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CASE = (ROOT / "docs" / "security" / "assurance-case.md").read_text(encoding="utf-8")
POLICY = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
# `config.py` `PROJECT_KEYS`, `_RANGES`: a file, and the names after it
CITED = re.compile(r"`([\w/]+\.py)`((?:[\s,]+`\w+`)+)")


def _cited():
    for file, names in CITED.findall(CASE):
        for name in re.findall(r"`(\w+)`", names):
            yield file, name


def test_each_name_in_the_assurance_case_is_defined_in_its_file():
    cited = set(_cited())
    assert len(cited) > 25  # the pattern still finds them
    for file, name in sorted(cited):
        source = (ROOT / "src" / "pdf2wiki" / file).read_text(encoding="utf-8")
        assert re.search(rf"^\s*(?:def|class) {name}\b|^{name}\b.*=", source, re.M), (file, name)


def test_each_boundary_has_a_section():
    table = re.findall(r"^\| (B\d) \|", CASE, re.M)
    assert table == re.findall(r"^### (B\d) ", CASE, re.M) and len(table) == 7


def test_each_file_in_the_assurance_case_exists():
    for path in re.findall(r"`((?:tests|scripts)/[\w./-]+)`", CASE):
        assert (ROOT / path).exists(), path
    for target in re.findall(r"\]\((\.\.[^)#]+)", CASE):
        assert (ROOT / "docs" / "security" / target).exists(), target


def test_the_policy_names_no_version_that_becomes_old():
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    table = POLICY.split("## Supported versions")[1].split("\n## ")[0]
    assert not re.search(r"\b0\.\d+", table), (
        f"now {version}: name the latest release, not a number"
    )


def test_the_policy_and_the_insights_claim_the_same_baseline_level():
    insights = (ROOT / "security-insights.yml").read_text(encoding="utf-8")
    (claimed,) = set(re.findall(r"OSPS Baseline Level (\d)", insights))
    assert set(re.findall(r"OSPS Baseline Level (\d)", POLICY)) == {claimed}


def test_the_policy_lists_each_secret_of_the_workflows():
    used = set()
    for path in (ROOT / ".github" / "workflows").glob("*.yml"):
        used |= set(re.findall(r"secrets\.(\w+)", path.read_text(encoding="utf-8")))
    assert used and all(f"`{name}`" in POLICY for name in used), used
