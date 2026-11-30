# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The watermark scrub must not change text inside a code block (#151)."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from pdf2wiki.convert import merge

# ---------- #151: the watermark scrub ----------


def test_scrub_watermarks_changes_prose_and_never_code():
    wm = {"Licensed to Jane"}
    md = (
        "Text. Licensed to Jane\n\n"
        "```python\nowner = 'Licensed to Jane'\n```\n\n"
        "Licensed to Jane\n\n"
        "````\n```\nLicensed to Jane\n```\n````\n"
    )
    out = merge.scrub_watermarks(md, wm)
    assert "owner = 'Licensed to Jane'" in out  # code kept
    assert "```\nLicensed to Jane\n```" in out  # code in a longer fence kept
    assert out.count("Licensed to Jane") == 2  # the two prose ones went


def test_scrub_watermarks_without_watermarks_returns_the_text():
    md = "```\nx\n```\n"
    assert merge.scrub_watermarks(md, set()) == md
