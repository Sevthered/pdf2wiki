# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The watermark scrub must not change text inside a code block (#151)."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from pdf2wiki.convert import merge

# ---------- #151: the watermark scrub ----------


def test_scrub_watermarks_changes_prose_and_never_a_code_line_that_only_holds_it():
    wm = {"Licensed to Jane"}
    md = (
        "Text. Licensed to Jane\n\n```python\nowner = 'Licensed to Jane'\n```\n\nLicensed to Jane\n"
    )
    out = merge.scrub_watermarks(md, wm)
    assert "owner = 'Licensed to Jane'" in out  # part of a code line: the code is not changed
    assert out.count("Licensed to Jane") == 1  # the two prose ones went


def test_scrub_watermarks_removes_a_footer_that_minerU_pulled_into_a_listing():
    # a listing across a page break: the DRM footer (with the buyer's name) became a code line
    wm = {"Licensed to Jane Doe <jane@x.com>"}
    md = "```java\nint a = 1;\nLicensed to Jane Doe <jane@x.com>\nint b = 2;\n```\n"
    out = merge.scrub_watermarks(md, wm)
    assert "jane@x.com" not in out
    assert out == "```java\nint a = 1;\nint b = 2;\n```\n"


def test_scrub_watermarks_without_watermarks_returns_the_text():
    md = "```\nx\n```\n"
    assert merge.scrub_watermarks(md, set()) == md
