# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""PyPI attests what the publish workflow builds. So every input of the build is pinned, the build
starts only from a signed release tag, and a job that holds a secret runs no project code."""

import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
BUILD = "scripts/build-dist"


def _load(name):
    return yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))


def _steps(job):
    return job.get("steps", [])


@pytest.fixture(scope="module")
def project():
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def locked():
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    return {p["name"]: p for p in lock["package"]}


def test_the_lock_file_is_in_the_repository():
    assert "uv.lock" not in (ROOT / ".gitignore").read_text(encoding="utf-8").split()
    assert (ROOT / "uv.lock").exists()


def test_the_lock_has_the_version_of_the_package(project, locked):
    want = project["project"]["version"]
    assert locked["pdf2wiki"]["version"] == want, (
        "after a version bump, run `uv lock` and commit it"
    )


def test_the_lock_has_a_hash_for_every_file_and_uses_only_pypi(locked):
    for name, p in locked.items():
        if name == "pdf2wiki":
            continue
        assert p["source"] == {"registry": "https://pypi.org/simple"}, name
        files = [*p.get("wheels", []), *([p["sdist"]] if "sdist" in p else [])]
        assert files and all(f["hash"].startswith("sha256:") for f in files), name


def test_the_build_backend_is_in_the_lock(project, locked):
    (backend,) = project["build-system"]["requires"]
    name = re.match(r"[\w-]+", backend)[0]
    assert any(re.match(r"[\w-]+", r)[0] == name for r in project["dependency-groups"]["build"])
    assert name in locked


def test_requests_has_no_version_with_a_known_vulnerability(project):
    # CVE-2023-32681, CVE-2024-35195, CVE-2024-47081 and CVE-2026-25645: fixed in 2.33.0
    (spec,) = [d for d in project["project"]["dependencies"] if d.startswith("requests")]
    floor = tuple(int(x) for x in re.search(r">=([\d.]+)", spec)[1].split("."))
    assert floor >= (2, 33)


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_every_action_is_pinned_and_no_checkout_keeps_its_token(path):
    for job in _load(path.name)["jobs"].values():
        for step in _steps(job):
            uses = step.get("uses", "")
            assert not uses or re.search(r"@[0-9a-f]{40}$", uses), uses
            if uses.startswith("actions/checkout@"):
                assert step.get("with", {}).get("persist-credentials") is False, path.name


def test_ci_uses_the_lock():
    ci = _load("ci.yml")
    assert ci["env"]["UV_LOCKED"] == "1"  # each `uv sync` and `uv run` stops on a stale lock


def test_ci_and_publish_build_in_the_same_way():
    # publish.yml runs only for a release, so ci.yml must show that the build works
    for name in ("ci.yml", "publish.yml"):
        runs = [s.get("run", "") for j in _load(name)["jobs"].values() for s in _steps(j)]
        assert BUILD in runs, name
        assert not any("uv build" in r for r in runs), name


def test_the_release_build_uses_no_cache_and_a_fixed_uv():
    (step,) = [
        s for s in _steps(_load("publish.yml")["jobs"]["build"]) if "setup-uv" in s.get("uses", "")
    ]
    assert step["with"]["enable-cache"] is False  # a restored package is not hashed again
    assert re.fullmatch(r"[0-9a-f]{64}", step["with"]["checksum"])
    assert re.fullmatch(r"\d+\.\d+\.\d+", step["with"]["version"])


def test_a_job_with_a_secret_runs_no_project_code():
    for path in WORKFLOWS:
        workflow = _load(path.name)
        # every job gets the `env` and the `permissions` of the workflow
        shared = yaml.safe_dump([workflow.get("env"), workflow.get("permissions")])
        for name, job in workflow["jobs"].items():
            text = shared + yaml.safe_dump(job)
            if "secrets." not in text and "id-token" not in text:
                continue
            code = [
                s["run"]
                for s in _steps(job)
                if re.search(r"\b(uv|pytest|pip)\b|scripts/", s.get("run", ""))
            ]
            assert not code, f"{path.name}: {name}"


def test_the_coverage_report_cannot_replace_a_file_of_the_checkout():
    # the test job writes the artifact, and this job holds a secret
    steps = _steps(_load("ci.yml")["jobs"]["coverage"])
    (download,) = [s for s in steps if "download-artifact" in s["uses"]]
    (upload,) = [s for s in steps if "codecov-action" in s["uses"]]
    assert download["with"]["path"] == "${{ runner.temp }}/coverage"
    assert upload["with"]["files"] == "${{ runner.temp }}/coverage/coverage.xml"


# ---------- the check of the release tag ----------


def _guard(
    tmp_path, *, ref="refs/tags/v0.5.0", kind="tag", verified="true", target="abc", version="0.5.0"
):
    """Run the first step of the build job with a stand-in for `gh`."""
    (step,) = [s for s in _steps(_load("publish.yml")["jobs"]["build"]) if s.get("id") == "tag"]
    gh = tmp_path / "gh"
    gh.write_text(
        f"""#!/bin/sh
case "$*" in
  *git/ref/tags/*) echo "{kind} 111" ;;
  *git/tags/*) echo "{verified} {target}" ;;
esac
"""
    )
    gh.chmod(0o755)
    (tmp_path / "pyproject.toml").write_text(f'[project]\nname = "x"\nversion = "{version}"\n')
    env = {
        "PATH": f"{tmp_path}{os.pathsep}{Path(sys.executable).parent}{os.pathsep}/usr/bin:/bin",
        "GITHUB_REF": ref,
        "GITHUB_SHA": "abc",
        "GITHUB_REPOSITORY": "o/r",
    }
    return subprocess.run(  # noqa: S603 - the step of our own workflow
        ["/bin/bash", "-c", step["run"]], cwd=tmp_path, env=env, capture_output=True, text=True
    )


def test_a_signed_release_tag_is_built(tmp_path):
    r = _guard(tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.parametrize(
    "wrong",
    [
        {"ref": "refs/heads/main"},
        {"ref": "refs/heads/v0.5.0"},
        {"ref": "refs/tags/nightly"},
        {"kind": "commit"},  # a lightweight tag has no signature
        {"verified": "false"},
        {"target": "def"},  # the tag moved after the workflow started
        {"version": "0.4.9"},
    ],
    ids=lambda d: "-".join(d.values()).replace("/", "_"),
)
def test_anything_else_is_refused(tmp_path, wrong):
    r = _guard(tmp_path, **wrong)
    assert r.returncode != 0 and "::error::" in r.stdout
