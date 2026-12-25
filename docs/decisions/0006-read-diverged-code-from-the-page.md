# 0006. Read code from the page when the two passes diverge

- Status: accepted
- Date: 2026-12-25
- Deciders: Sevthered (maintainer)

Supersedes the rule for diverged code in [0002](0002-code-merge-by-token-verification.md).

## Context and Problem Statement

Record 0002 takes the pipeline tokens as the text of the PDF. A measurement of 43 books showed that this is
not enough. The pipeline pass loses characters and spaces, and its code is flat. The hybrid pass has the
indentation, but it invents characters. When the two diverged, the output often had an error that
the PDF does not have.

Most of the loss came from this choice of text, not from the boxes that MinerU finds.

## Considered Options

1. **Another layout engine.** Better boxes, but a new dependency, and a smaller gain than the text.
2. **Use the reading of the page for each block.** The largest gain. But when both passes agree and the
   reading differs, the passes are almost always right: the reading has a caption or a callout letter.
3. **Use the reading where the passes diverge. Where they agree, take only the layout from it.**

## Decision Outcome

Chosen: **option 3**. MinerU decides where code is, its language and its order. The
[code reader](../explanation/how-the-merge-works.md#the-code-reader) decides what is written there.

- One pass has the characters of the reading: use the reading, with no comment.
- No pass has them: use the reading, with a `code-verify` comment.
- The reading would lose a line of the pipeline block, or repeat a line of another block, or the block has
  tabs: the rule of 0002 stays.

When the passes do not diverge, the reading gives the spaces, the blank lines and the indentation, if a
pass has exactly its characters. When the hybrid pass joined a line that the page wraps, the block stays as
it is. In a Python book, 22 of 24 such blocks were valid Python with the joined line, and only 10 of them
with the lines of the page.

### Consequences

- **Good:** `scripts/code_score.py` on stored MinerU passes of four books, 2,950 code blocks: 129 more
  blocks are equal to the page and none is worse. Two of the books, with 98 of the 129, were not used to
  write the reader, only to check it. No block where the passes agree changes.
- **Bad:** the reading trusts the text layer. Text that the PDF holds but does not show, such as white
  letters on white, becomes a part of the code. The comment marks it only when no pass agrees.
- **Bad:** wrap arrows, and callout letters that the PDF draws apart from their circle, stay in the code.
- **Bad:** the reader and its check use the same text layer, so an error in the text layer stays hidden.
