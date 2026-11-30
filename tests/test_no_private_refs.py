# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The code, the tests and the docs refer only to things that a contributor can read (#158).

Comments once pointed to pages in the maintainer's private notes, with names such as
`decision-<name>` or `bug-<name>`, and to private `research/` files and work sessions. A contributor
cannot open them. A comment gives the reason itself, or it points to a public ADR, a doc page or an
issue.

In a Python file, only the comments and the triple-quoted strings (docstrings) are checked, so an
ordinary identifier or string such as `"progress-bar-style"` can never fail the test. A Markdown
file is checked whole.
"""

import io
import pathlib
import re
import tokenize

ROOT = pathlib.Path(__file__).resolve().parent.parent

# The shapes of the private note names. `bug-report` (the GitHub issue template) is public.
PRIVATE = re.compile(
    r"\b(?:decision|bug|improvement|oq|concept|todo|progress)-(?!report\b)[a-z0-9][a-z0-9-]{2,}"
    r"|\bresearch/20\d\d-"
    r"|\bsession[- ]\d{2,}\b",
    re.IGNORECASE,
)

PY_FOLDERS = ("src", "tests", "plugin")
MD_GLOBS = ("CHANGELOG.md", "README.md", "CONTRIBUTING.md", "docs/**/*.md", "plugin/**/*.md")


def _prose_of_python(text: str) -> list[tuple[int, str]]:
    """(line, text) of each comment and each triple-quoted string in Python source."""
    out = []
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type == tokenize.COMMENT:
            out.append((tok.start[0], tok.string))
        elif tok.type == tokenize.STRING and tok.string.lstrip("rbuRBU")[:3] in ('"""', "'''"):
            for i, line in enumerate(tok.string.splitlines()):
                out.append((tok.start[0] + i, line))
    return out


def _hits():
    me = pathlib.Path(__file__).resolve()
    for folder in PY_FOLDERS:
        for path in sorted((ROOT / folder).rglob("*.py")):
            if path.resolve() == me:
                continue
            for n, line in _prose_of_python(path.read_text(encoding="utf-8")):
                if PRIVATE.search(line):
                    yield f"{path.relative_to(ROOT)}:{n}: {line.strip()}"
    for pattern in MD_GLOBS:
        for path in sorted(ROOT.glob(pattern)):
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if PRIVATE.search(line):
                    yield f"{path.relative_to(ROOT)}:{n}: {line.strip()}"


def test_no_reference_to_a_private_note():
    assert list(_hits()) == []


def test_the_pattern_finds_the_shapes_it_is_for():
    # made-up names with the shape of the private ones
    for text in (
        "see bug-some-example-note",
        "Decision-example-name",
        "oq-ssh",
        "research/2026-01-01-example",
        "(session 77)",
        "measured in Session 104",
    ):
        assert PRIVATE.search(text), text
    for text in ("bug-report template", "decisions/0005", "a bug in session handling"):
        assert not PRIVATE.search(text), text


def test_only_comments_and_docstrings_of_python_are_read():
    src = 'flag = "progress-bar-style"  # see bug-some-example-note\n"""bug-other-note"""\n'
    lines = [t for _, t in _prose_of_python(src)]
    assert any("bug-some-example-note" in t for t in lines)
    assert any("bug-other-note" in t for t in lines)
    assert not any("progress-bar-style" in t for t in lines)
