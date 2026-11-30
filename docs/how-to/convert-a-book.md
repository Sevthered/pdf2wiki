# Convert a book

You have MinerU installed and a native-text PDF. This guide converts it to merged Markdown.

## Convert the whole book

```bash
pdf2wiki convert ~/books/my-book.pdf --name my-book
```

This writes `~/pdf2wiki/out/my-book/`, which holds `my-book.md`, `images/`, and `blocks.json`. Change the
output root with `--out DIR` or the `[convert] out_root` [config](../reference/configuration.md) field.

The run does a fast pipeline pass over every page. It then runs hybrid VLM passes on the pages that
carry tables, images, code, equations, or charts, and merges the two. Progress streams to your
terminal.

## Convert a page range

`convert` always processes the whole book. To convert a slice for testing, use the
[QA sampler](qa-a-conversion.md), which builds a small sample PDF you can convert on its own.

## When the coverage gate stops the run

If the converter exits with a `CoverageError`, it found a page that has real text but produced zero
extracted blocks — a silently dropped page. This is intentional: pdf2wiki refuses to emit a book with
an invisible hole. See [troubleshooting](troubleshoot.md#coverage-gate-hard-stop).

## Re-running is cheap

Each MinerU pass is cached behind a `.done` sentinel. If a run fails partway, fix the cause and run the
same command again — completed passes are skipped and the run resumes. Do **not** delete the `base_*` /
`hy_*` directories unless you want a full re-conversion.

A cached pass is used only for the same PDF and the same pass settings. A new edition of the book
under the same `--name` runs every pass again. A new `effort` runs the hybrid passes again, and the
pipeline passes stay cached. A merge-only run, after a change to pdf2wiki, uses every cached pass and
needs no MinerU. The log says why a pass runs again. pdf2wiki keeps the old pass until the new pass
is complete, so a failed new pass costs nothing.

## Next

- Post-process and split into chapters: [post-process and split](post-process-and-split.md).
- Convert many books: [run a batch](run-a-batch.md).
