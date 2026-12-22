# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The DCO check must see every commit. The text of a commit, its author email too, is what the
author wants it to be, so nothing in it can exempt the commit."""

import os
import subprocess
from pathlib import Path

import pytest
import yaml

WORKFLOW = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "dco.yml"
SIGNED = "work\n\nSigned-off-by: A Person <a@example.org>"
DEPENDABOT = "49699333+dependabot[bot]@users.noreply.github.com"


@pytest.fixture
def repo(tmp_path):
    """A repository with one base commit. Returns a function that adds a commit, and one that runs
    the step of the workflow over all commits after the base."""
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_COMMITTER_NAME": "c",
        "GIT_COMMITTER_EMAIL": "c@example.org",
        "GIT_AUTHOR_NAME": "a",
    }

    def git(*args, email="a@example.org"):
        return subprocess.run(  # noqa: S603
            ["git", *args],  # noqa: S607
            cwd=tmp_path,
            env={**env, "GIT_AUTHOR_EMAIL": email},
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    def commit(message, email="a@example.org"):
        git("commit", "-q", "--allow-empty", "-m", message, email=email)

    git("init", "-q", "-b", "main")
    commit("base, not signed off")
    base = git("rev-parse", "HEAD")

    def check(base_sha=base):
        (job,) = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"].values()
        (step,) = [s for s in job["steps"] if "run" in s]
        return subprocess.run(  # noqa: S603 - the step of our own workflow, as GitHub runs it
            ["/bin/bash", "-e", "-c", step["run"]],
            cwd=tmp_path,
            env={**env, "BASE_SHA": base_sha, "HEAD_SHA": git("rev-parse", "HEAD")},
            capture_output=True,
            text=True,
        )

    return commit, check


def test_signed_commits_pass(repo):
    commit, check = repo
    commit(SIGNED)
    commit(SIGNED, email=DEPENDABOT)  # Dependabot signs its commits off
    r = check()
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.parametrize("email", ["a@example.org", "x[bot]@example.org", DEPENDABOT])
def test_an_unsigned_commit_fails_with_any_author(repo, email):
    commit, check = repo
    commit("no sign-off", email=email)
    commit(SIGNED)
    r = check()
    assert r.returncode == 1 and "missing a Signed-off-by" in r.stdout


@pytest.mark.parametrize(
    "message",
    [
        "Revert it\n\nThe old commit said:\n\nSigned-off-by: B <b@example.org>\n\nIt was wrong.",
        "work\n\nSigned-off-by: no address",
    ],
)
def test_a_sign_off_that_is_no_trailer_does_not_count(repo, message):
    commit, check = repo
    commit(message)
    assert check().returncode == 1


def test_a_sign_off_among_other_trailers_counts(repo):
    commit, check = repo
    commit(f"{SIGNED}\nReviewed-by: B <b@example.org>")
    assert check().returncode == 0


def test_the_check_fails_when_it_cannot_list_the_commits(repo):
    commit, check = repo
    commit("no sign-off")
    assert check(base_sha="0" * 40).returncode != 0
