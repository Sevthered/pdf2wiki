# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A code block that holds its own ``` line must stay one block (#153).

Rendering is judged with the CommonMark reference implementation (cmarkgfm), because the defect
is in how a reader parses the output, not in its text.
"""

import os
import sys

import cmarkgfm
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from pdf2wiki.convert import merge
from pdf2wiki.convert.block import Block
from pdf2wiki.phase5.fences import blocks as fence_blocks
from pdf2wiki.phase5.fences import fence_for
from pdf2wiki.render import render_block

# ---------- #153: fence length ----------


@pytest.mark.parametrize(
    ("body", "fence"),
    [
        ("x = 1", "```"),
        ("a ``` in the middle", "```"),
        ("```", "````"),
        ("   ```python", "````"),
        ("````\n```", "`````"),
        ("    ```", "```"),  # four spaces: code text, never a closer
    ],
)
def test_fence_for_is_longer_than_any_backtick_run_at_a_line_start(body, fence):
    assert fence_for(body) == fence


MD_ABOUT_MD = "Use a fence:\n```python\nprint(1)\n```\nThat is all."


def _code(body):
    return Block.from_dict({"type": "code", "sub_type": "markdown", "code_body": body})


@pytest.mark.parametrize("render", [render_block, merge.render])
def test_a_body_with_its_own_fence_renders_as_one_code_block(render):
    md = render(_code(MD_ABOUT_MD)) + "\n\nAfter the block."
    html = cmarkgfm.github_flavored_markdown_to_html(md)
    assert html.count("<pre") == 1
    assert "That is all." in html.split("</pre>")[0]  # still inside the code block
    assert "<p>After the block.</p>" in html
    (blk,) = list(fence_blocks(md))  # pdf2wiki's own lexer agrees
    assert "That is all." in blk.body


@pytest.mark.parametrize("render", [render_block, merge.render])
def test_an_ordinary_body_keeps_the_three_backtick_fence(render):
    assert render(_code("x = 1")).startswith("```markdown\n")


def test_a_fence_that_code_unescape_restores_widens_the_block():
    # MinerU escaped the backticks; render keeps three, and phase 5 restores the real ``` lines
    from pdf2wiki.phase5 import code_unescape

    esc = "Use a fence:\n\\`\\`\\`python\nprint(1)\n\\`\\`\\`\nThat is all."
    md = merge.render(_code(esc)) + "\n\nAfter the block."
    fixed, _ = code_unescape.unescape(md)
    (blk,) = list(fence_blocks(fixed))
    assert "That is all." in blk.body and "```python" in blk.body
    html = cmarkgfm.github_flavored_markdown_to_html(fixed)
    assert html.count("<pre") == 1 and "<p>After the block.</p>" in html


def test_a_body_that_only_starts_with_a_fence_is_wrapped():
    body = "```python\nprint(1)\n```\nThat is all.\n```"
    md = merge.render(_code(body)) + "\n\nAfter."
    html = cmarkgfm.github_flavored_markdown_to_html(md)
    assert html.count("<pre") == 1 and "That is all." in html.split("</pre>")[0]
    assert "<p>After.</p>" in html


def test_a_body_that_mineru_fenced_whole_is_kept_as_it_is():
    body = "```python\nprint(1)\n```"
    assert merge.render(_code(body)) == body


def test_importing_the_converter_does_not_load_the_phase5_steps():
    import subprocess

    code = (
        "import sys; sys.path.insert(0, 'src'); import pdf2wiki.convert.merge, pdf2wiki.render; "
        "print('pdf2wiki.phase5.lang_retag' in sys.modules)"
    )
    root = os.path.join(os.path.dirname(__file__), "..")
    # a fixed argv: the running interpreter and a constant script
    out = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], cwd=root, capture_output=True, text=True, check=False
    )
    assert out.stdout.strip() == "False", out.stderr
