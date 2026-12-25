# How the merge works

The merge is where the two backend passes become one document. This page explains the model behind it.
For the artifacts it produces, see [pipeline stages](../reference/pipeline-stages.md); for *why* there
are two backends, see [why a dual-backend pipeline](why-dual-backend.md).

## Base is the skeleton

The pipeline pass produces the **base**: the full page-ordered block list with byte-perfect code and
text. The merge walks the base block by block and, for each block, asks whether the hybrid pass has
something better to graft in. Hybrid never adds blocks the base doesn't have and never replaces base
images with its own — it only *enriches* existing blocks. This is what keeps code and structure
trustworthy: the shape of the document is always the pipeline's.

## Grafting by geometry

To decide which hybrid block corresponds to a base block, the merge matches them by page and bounding
box. It takes the hybrid candidate with the highest intersection-over-union above a threshold, falling
back to a containment measure when one box sits inside the other. Matched hybrid content is grafted per
block type:

- **tables** → swap in the hybrid grid (`table_body`);
- **equations** → swap in the hybrid LaTeX;
- **charts** → enrich with hybrid data;
- **images** → attach a hybrid Mermaid transcription if present; drop caption-less tiny images as
  decorative noise;
- **code** → reconcile by token-verify (below).

## Code token-verify

Code is the one place a wrong graft would be silently damaging, so it gets special handling. For each
code block the merge computes a whitespace-insensitive **normal form** of both versions (fences,
listing numbers, captions, and markdown escapes stripped; long base64/key blobs collapsed) and compares:

- **tokens match** → use the hybrid body, with the layout of the page from the
  [code reader](#the-code-reader). Counted `code_verified`.
  If the hybrid indentation still fails a Python `ast.parse` sanity check, the block is marked
  `code_indent_flagged`.
- **tokens diverge** → one of the passes is wrong, and the **PDF text layer** decides. The VLM can invent
  characters. The pipeline pass can lose some, such as a closing quote, a `/` or a `...` prompt.
  - The text layer confirms the hybrid body: use the **characters of the PDF**, with the indentation and
    the blank lines of the hybrid body. There is no divergence comment. If only the VLM gives the
    indentation, a comment says so. Counted `code_hybrid_vouched`.
  - The text layer does not confirm it: use the reading of the [code reader](#the-code-reader). Counted
    `code_read`, or `code_read_alone` when no pass has the same characters. The second one has a comment.
  - There is no reading, or it would lose a line: keep the **pipeline tokens**, re-apply the hybrid indentation onto them where the
    lines align, and mark the block with a
    [`code-verify` comment](../reference/output-layout.md#code-verify-markers). Counted `code_flagged`.
- **no hybrid match** → use the pipeline body, with the layout of the page when it can. Counted `code_pipeline_only`.

The comparison uses the text-layer lines inside the box of the pipeline block. The hybrid body must be
equal to all of them, line by line. Spaces next to a symbol can differ, because the output has the
spaces of the PDF. But a PDF can place text by position and draw no spaces, as in the nested code
after a `...` prompt. The converter then counts the characters that fit in the gap. The pipeline body
must be the same lines with characters missing. Thus a swap never loses or repeats a line, also when
the two passes split a listing differently or a listing runs over a page break.

### The code reader

MinerU tells where the code is. The code reader tells what the page shows there. It uses the position of
each glyph in the box of the pipeline block, and it gives:

- the characters of the PDF;
- the spaces, from the width of one character. A line can be drawn narrower than the others to make it
  fit, so each line has its own width;
- the indentation, from the left edge of the block;
- a blank line where the distance between two lines is larger than the line pitch.

Printed line numbers and callout markers go. Numbers are line numbers only when they go up, mostly by
one, in a column of their own. A caption or a margin note in the box is not code: it becomes a text block after
the code, when no other block of the page has it.

A reading is used only when it has at least 70 % of the characters of each line of the pipeline block, in
order. The pipeline pass loses some characters, but a line that is not there at all is outside the box:
MinerU joined a listing over a page break. A reading is also refused when it repeats a line of another
block of the page, or when two rows print over each other, such as an exponent. A block with tabs keeps
the code of the passes, because spaces would break a Makefile. Code from the layout relabel takes only its
layout from the code reader.

When the passes agree, the reading gives the **layout** only: the spaces, the blank lines and the
indentation. It is used when one pass has exactly the characters of the page. Counted `code_laid_out`. The
block stays as it was in these cases:

- Both passes agree and the reading has other characters. Then the reading has a caption or a callout
  letter in it, and the passes are right.
- A line is not the same line on the page. The hybrid pass joins a line that the page wraps. The two lines
  of the page are often not valid code, because the wrap can cut a name or a string.
- Python that parses would not parse after.
- A string has a circled digit, which looks like a callout marker.

In a block with tabs, the tabs stay and only the characters change.

The code reader works in local and remote mode. Cloud mode does not have it yet.

### Indentation from the text layer

After the merge, the converter takes the **indentation from the PDF text layer** when it can. The
PDF draws code indentation as space glyphs, or it puts each line at its indented x position. A code
font is monospace by its name, or when 16 or more of its used glyphs have one width (a Type3 code
font has no name). The converter looks at the widths that the PDF declares, and also at the ASCII
glyphs that the page draws, because the declared widths can hold filler for unused codes. The
check of the drawn glyphs does not accept a font with much Chinese, Japanese or Korean text. The leading width of a line is the drawn
spaces plus its x position from the left margin of the page, in glyph widths.

A block changes only when each line matches one contiguous run of text-layer lines. The run is on
the page of the block or on the next page. All such runs must have the same relative nesting, and
the nesting must not be flat. A block with tabs never changes. A block that looks like Python (it has a
`def`, an `import` or similar) and parsed before must parse after. A block that has its layout from the
code reader skips this step. See the `text-layer indent` results in
[output layout](../reference/output-layout.md#stats-glossary).

A listing that a page break cuts in two blocks gets the nesting of each part relative to its own
lines. Thus the second part can lose the nesting of a class.

Before this, a **layout relabel** step checks the pipeline's block types against the hybrid layout.
The pipeline layout model can call a code listing or a figure an equation, or a boxed exercise one
code block. When the hybrid blocks inside such a block show code, a figure or a split box, they
replace it. Code that comes from this step takes its tokens and indentation from the PDF text layer
(`code_textlayer`). Code with no monospace text layer keeps the VLM tokens with a code-verify comment
(`code_hybrid_only`). The step never runs when it would lose a code line of the text layer.

The relabel also finds a boxed theorem, definition or example that the pipeline marked as code. Such
a box has no monospace text, holds math, and has prose lines or a numbered title such as
`1.20 definition:`. Its lines are not indented, because indented lines are pseudocode. Math is a
formula such as `$U$`, `$x_1$` or `$a + b = b + a$`, not a shell variable such as `$HOME`.

The hybrid text replaces the code block (`box_to_text`) only when it agrees with the text layer. At
least 95 % of the words of each must be in the other. The text-layer side uses only the lines inside
a hybrid block, and a margin note outside them becomes `Box text`. For the second check, the hybrid
words include the words in its formulas. A word that a hyphen splits at a line end is one word.

No number can change. The converter compares the numbers digit by digit, because LaTeX spaces
digits. A number on one side only is not a change. The title of the box becomes bold text, not a
heading.

The result: you never get hallucinated code silently. When the passes diverge, the output has the code of
the PDF, or the pipeline tokens. A visible flag is there when no pass agrees with the PDF.

## Captions and attached text

MinerU can attach a caption or the sentence beside a block to the block itself. The Markdown has all of this
text. A listing caption goes above its code, because [`listings`](../reference/cli.md#listings) looks for it
there. A figure or table caption and any other text go below the block, each in its own paragraph.

## Characters the extraction lost

MinerU writes U+FFFD for a character above U+FFFF, such as a math italic letter. After the merge, the
converter compares each text block, list item and code block with the PDF text-layer lines in its box.
It writes the text-layer character at the position of each U+FFFD. Only a character above U+FFFF
replaces a U+FFFD.

In prose, the character is NFKC-folded, so a math italic T becomes `T`. In code, the original
character stays, so the code stays byte-exact. The converter compares each part that differs from
the text layer. The U+FFFD characters in the part stay when their number is not the number of
characters above U+FFFF in the text layer. The converter only counts
the U+FFFD characters in captions, tables and equations, because their text is not in the order of
the text layer.

A PDF can also draw a glyph that has no character, because the font of the book did not have it. The
text layer then gives U+0000. The character is not in the PDF, so the converter cannot restore it. It
looks at the page instead. When the page shows each of these glyphs, such as "missing glyph" boxes, the
converter writes a visible U+FFFD for each, and the log gives the number and the pages. When all of
them print as nothing, the U+0000 characters of that page stay, and
[`illegal_codepoints`](../reference/phase5-steps.md) drops them in phase 5. When a page has both kinds,
nothing changes and the log gives a warning.

## The coverage gate

Before merging, the converter checks that every page carrying real text (more than 50 characters in the
PDF text layer) produced at least one extracted block. If any page produced text but zero blocks, that
page was silently dropped by extraction — and the converter **hard-stops** with a `CoverageError`
rather than emit a book with an invisible hole. This is a deliberate zero-fail policy: a loud failure
you fix beats a quiet gap you ship. See [troubleshooting](../how-to/troubleshoot.md#coverage-gate-hard-stop).

## Chapter normalization

Finally, the PDF's own level-1 bookmarks (its table of contents) correct chapter boundaries: matching
headings are promoted to H1 with the canonical ToC title, a synthetic H1 is inserted where the heading
was dropped, and — only when there is enough corroborating evidence — spurious H1s are demoted. This is
what lets [`chapter_split`](../reference/phase5-steps.md) cut the book at the right places.

Some books put their chapters under Part bookmarks. A level-1 bookmark with two or more chapter-like
level-2 bookmarks is a Part, when it is not chapter-like itself. A chapter-like bookmark starts with a
chapter number, alone or after a chapter word such as `Chapter`, `Ch.`, `Lecture` or `Module`. The
numbers of the children must be higher than the last chapter number so far. When an earlier Part
already has chapters, the children of the next Part can start again at 1 if each child has a chapter
word. The chapter-like level-2 bookmarks of a Part are also chapter boundaries.

A bookmark with a bare chapter number, such as `2 Drawing with 2D vectors`, also matches the heading
`Drawing with 2D vectors` on its page or on the next page.
