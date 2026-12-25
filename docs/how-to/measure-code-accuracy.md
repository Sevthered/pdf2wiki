# Measure how accurate the code is

`scripts/code_score.py` compares the code blocks of a converted book with the PDF page. Use it to see if a
change makes the code better or worse, or to compare pdf2wiki with another tool. It is a script for
development: it is in the repository, not in the package.

## Get the test pages

```bash
uv run scripts/code_score.py fetch ~/code-score/pages
```

This downloads three free books and checks their SHA-256. It writes 20 pages of each: `tutorial.pdf`
(the Python tutorial), `git.pdf` (*Pro Git*) and `think.pdf` (*Think Python*, second edition).

## Convert the pages

Convert each PDF, and put the Markdown files in one folder with the names `tutorial.md`, `git.md` and
`think.md`. For pdf2wiki:

```bash
mkdir -p ~/code-score/mine
for n in tutorial git think; do
  pdf2wiki convert ~/code-score/pages/$n.pdf --name $n --out ~/code-score/out
  cp ~/code-score/out/$n/$n.md ~/code-score/mine/
done
```

## Score them

```bash
uv run scripts/code_score.py score ~/code-score/pages ~/code-score/mine --show 5
```

Give more than one folder to compare them. `--show 5` lists up to five failed blocks for each book. Each
column counts the code blocks that are correct so far:

| Column | A block counts when |
|---|---|
| `text` | All its lines are in one code block, in order, with the same characters. Spaces do not count. |
| `exact` | Also, each line has the same relative indentation. |
| `spaces` | Also, there is a space between two words or symbols exactly where the page has one. |
| `blank` | Also, the blank lines inside the block are the same. |

`extra` is the number of lines in code blocks that are not a code line of the page. Look at it too: a tool
that puts prose into code blocks can find more code.

A markdown escape such as `\_` that the tool adds is not an error here, because `pdf2wiki phase5` removes it.
When the page wraps a long line, two forms are correct: the two lines of the page, and the one line that the
author wrote. The script takes a line as wrapped only when the next part of it had no room on the page, and the
line is not complete: it has an open bracket or string, or it stops after a character such as `_` or `,`. A tool
that joins two complete lines fails.

A listing is not in the test when the PDF does not have its real text.

## What the score cannot tell you

- The correct code comes from the text layer of the PDF. An error in the text layer itself stays hidden.
- It knows code only by its monospace font.
- It finds the right side of the page from the prose. A correct joined line can count as an error when the
  page has no wide prose, or when the line looks complete at the wrap.
- It looks at code only. Tables, equations and prose are not measured.
