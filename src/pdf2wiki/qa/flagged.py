# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Per-book flagged-block report: which code blocks the VLM diverged on — the highest-signal QA
sample. Pure read over a converted book's blocks.json (no converter or schema change). The flags are
set during merge in convert/merge.py: `_code_flag` = the two passes diverged and
the PDF text layer confirmed neither (output shows the code read from the page, or the pipeline tokens); `_indent_flag` = tokens agreed but the hybrid
indentation failed a Python ast sanity check; `_hy_code_only` = code that only the VLM read (no
monospace text layer to check it). These are exactly the places worth eyeballing."""

import json
import os
from typing import Any

from ..convert.block import Block


def flagged_report(blocks_path: str, name: str | None = None) -> dict[str, Any]:
    """Summarize the flagged code blocks in one book's blocks.json.

    Returns {name, code_blocks, flagged, diverged, indent_suspect, hybrid_only, blocks} where `blocks` is the
    page-sorted list of flagged entries {page, lang, flag, snippet}; `page` is 1-based for display.
    """
    path = os.path.expanduser(blocks_path)
    with open(path, encoding="utf-8") as f:
        try:
            data = json.load(f)
        except RecursionError as e:  # nested too deep for the parser: bad data, not a pdf2wiki bug
            raise ValueError("not a blocks.json: the JSON is nested too deeply") from e
    if not isinstance(data, list) or not all(isinstance(b, dict) for b in data):
        raise ValueError("not a blocks.json: the file must hold a JSON list of block objects")
    blocks = [Block.from_dict(b) for b in data]
    name = name or os.path.basename(os.path.dirname(os.path.abspath(path)))

    code_blocks = 0
    flagged: list[dict[str, Any]] = []
    for i, b in enumerate(blocks):
        # a field of the wrong type (`"abs_page": null`, `1e400`) is bad data: say which block
        try:
            if b.type != "code":
                continue
            code_blocks += 1
            if b.raw.get("_hy_code_only"):
                flag = "hybrid_only"  # VLM tokens, nothing in the PDF text layer to check them
            elif b.code_flag:
                flag = "diverged"
            elif b.indent_flag:
                flag = "indent"
            else:
                continue
            snippet = next((ln.strip() for ln in b.code_body.splitlines() if ln.strip()), "")[:80]
            entry = {"page": b.abs_page + 1, "lang": b.sub_type, "flag": flag, "snippet": snippet}
        except (KeyError, TypeError, ValueError, OverflowError) as e:
            raise ValueError(f"not a blocks.json: block {i}: {type(e).__name__}: {e}") from e
        flagged.append(entry)

    flagged.sort(key=lambda e: e["page"])
    return {
        "name": name,
        "code_blocks": code_blocks,
        "flagged": len(flagged),
        "diverged": sum(1 for e in flagged if e["flag"] == "diverged"),
        "indent_suspect": sum(1 for e in flagged if e["flag"] == "indent"),
        "hybrid_only": sum(1 for e in flagged if e["flag"] == "hybrid_only"),
        "blocks": flagged,
    }
