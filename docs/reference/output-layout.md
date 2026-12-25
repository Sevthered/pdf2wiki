# Output layout reference

What `convert`, `phase5`, `batch` and `listings --out` write to disk, and how to read the fidelity
markers.

## Converted book

```
<out_root>/<slug>/
├── <slug>.md          # merged Markdown (the whole book)
├── images/            # extracted figures, referenced as images/<name>
├── blocks.json        # full merged block list (type, page, bbox, provenance)
├── book.json          # book metadata from the PDF (title, authors, year, ISBN, publisher)
├── base_0_39/         # pipeline pass output (one dir per seg-page chunk)
│   ├── ...            # MinerU content_list.json etc.
│   └── (base_0_39.log, base_0_39/.done next to it)
├── hy_40_64/          # hybrid VLM pass output (one dir per rich-page run)
└── hy_40_64.new/      # a pass while it runs (log: hy_40_64.new.log), or after it failed
```

`<out_root>` defaults to `~/pdf2wiki/out` (config `[convert] out_root`, or `--out`). The `base_*` and
`hy_*` directories are the MinerU pass caches. Their `.done` sentinels drive
[resumability](pipeline-stages.md#stage-1--convert-pdf2wiki-convert). A `.done` is a JSON key (PDF
hash, pass kind, arguments, pages). Do not edit it. To make a pass run again, delete its folder.

Each pass runs in a `<pass>.new` folder and logs to `<pass>.new.log`, also the first time. When the
pass is complete, pdf2wiki swaps it in as `<pass>` and its log becomes `<pass>.log`. A `.new` folder
that stays holds the output of a pass that failed. The next run uses it, swaps it in or clears it.

## After phase5

```
<md dir>/chapters/
├── <slug>-index.md    # the entry page: book metadata + one row per chapter
├── 00-front-matter.md
├── 01-<slug-of-heading>.md
├── 02-<slug-of-heading>.md
└── ...
```

Each chapter file carries YAML frontmatter (`title`, `book`, `chapter`, `source`, `tags: [book]`).
When they are known, it also carries the book metadata and the chapter's `pdf_pages`. See
[phase5 steps](phase5-steps.md#chapter-frontmatter). `<slug>-index.md` links every chapter file. See
[book index](phase5-steps.md#book-index). In `batch`, images are also copied to
`chapters/images/` so the chapter files render standalone.

## Exported listings

`pdf2wiki listings <dir> --out NEW_DIR` writes this layout:

```
<NEW_DIR>/
├── index.json               # one entry for each code block
├── 07-chapter-4/            # the chapter file name without .md
│   ├── 01.java              # the first code block of the chapter
│   ├── 02-listing-4-1.java  # a block with a "Listing 4.1" caption directly above it
│   └── 03.txt               # a block with no tag, or a tag with no known extension
└── 08-chapter-5/
    └── ...
```

The number is the position of the block in its chapter file, from `01`. A chapter with 100 or more
blocks gets three digits. The extension comes from the language tag, through the alias table of the
`lang_retag` step. Each file holds the text of one block, with LF line ends, also for a chapter
file with CRLF line ends.

A caption is attached when the paragraph directly above the opening fence is a listing caption. Blank
lines and one-line HTML comments, such as a code-verify marker, can be between them. The caption and
paragraph rules are the same as for [`link`](cli.md#link). A caption that is not a heading must have
the fence within two non-blank lines. Prose such as "Listing 4.1 shows the class" is not a caption.

`index.json` is a list with one object for each block, in chapter and block order:

| Key | Value |
|-----|-------|
| `chapter` | The chapter file name, such as `07-chapter-4.md`. |
| `line` | The line of the opening fence in the chapter file, from 1. |
| `lang` | The language tag of the fence. An empty string when the fence has no tag. |
| `caption` | The caption text without Markdown emphasis, or `null`. |
| `path` | The path of the block file, relative to `NEW_DIR`. |
| `check` | Only with `--check`: `{"class": ..., "message": ...}`. See [`listings`](cli.md#listings). |

## Code-verify markers

The converter never silently trusts VLM-transcribed code. When a code block's hybrid and pipeline
versions diverge, the PDF text layer decides. If it confirms the hybrid version, the block has the
characters of the PDF. Then a mark appears only for an indentation that the PDF did not confirm:
`code confirmed by the PDF text layer; indentation from the hybrid VLM only`. If not, the
[code reader](../explanation/how-the-merge-works.md#the-code-reader) takes the block from the page. When
no pass has the characters of that reading, the block has this mark:

```
<!-- code-verify: code read from the PDF text layer; neither MinerU pass agrees with it. -->
```

Sometimes there is no reading, or it would lose a line. In cloud mode there is no code reader yet. Then
the block keeps the pipeline tokens. It also carries an HTML comment, so that a downstream reader or a
human can reconcile the two:

```
<!-- ⚠ code-verify: hybrid tokens diverged from pipeline; showing pipeline tokens -->
```

A second marker flags a block whose tokens agreed but whose hybrid indentation failed a Python
`ast.parse` sanity check. A third marker, `code from the hybrid VLM only`, flags code that only the
VLM read: the PDF has no monospace text layer there to check the tokens. Verify these blocks first.

When the PDF text layer gives the indentation of a diverged block, the first marker says
`showing pipeline tokens indented from the PDF text layer`. A fourth marker,
`indented from the PDF text layer; still fails a Python parse check`, flags a block that the text
layer indented but that does not parse before or after. When the text layer gives the indentation,
the second marker does not appear. When each line of a VLM-only block matches the text layer, the
third marker does not appear.

These comments are invisible in rendered Markdown. See
[how the merge works](../explanation/how-the-merge-works.md#code-token-verify).

## Stats glossary

`convert` reports merge stats. Here is what each counter means.

| Stat | Meaning |
|------|---------|
| `code_verified` | Code blocks where hybrid and pipeline tokens matched. The hybrid body is used, with the layout of the page when `code_laid_out` counts it too. |
| `code_flagged` | Code blocks where they diverged and the PDF did not settle it — pipeline tokens win, block marked. |
| `code_read` | Code blocks where they diverged, read from the page. One pass has the same characters, so there is no mark. |
| `code_read_alone` | Code blocks where they diverged, read from the page. No pass has the same characters (marked). |
| `code_hybrid_vouched` | Code blocks where they diverged, and the PDF text layer confirmed hybrid — the characters of the PDF are used, no divergence mark. |
| `code_laid_out` | Code blocks, also counted in another line of this table, that have the spaces, blank lines and indentation of the page. |
| `code_pipeline_only` | Code blocks with no hybrid match — pipeline body used as-is. |
| `code_indent_flagged` | Verified or hybrid-vouched blocks whose hybrid indentation looked suspect (marked). |
| `code_textlayer` | Code blocks from the layout relabel, with tokens and indentation from the PDF text layer. |
| `code_hybrid_only` | Code blocks from the layout relabel with no text layer to check them (marked). |

The log line `text-layer indent:` counts the result for each code block after the merge:

| Result | Meaning |
|--------|---------|
| `fixed` | The text layer gave a different indentation. The block uses it. |
| `same` | The text layer gave the indentation that the block has. |
| `fixed_unparsed`, `same_unparsed` | As `fixed` and `same`, but the block does not parse before or after (marked). |
| `partial` | A line has no twin in the text layer, or two twins have different nesting. No change. |
| `noindent` | The text layer is flat. No change. |
| `suspect` | The block parses, but not with the text-layer indentation. No change. |
| `tabs` | The text layer or the block has tab indentation. No change. |
| `nomono` | The page has no monospace text. No change. |
| `nopage` | The block has no page number. No change. |
| `eq_to_code` / `eq_to_figure` / `code_split` / `refused` | Layout relabel: equations that became code or a figure, code blocks split into hybrid parts, relabels refused. |
| `box_to_text` | Layout relabel: theorem, definition and example boxes that changed from a code block to hybrid text. |
| `blocks` | U+FFFD repair: blocks with a U+FFFD in their text, code or list items. |
| `fixed` / `left` | U+FFFD repair: U+FFFD characters replaced from the PDF text layer, and U+FFFD characters that stay in text, lists and code. |
| `left_in_table_caption_equation` | U+FFFD repair: U+FFFD characters in tables, captions and equations. The converter does not repair these. |
| `table_swapped` / `table_kept` | Tables where a hybrid grid replaced the base / was kept. |
| `mermaid_attached` | Images that gained a hybrid-transcribed Mermaid diagram. |
| `eq_swapped` / `eq_kept` | Equations where hybrid LaTeX replaced the base / was kept. |
| `chart_enriched` / `charts` | Charts enriched with hybrid data / total charts. |
| `images` | Images kept. |
| `noise_dropped` | Caption-less tiny images and watermark blocks dropped. The watermark text is also removed where it is part of a prose line. In a code block, only a line that is the whole watermark is removed. A code line that also holds other text is never changed. |
