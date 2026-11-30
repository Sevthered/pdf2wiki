# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The code and the tests refer only to things that a contributor can read (#158).

Comments once pointed to pages in the maintainer's private notes, such as `decision-<name>` or
`bug-<name>`, and to private `research/` files and work sessions. A contributor cannot open them.
A comment gives the reason itself, or it points to a public ADR, a doc page or an issue.
"""

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent

# the shapes of the private note names. `bug-report` (the GitHub issue template) is public.
PRIVATE = re.compile(
    r"\b(?:decision|bug|improvement|oq|concept|todo|progress)-(?!report\b)[a-z0-9][a-z0-9-]{5,}"
    r"|\bresearch/20\d\d-"
    r"|\bsession[- ]\d{2}\b"
)


def _hits():
    me = pathlib.Path(__file__).resolve()
    for folder in ("src", "tests"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            if path.resolve() == me:
                continue
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if PRIVATE.search(line):
                    yield f"{path.relative_to(ROOT)}:{n}: {line.strip()}"


def test_no_reference_to_a_private_note():
    assert list(_hits()) == []


def test_the_pattern_finds_the_shapes_it_is_for():
    for text in (
        "see bug-pdf2wiki-remote-relative-outdir",
        "decision-pdf2wiki-cloud-dual-merge",
        "research/2026-07-23-cloud-dual-merge-architecture",
        "(session 77)",
    ):
        assert PRIVATE.search(text), text
    for text in ("bug-report template", "decisions/0005", "a bug in session handling"):
        assert not PRIVATE.search(text), text
