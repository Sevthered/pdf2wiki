# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Phase 5 post-processing chain — fixed order, each step sees the previous step's output:

    illegal_codepoints -> symbol_pua -> caption_unbleed -> lang_retag -> dash_normalize
                       -> mermaid_repair -> code_unescape -> heading_repair -> chapter_split
                       -> xref (opt-in) -> book_index

Order matters: illegal_codepoints runs FIRST because a raw NUL makes the file binary to grep-based
tooling and is a byte no fence lexer, language detector or splitter below is written to expect — it
is also the only step scoped to the whole document, code fences included, since MinerU emits these
inside code (see its module docstring); symbol_pua runs next because it repairs characters and
line-level structure that
every later step parses — a Private-Use-Area bullet marker at line start otherwise reaches
chapter_split as a fake heading, and a dropped symbol silently corrupts prose no later step can
detect; caption_unbleed removes caption-only junk fences and lifts leading captions so lang_retag
detects on clean code; lang tags before dash-normalize scopes to code fences; dash/mermaid fixes
must land before the md is split into chapters; code_unescape strips leftover markdown-punct
escapes inside code fences last (both merge paths). heading_repair runs right before the split,
because it removes the H1 lines that are not chapters. xref runs on the split files, because a reference and its
target are often in different chapters; it runs only when `links` is not "off". Re-run whenever the converter output changes
upstream — do not reuse stale artifacts.
"""

import os
from typing import Any

from .. import bookmeta
from . import (
    book_index,
    caption_unbleed,
    chapter_split,
    code_unescape,
    dash_normalize,
    heading_repair,
    illegal_codepoints,
    lang_retag,
    mermaid_repair,
    symbol_pua,
    xref,
)


def split_lines(report: dict[str, Any]) -> list[str]:
    """The lines about the chapter headings: what `heading_repair` changed, and each chapter that
    still looks wrong. `phase5` and `batch` both print them, as they do for `residue_lines`."""
    out: list[str] = []
    for kind, what in (
        ("numbers", "a chapter number alone; the next heading is the title"),
        ("duplicates", "a copy of the chapter title; removed"),
        ("comments", "a comment outside a fence, not a chapter; escaped"),
    ):
        out += [f"heading {t!r}: {what}" for t in report["heading_repair"][kind]]
    out += [
        f"⚠ heading {t!r}: text right below it and spaces at its end; it can be a comment"
        for t in report["heading_repair"]["unsure"]
    ]
    return out + [f"⚠ {s}" for s in report["chapter_split"]["suspects"]]


def residue_lines(report: dict[str, Any]) -> list[str]:
    """The human-facing lines for everything `symbol_pua` refused to decide or could not verify.

    This lives with the step rather than in one command, because both entry points need it and only
    one of them had it. `pdf2wiki batch` converts a whole corpus and discarded the report, so every
    refusal and every unverified codepoint was computed and thrown away on exactly the runs that
    produce a vault -- "a counter no command prints reaches no human", one layer up.

    A count of REFUSALS takes the high-water mark of the two `symbol_pua` passes. A codepoint the
    first pass declines to touch can be removed by the second, and reporting the second alone would
    drop the signal precisely because something acted on it. What the document STILL HOLDS
    (`unknown`, `in_code`) comes from the second pass, the only one that read the text this chain
    writes.
    """
    sp, sp2 = report["symbol_pua"], report["symbol_pua_post_caption"]
    out: list[str] = []
    stray = max(sp["stray_unhandled"], sp2["stray_unhandled"])
    if stray:
        out.append(f"⚠ {stray} mid-word marker(s) LEFT IN PLACE — no safe reading; inspect by hand")
    deferred = max(sp["line_leading_dot_deferred"], sp2["line_leading_dot_deferred"])
    if deferred:
        out.append(
            f"⚠ {deferred} line-leading · marker(s) LEFT IN PLACE — that codepoint is a"
            " multiplication dot inline and a list bullet in some books"
        )
        out.append("  Render the source page, then treat it as a dot or as a list marker")
    marker = max(sp["line_leading_marker_deferred"], sp2["line_leading_marker_deferred"])
    if marker:
        out.append(
            f"⚠ {marker} line-opening bullet marker(s) LEFT IN PLACE — too indented, with no space"
            " after, followed by an operator, or a marker with no verified heading reading"
        )
        out.append("  Render the source page, then write the line as a list item by hand")
    unread = max(sp["marker_no_reading"], sp2["marker_no_reading"])
    if unread:
        out.append(
            f"⚠ {unread} list-marker codepoint(s) found AWAY FROM A LINE START and LEFT IN PLACE —"
            " verified as a bullet at a line start only, and a Greek letter in the Symbol font"
        )
        out.append(
            "  Render the source page: a stray marker, or a letter phase5.symbol_pua should carry"
        )
    adjacent = max(sp["adjacent_markers"], sp2["adjacent_markers"])
    if adjacent:
        out.append(
            f"⚠ {adjacent} marker(s) TOUCHING ANOTHER MARKER and LEFT IN PLACE — every reading is"
            " verified against a page printing ONE marker, so a run of them has none"
        )
        out.append("  Render the source page, then write the line by hand")
    # A Symbol space that is the only thing between a line and a Markdown block, at each of the
    # three places it can stand. One refusal, three counters, because the operator has to look
    # at a different part of the line for each.
    for key, where, risk in (
        (
            "head_kept_f020",
            "at a line start — the text behind it is not proven safe there and",
            "open a Markdown block (a heading, a list, a fence)",
        ),
        (
            "tail_kept_f020",
            "at a line end — without it the line",
            "be read as a Markdown marker line (an underline, a rule, a definition, a tag)",
        ),
        (
            "inner_kept_f020",
            "inside a line — as a real space it",
            "change what the line is (a heading, a list item, a tag, a task box, a definition)",
        ),
    ):
        kept = max(sp[key], sp2[key])
        if kept:
            out.append(f"⚠ {kept} Symbol-font space(s) LEFT IN PLACE {where} COULD {risk}")
            out.append("  Render the source page, then write the line by hand")
    if sp2["in_code"]:
        out.append(f"· verified glyphs left inside code fences: {sp2['in_code']}")
    if sp2["unknown"]:
        out.append(f"⚠ UNVERIFIED PUA codepoints left as-is: {sp2['unknown']}")
        out.append(
            "  Render the source page, confirm the character, then add it to phase5.symbol_pua"
        )
    return out


def run_chain(
    md_path: str,
    book: str,
    out_dir: str | None = None,
    source_name: str | None = None,
    apply: bool = False,
    pdf_path: str | None = None,
    links: str = "off",
    prune_stale: bool = False,
) -> dict[str, Any]:
    """Run the full chain on md_path. With apply=False (dry-run), computes and reports every
    step in memory and writes NOTHING (the split step reports planned files only).
    Returns a report dict.

    ⚠ `md_path` is never written. It used to be: with apply=True the repaired text was written
    back over the source so that `chapter_split` could read it from disk, and that rewrote a
    converter's output in place BEFORE the split ran -- a split that refused (no chapter boundary)
    still left the source edited. The CLI's stated convention is that no command modifies an
    existing file in place, and nothing downstream reads the whole-book file after the chain:
    `batch` copies `chapters/`. The repaired text is handed to `chapter_split.plan` directly,
    in both modes, so a dry run now plans the split on the text the chain produced rather than on
    the unrepaired file.

    Line endings: the file is read in Python's default universal-newline mode, so any `\\r\\n` or
    bare `\\r` in the source is translated to `\\n` before any step sees the text — every step below
    is LF-only and this is what makes that a safe assumption rather than a silent gap. A CRLF book
    is therefore repaired like any other, and the chapter files carry LF endings — that
    line-ending change is a side effect of the chain running at all, not a separate decision.
    `symbol_pua.remap()` additionally carries its own CRLF guard for callers that hand it text
    directly rather than through this function; that guard cannot fire on anything read via
    `run_chain`, by construction.

    Book metadata: from `pdf_path` when it is given, else from the `book.json` that `convert`
    writes beside `md_path`. The front of the repaired text then fills any field still empty
    (ISBN, year, publisher). Chapter page ranges come from the `blocks.json` beside `md_path`.
    Both files are optional: without them the frontmatter has only its five base fields, and
    the index page (`<slug>-index.md`) still lists every chapter.

    Cross-references: with `links` set to "obsidian" or "markdown", `xref` links "figure 6.2",
    "listing 4.1", "table 1.3", "section 2.3" and "chapter 5" across the planned chapter files
    before they are written. The default "off" leaves the text as it was.

    `prune_stale` removes, with apply=True, the chapter files of an earlier split that this split
    does not write (#147). Only a caller that owns the output folder sets it: `batch` for its work
    folder, and the CLI for the default `<md dir>/chapters`. A folder that the user names, such as a
    vault folder, can hold later edits, so its stale files are only listed in the report.
    """
    with open(md_path, encoding="utf-8") as f:
        md = f.read()
    report: dict[str, Any] = {}

    md, illegal = illegal_codepoints.strip(md)
    report["illegal_codepoints"] = illegal

    md, pua = symbol_pua.remap(md)
    report["symbol_pua"] = pua

    md, captions = caption_unbleed.unbleed(md)
    report["caption_unbleed"] = {"unwrapped": len(captions), "captions": captions}

    # caption_unbleed UNWRAPS caption-only fences, promoting their text to prose. Any PUA glyph
    # that the first pass correctly left alone as `in_code` is now running prose, and no later step
    # would ever remap it — it would ship as an invisible codepoint in permanent text. Re-run on the
    # unwrapped output. This pass is a no-op when nothing was unwrapped (the step is idempotent).
    md, pua2 = symbol_pua.remap(md)
    report["symbol_pua_post_caption"] = pua2

    md, retags, stats = lang_retag.retag(md)
    report["lang_retag"] = {
        "changes": len(retags),
        "stats": dict(stats),
        "detail": [(o, n, w) for o, n, w, _ in retags],
    }

    md, dashes = dash_normalize.normalize(md)
    report["dash_normalize"] = {"fixes": len(dashes)}

    md, mstats = mermaid_repair.repair(md)
    report["mermaid_repair"] = mstats

    md, unescapes = code_unescape.unescape(md)
    report["code_unescape"] = {"fixes": len(unescapes)}

    md_dir = os.path.dirname(md_path) or "."
    meta, meta_from = _book_meta(md_dir, pdf_path)
    if not (meta.isbn and meta.year and meta.publisher):  # the text can fill only these three
        meta = meta.fill(bookmeta.from_text(md))
    # after `from_text`, which must read the front of the book as the converter wrote it
    md, headings, chapter_numbers = heading_repair.repair(md)
    report["heading_repair"] = headings
    blocks, blocks_state = bookmeta.load_blocks(os.path.join(md_dir, "blocks.json"))

    # Plan every file first, write after: a split that refuses must leave nothing behind.
    files, bounds = chapter_split.plan(
        md_path, book, out_dir=out_dir, source_name=source_name, text=md, meta=meta, blocks=blocks
    )
    suspects = chapter_split.suspects(files)
    report["xref"] = None
    if links != "off":
        chapters = [pf for pf in files if pf.order > 0]  # one for each boundary, in order
        known = {
            os.path.basename(pf.path): chapter_numbers[line]
            for pf, (line, _) in zip(chapters, bounds, strict=True)
            if line in chapter_numbers
        }
        linked, report["xref"] = xref.link(
            {os.path.basename(pf.path): pf.content for pf in files}, links, known
        )
        for pf in files:
            pf.content = linked[os.path.basename(pf.path)]
    index = book_index.build(files, book, source_name or md_path, meta)
    index_error = None
    # chapter files of an earlier split of this book that this split does not write (#147)
    stale = chapter_split.stale_files(
        os.path.dirname(files[0].path), [pf.path for pf in files], book
    )
    stale_errors: list[str] = []
    removed = False
    if apply:
        chapter_split.write(files)
        if prune_stale:
            # after the new files are on disk: a failed write keeps the old book. Once they are,
            # a failed removal must not fail the book (#147): it is reported, as the index is.
            for path in stale:
                try:
                    os.remove(path)
                except OSError as e:
                    stale_errors.append(f"{os.path.basename(path)}: {type(e).__name__}: {e}")
            removed = True
        if index is not None:
            # The index is an enrichment. Once the chapters are on disk, a failure here must not
            # fail the book: `batch` would mark it phase5_failed and convert it again on resume.
            try:
                with open(index[0], "w", encoding="utf-8") as f:
                    f.write(index[1])
            except OSError as e:
                index_error = f"{type(e).__name__}: {e}"
    report["chapter_split"] = {
        "boundaries": len(bounds),
        "titles": [t for _, t in bounds],
        "suspects": suspects,  # chapters that do not look like chapters: a person must look
        "files": [f.path for f in files],
        "stale": stale,  # chapter files of an earlier split that this split does not write
        "stale_removed": removed,  # True only with apply=True and prune_stale=True
        "stale_errors": stale_errors,
    }
    report["book_index"] = {
        "file": index[0] if index and index_error is None else None,
        "error": index_error,
        "meta_from": meta_from,
        "meta": meta.to_dict(),
        "blocks": blocks_state,
        "pages_matched": sum(1 for f in files if f.order > 0 and f.pages is not None),
        "chapters": len(bounds),
    }
    report["applied"] = apply
    return report


class BookMetaError(RuntimeError):
    """The PDF given for the book metadata cannot be read."""


def _book_meta(md_dir: str, pdf_path: str | None) -> tuple[bookmeta.BookMeta, str]:
    """(metadata, where it came from). An explicit PDF wins over a `book.json`. A PDF that cannot
    be read stops the run with a clear message: the operator named it, so a silent fallback would
    hide a typo in the path. It stops before any file is written."""
    if pdf_path:
        try:
            return bookmeta.from_pdf(pdf_path), "pdf"
        except Exception as e:  # pymupdf raises its own types for a missing or broken file
            raise BookMetaError(f"cannot read --pdf {pdf_path}: {type(e).__name__}: {e}") from e
    loaded = bookmeta.load(os.path.join(md_dir, "book.json"))
    if loaded is not None:
        return loaded, "book.json"
    return bookmeta.BookMeta(), "text"
