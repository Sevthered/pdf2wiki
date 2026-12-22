# Pipeline stages reference

The end-to-end path a book takes, stage by stage, with the inputs and on-disk artifacts of each.
`convert` and `phase5` are separate commands you can run by hand. `batch` chains them for many books.
For the conceptual view see [how the merge works](../explanation/how-the-merge-works.md).

## Stage 1 — convert (`pdf2wiki convert`)

Input: one PDF. Output root: `<out_root>/<slug>/`.

1. **Pipeline base pass** — MinerU `-b pipeline -m txt` over the whole page range, in `seg`-page
   chunks. Byte-perfect code/text from the PDF's embedded text layer. This is the authoritative
   skeleton.
2. **Coverage gate** — any page with real text (>50 chars) but zero extracted blocks is a gap. A gap
   is a hard stop ([`CoverageError`](../explanation/how-the-merge-works.md#the-coverage-gate)), not a
   silent drop.
3. **Hybrid VLM passes** — MinerU `-b hybrid-engine --effort <effort>` on *rich* pages only (pages
   whose base blocks include tables, images, code, equations, or charts), grouped into contiguous runs
   capped at `maxrun` pages.
4. **Merge** — base-driven graft by page + bounding-box overlap (see
   [how the merge works](../explanation/how-the-merge-works.md)). Then the converter takes code
   indentation from the PDF text layer, and repairs U+FFFD characters from it.
5. **Chapter normalize** — the PDF's bookmarks (ToC) correct chapter boundaries: the level-1
   bookmarks, and the chapter bookmarks under a Part.
6. **Render + write** — one `.md`, an `images/` folder, `blocks.json`, and `book.json`.

Artifacts under `<out_root>/<slug>/`:

| Artifact | What it is |
|----------|------------|
| `<slug>.md` | The merged Markdown. |
| `images/` | Extracted figures. Referenced as `images/<name>` from the Markdown. |
| `blocks.json` | The full merged block list (every block with type, page, bbox, provenance). |
| `book.json` | The book metadata from the PDF: title, authors, year, ISBN, publisher, page count. A PDF whose metadata cannot be read gets no `book.json`, and the conversion still succeeds. |
| `base_<a>_<b>/`, `hy_<a>_<b>/` | Per-pass MinerU output dirs, each with a `.log` and a `.done` cache sentinel. |

The `.done` sentinels make convert resumable: a completed pass is reused, so a fixed re-run continues
past it instead of a restart. Each `.done` holds a key: the SHA-256 of the PDF, the pass kind
(`pipeline` or `hybrid`), the pass arguments and the pages. A pass is reused only when the key is the
same, and otherwise it runs again. The MinerU version, the backend and the server are recorded in
`.done` but not compared, so a cached pass needs no MinerU.

A pass that runs again is built in `<pass>.new`. The old pass stays until the new pass is complete,
and a failed pass leaves its output in `<pass>.new` until the next run. A `.done` from pdf2wiki 0.4.3
or earlier holds only `ok`. Such a pass is used, and the log gives one
note for the book. See [output layout](output-layout.md) for the full tree and the code-verify
markers.

## Stage 2 — phase5 (`pdf2wiki phase5`)

Input: the `<slug>.md` from stage 1. Runs the [post-processing chain](phase5-steps.md) and writes chapter
files to `<md dir>/chapters/` (or `--out`). Dry-run by default. `--apply` writes.

## Stage 3 — batch orchestration (`pdf2wiki batch`)

`batch` runs, per book, `convert → fetch → phase5 (--apply) → optional vault placement`, sequentially
(single GPU). `fetch` is a no-op locally. In remote mode it `scp`s the `.md` and `images/` back. It
also pulls `blocks.json` and `book.json` when they exist, because `phase5` reads them for the chapter
metadata. After phase5, images are linked into `chapters/images/` so relative refs resolve, and — if
`--vault` (or `[output] vault`) is set — the chapters are copied to `<vault>/<domain>/<slug>/`.

### Batch manifest states

`batch` records one status per slug in `<stage>/manifest.json` (written atomically). On re-run, only a
`done` book is skipped. Every other state retries.

| Status | Meaning |
|--------|---------|
| `convert_failed` | The conversion returned non-zero (a MinerU pass failed or the coverage gate hard-stopped). |
| `fetch_failed` | The converted `.md` could not be pulled back (remote scp failure). |
| `phase5_failed` | Post-processing raised. |
| `place_failed` | The copy of the images into `chapters/`, or the copy into the vault, failed (for example a full disk). Carries `error_class` `place` and `error`. The vault folder can be incomplete. A new run converts the book again, and the cached MinerU or cloud passes make that fast. |
| `done` | Converted, post-processed, and (if configured) placed. Carries `domain`, `minutes`, and optionally `vault_path`, `links` and `vault_stale`. A book without `links` was not linked by the batch. `vault_stale` lists the chapter files in the vault folder that the new split did not write. pdf2wiki does not remove them, because vault files can hold later edits. |

A single book's failure never aborts the run — the batch continues to the next book. See
[run a batch](../how-to/run-a-batch.md).
