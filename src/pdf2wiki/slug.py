# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Validate a book slug or a domain before it becomes part of a path.

A slug names a folder and files under an output root: `<out>/<slug>/<slug>.md`, `<qa-root>/<name>/`,
`<vault>/<domain>/<slug>/`, and the same paths on a remote host. A value such as `../x` or `a/b`
would put the files outside that root. One rule applies at every entry point, so the CLI, the batch
TOML and a library call refuse the same values.
"""

import re

# at most 100 characters: the longest derived name, `<slug>_sample.pdf`, stays far below the
# 255-byte NAME_MAX of common file systems
_SLUG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")


class InvalidSlugError(ValueError):
    """A slug or a domain that is not one safe path segment."""


def check_slug(value: str, what: str) -> str:
    """Return `value` if it is one safe path segment, else raise InvalidSlugError.

    A safe segment starts with an ASCII letter or digit, and holds only ASCII letters, digits, `.`,
    `_` and `-`, at most 100 characters. It cannot hold `..`. `what` names the argument in the
    message, for example `--name` or `slug in books.toml`.
    """
    if not isinstance(value, str) or not _SLUG.fullmatch(value) or ".." in value:
        raise InvalidSlugError(
            f"{what} {value!r} is not a safe name: use ASCII letters, digits, '.', '_' and '-', "
            "start with a letter or a digit, use at most 100 characters, and do not use '..'"
        )
    return value
