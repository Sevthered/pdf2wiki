# Convert in the cloud (no GPU, no MinerU)

> **Code fidelity — use `--cloud-model merge`.** An A/B test showed the single cloud **`vlm`** model
> **corrupts code** (Qwen2-VL drifts into Chinese tokens on ambiguous code OCR, e.g. `orElseThrow` →
> `response二等奖Throw`, `findFirst` → `找到了`). The **`pipeline`** model keeps code byte-clean but
> **flattens indentation**. The **`merge`** model runs *both* cloud passes and splices them locally with
> pdf2wiki's own base-driven merge — **byte-clean code AND correct indentation/tables/Mermaid**, which
> matches the local dual-pass converter and is still GPU-less. Prefer `merge` for code-heavy books.

`--mineru-cloud` converts a PDF with **zero local setup** — no GPU, no MinerU install, no server. It
uploads the PDF to the fully-managed [mineru.net](https://mineru.net) Precision API and waits for the
result. It lays that result out exactly like the local converter (`<out>/<slug>/<slug>.md` + `images/`),
so `phase5` consumes it unchanged.

> **⚠ Data egress.** This sends your PDF to a third-party cloud (OpenDataLab, CN-hosted). Do **not** use
> it for material you cannot send offsite. The command logs the upload loudly every run.

## Data usage & privacy — read before you upload

Using `--mineru-cloud` uploads your **entire source PDF** to servers operated by **OpenDataLab** (a
[Shanghai AI Laboratory](https://opendatalab.com) project, with China-hosted infrastructure). pdf2wiki is
an unaffiliated client — it does not control, and cannot speak for, what mineru.net does with your files.

**What we could verify (as of 2026-07, from the official site/docs):**

- mineru.net publishes a **User Service Agreement (用户服务协议)** and a **Privacy Policy (隐私政策)**,
  linked in the footer of <https://mineru.net>. Both are **only in Chinese**, and their machine-readable
  text is not publicly indexed. **You must read them before you upload anything.**
- The API docs state only operational facts: an upload link is valid for **24 hours**, and there are
  per-file/size and daily quotas (see below). We found **no public English statement** on three points.
  **We could not confirm how long uploaded files are retained.** **We could not confirm whether they
  are deleted after parsing.** **We could not confirm whether they may be used to train models.**
  **Do not assume** uploads are deleted or excluded from training. The policy is silent where we can
  read it.
- For specifics beyond the published policy, OpenDataLab's listed contact is `OpenDataLab@pjlab.org.cn`.

**Practical guidance:**

- **Copyrighted books, licensed material, confidential or personal documents → do not use this path.**
  An upload may breach the material's license, or your own obligations. That holds independently of
  mineru.net's terms. Use one of three alternatives instead: the
  [local converter](convert-a-book.md), a [remote GPU host](set-up-remote-gpu.md), or
  [offload only the hybrid pass](offload-hybrid-to-a-server.md) to a server you control. All three keep
  the PDF on hardware you own.
- Reserve `--mineru-cloud` for **public or self-owned, non-sensitive PDFs**. Use it only where you
  accept that a copy goes offsite.
- This is a **per-book, explicit** decision. Never wire `--mineru-cloud` into an unattended batch over a
  corpus you have not individually cleared for egress.

*This section summarizes what pdf2wiki's maintainers could independently confirm. It is not legal advice
and is not a statement on OpenDataLab's behalf. Their published policy is the authority — verify it
yourself, as terms may have changed since this was written.*

## Requirements

- pdf2wiki itself (`pip install pdf2wiki`) — the cloud converter ships with the base package, no extra.
- A mineru.net API token from <https://mineru.net/apiManage/token>. Provide it, but **do not commit it**:
  - env: `export MINERU_API_TOKEN=...`, or
  - `[mineru_cloud].token_file = "~/.mineru_net_token"` (a file you exclude from version control), or
  - `[mineru_cloud].token` in your user config, `~/.config/pdf2wiki/config.toml`.

## Convert

```bash
export MINERU_API_TOKEN=...        # or use token_file / config
pdf2wiki convert book.pdf --name my-book --mineru-cloud
```

Pick the parsing model with `--cloud-model` (default `pipeline`):

```bash
pdf2wiki convert book.pdf --name my-book --mineru-cloud --cloud-model merge   # best fidelity
```

- **`merge`** — **recommended.** Runs *both* `pipeline` and `vlm` in the cloud (two API calls) and
  splices them with pdf2wiki's local base-driven merge: pipeline supplies byte-clean code tokens, vlm
  supplies indentation + tables + Mermaid. Matches the local dual-pass converter, GPU-less. Costs **2×**
  the daily page quota and 2× egress.
- **`pipeline`** (default) — one pass, text-layer extraction. **Byte-clean code**, but **flat** indentation.
- **`vlm`** — one pass, MinerU2.5 VLM. Preserves indentation + adds tables/Mermaid, but **corrupts code**
  (Chinese-token drift — see the warning above). Use only for figure/table-heavy PDFs where code is moot.

`--mineru-cloud` is mutually exclusive with `--remote` and `--hybrid-server-url` (it runs the *whole*
conversion in the cloud). If you pass them together, the command exits with an error.

### How `merge` works

`merge` submits the PDF twice (`model_version=pipeline` and `model_version=vlm`) and pulls back each
pass's `content_list.json`. It feeds both into the same base-driven merge the local converter uses.
Blocks are matched by page and bbox-IoU. Code takes pipeline tokens, re-indented from vlm. When the
passes disagree and the text layer of the PDF confirms the vlm code, it takes the vlm code. The
[code reader](../explanation/how-the-merge-works.md#the-code-reader) of local mode is not in cloud mode
yet. Tables and
diagrams take the vlm grid and Mermaid. The PDF's own ToC still drives chapter
normalization, read locally. Output is identical in shape to every other path (`<slug>.md` +
`blocks.json` + `images/`), and is phase5-ready.

Before the merge, the [coverage gate](troubleshoot.md#coverage-gate-hard-stop) runs on the pipeline
pass, as it does on the local path. A page with real text and no block stops the conversion.

## Config

Put `token_file` in your user config, `~/.config/pdf2wiki/config.toml`. The project file
`./pdf2wiki.toml` [cannot set it](../reference/configuration.md#keys-that-the-project-file-can-set).

```toml
[mineru_cloud]
token_file = "~/.mineru_net_token"   # keep the token out of VCS
model_version = "pipeline"           # pipeline (code-safe) | vlm (corrupts code) | MinerU-HTML
language = "en"                      # mineru.net defaults to "ch"
extra_formats = ["latex"]            # optional; e.g. LaTeX for formula-heavy books
```

## Limits & behavior

- **A lost page stops the conversion.** In each cloud mode, pdf2wiki compares the result with the
  text of the PDF. A page with more than 50 characters of text and no block in the result is lost.
  Then pdf2wiki writes no book and names the pages, and the first page is 0. See
  [troubleshooting](troubleshoot.md#coverage-gate-hard-stop). If the result has no block list,
  pdf2wiki prints a warning and does not check it.
- **≤ 200 pages per file** (mineru.net Precision limit). Larger books must be split first — the command
  fails fast with a clear message. It does not truncate silently. **1000 pages/day** at top priority.
- **Fail fast, loud.** Any API error (bad token, oversized file, parse failure, unreachable) aborts
  and names the cause. There is no silent fallback to a local converter.
- The token is read from config/env/file and is **never logged or written to disk** by pdf2wiki.
- **`merge` costs 2×** — it submits the PDF twice (`pipeline` + `vlm`), so it burns 2× the daily page
  quota and doubles egress. Budget accordingly on large books.
- **Cloud output is not byte-identical to the local converter.** mineru.net runs its own MinerU
  version, which evolves. Block boundaries and a few merge decisions therefore differ from an on-box run.
  `merge` keeps code *clean*, because vlm tokens win only when the PDF confirms them. That is what
  matters. Do not expect a bit-for-bit match.
- **Math not yet validated on this path.** The `equation` LaTeX field has not been fidelity-checked
  through the cloud. For formula-heavy books try `extra_formats = ["latex"]` and **verify the output**.
- **No automatic chunking.** Split a book over the per-file page cap by hand before you upload it.
- **A finished pass is cached.** Each model has its own folder: `<out>/<slug>/_cloud_<model>/`. The
  `.done` file of the pass holds the SHA-256 of the PDF and of the request settings (the model,
  `language` and `extra_formats`). A run with the same PDF and the same settings uses the cached pass
  and uploads nothing. Otherwise pdf2wiki deletes the pass before the upload and runs it again. To
  force a new pass, delete its folder.
- **Passes from pdf2wiki 0.4.3 or earlier.** A `_cloud_pipeline` or `_cloud_vlm` pass has no hash.
  pdf2wiki uses it and tells you that it cannot check it. A single pass in `_cloud` has an unknown
  model, so pdf2wiki does not use it and tells you so. Delete that folder when you no longer need
  it.

## When to prefer the local converter

The local dual-pass converter ([convert a book](convert-a-book.md)) keeps PDFs on-prem, has no page cap
or daily quota, and its code/table fidelity is production-validated. Reach for `--mineru-cloud` only when
you have no GPU and the material is safe to send to the cloud.
