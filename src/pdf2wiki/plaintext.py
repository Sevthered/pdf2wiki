# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Text from outside, made safe for the terminal."""

import re

# Control characters, line separators and the characters that change the direction of the text. Not
# every character that is not printable: the name of a folder can hold a no-break space.
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]")


def plain_lines(text: str) -> str:
    """`text` with its lines and tabs, and every other control character escaped. A carriage return
    becomes a new line: alone, it writes over the line before it. The escape has the form of JSON, so
    a JSON output stays valid."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return CONTROL.sub(lambda m: m[0] if m[0] in "\n\t" else f"\\u{ord(m[0]):04x}", text)
