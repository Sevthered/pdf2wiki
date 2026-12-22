# pdf2wiki

[![CI](https://github.com/Sevthered/pdf2wiki/actions/workflows/ci.yml/badge.svg)](https://github.com/Sevthered/pdf2wiki/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/pdf2wiki)](https://pypi.org/project/pdf2wiki/)
[![Python](https://img.shields.io/pypi/pyversions/pdf2wiki)](https://pypi.org/project/pdf2wiki/)
[![License: AGPL-3.0](https://img.shields.io/pypi/l/pdf2wiki)](LICENSE)
[![codecov](https://codecov.io/gh/Sevthered/pdf2wiki/graph/badge.svg)](https://codecov.io/gh/Sevthered/pdf2wiki)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/Sevthered/pdf2wiki/badge)](https://scorecard.dev/viewer/?uri=github.com/Sevthered/pdf2wiki)
[![OpenSSF Best Practices](https://www.bestpractices.dev/projects/13768/badge)](https://www.bestpractices.dev/projects/13768)
[![OpenSSF Baseline](https://www.bestpractices.dev/projects/13768/baseline)](https://www.bestpractices.dev/projects/13768)

Convert heavily technical books (native-text PDFs) into clean, chapter-split, **LLM-ready Markdown**.
Code is checked against the PDF's own text, tables keep their grids, and diagrams are transcribed to
Mermaid. The output suits an Obsidian vault or any Markdown-native knowledge base.

Built on [MinerU](https://github.com/opendatalab/MinerU) with a **dual-pass strategy**. A pipeline pass
(`-m txt`) takes the code and text from the PDF's embedded text layer. A hybrid/VLM pass
(`--effort high`) reconstructs table grids and transcribes diagrams to Mermaid. A base-driven merge then
grafts the good parts together. It compares the code of the two passes, and keeps the text-layer tokens
where they differ. A post-processing chain cleans the result and splits it into per-chapter files.

Why two backends instead of one: [why a dual-backend pipeline](docs/explanation/why-dual-backend.md).

## What it catches

A vision model can change code while it reads a page, and the result still looks correct. These are
real errors from the vision pass (MinerU 3.4.2, hybrid) on programming books:

| The PDF says | The vision pass wrote | Effect |
|---|---|---|
| `cstdint` | `cstdlib` | includes a different C++ header |
| `getElementsByClassName` | `getElementsByTagName` | calls a different DOM method |
| `TestBigEndian` | `TestBigIntian` | names a CMake module that does not exist |
| `FetchContent_Declare` | `FetchContent_Declate` | calls a CMake command that does not exist |

pdf2wiki kept the text of the PDF in all four. It also puts a
[`code-verify` comment](docs/reference/output-layout.md#code-verify-markers) above a block where the
two passes differ, so that you can find it.

**How often?** In four programming books with 2,904 code blocks, at least 49 blocks had an error of this
type. We counted a block only when the PDF page has the correct word and does not have the wrong one.
Blocks that the two passes split differently are not in the count, so the real number can be higher.

**What it does not catch:**

- **Indentation can be wrong.** It normally comes from the vision pass, and Python can get the wrong nesting
  ([#183](https://github.com/Sevthered/pdf2wiki/issues/183)).
- **Tables and equations** from the vision pass are not checked against the PDF text
  ([#155](https://github.com/Sevthered/pdf2wiki/issues/155)).
- **A bad text layer gives bad code.** Some PDFs lose characters such as `_` in their own text.
- **Scanned books** have no text layer, so pdf2wiki does not support them.

Did a page of your book come out wrong? [Report the page](https://github.com/Sevthered/pdf2wiki/issues/new?template=conversion_report.yml).
The book title, the page number and a few lines are enough.

## Requirements

- Linux (native or WSL2) with an NVIDIA GPU, **≥ 8 GB VRAM**, CUDA driver installed
- Python ≥ 3.11
- [MinerU](https://github.com/opendatalab/MinerU) 3.4 or a later 3.x on `PATH` (MinerU 4 has another CLI)
- A C compiler for vLLM's Triton JIT: `sudo apt install build-essential python3-dev`

Only the conversion needs the GPU — `phase5`, `qa`, and `scan` run anywhere Python runs. No GPU at all?
[offload the hybrid pass to a server](docs/how-to/offload-hybrid-to-a-server.md), which keeps the
pipeline pass local on CPU. Or use a [remote GPU](docs/how-to/set-up-remote-gpu.md). Or, with no local
setup at all, [convert in the cloud](docs/how-to/convert-in-the-cloud.md) via the managed mineru.net
API.

## Install

```bash
uv tool install pdf2wiki        # or: pip install pdf2wiki
```

Full steps: [install pdf2wiki](docs/how-to/install.md). The install includes every converter, cloud
included — no separate extra.

## Quickstart

```bash
# 1. convert one book  ->  out/my-book/my-book.md + images/ + blocks.json
pdf2wiki convert book.pdf --name my-book

# 2. preview the cleanup + chapter split (dry-run)
pdf2wiki phase5 out/my-book/my-book.md --book my-book

# 3. apply it  ->  out/my-book/chapters/00-front-matter.md, 01-….md, …
pdf2wiki phase5 out/my-book/my-book.md --book my-book --source-name book.pdf --apply
```

New here? Follow the guided [tutorial: convert your first book](docs/tutorials/convert-your-first-book.md).

## Query the vault: the `llm-wiki` plugin

pdf2wiki writes the chapters of each book. The bundled **`llm-wiki`** Claude Code plugin *reads* a
knowledge vault. Claude can consult it while you plan, and review your code against it. It always
cites the exact `[[Page-Name]]`. It's the "LLM Wiki" pattern (an alternative to RAG/embeddings):
plain Markdown read just-in-time, with coverage discovered from the vault itself. **MIT-licensed.**

The plugin reads the `wiki/` concept and entity pages of a vault first. It opens a cited chapter only
when a page does not have enough depth. pdf2wiki writes the chapters but not the `wiki/` pages. An
ingest step writes those pages from the chapters: for example Claude with an ingest skill, or you by
hand. See [vault layout](docs/llm-wiki/reference/vault-layout.md).

```bash
claude plugin marketplace add https://github.com/Sevthered/pdf2wiki
claude plugin install llm-wiki@pdf2wiki
```

The query side (consult + review) ships now. The ingest side is a later release. Details:
[`plugin/`](plugin/) · [llm-wiki documentation](docs/llm-wiki/).

## Documentation

Full docs live in [`docs/`](docs/), organized by intent ([Diátaxis](https://diataxis.fr/)):

- **Tutorials** — [convert your first book](docs/tutorials/convert-your-first-book.md)
- **How-to** — [convert](docs/how-to/convert-a-book.md) · [post-process & split](docs/how-to/post-process-and-split.md) · [batch](docs/how-to/run-a-batch.md) · [QA](docs/how-to/qa-a-conversion.md) · [export code listings](docs/how-to/export-code-listings.md) · [remote GPU](docs/how-to/set-up-remote-gpu.md) · [offload hybrid to a server](docs/how-to/offload-hybrid-to-a-server.md) · [convert in the cloud](docs/how-to/convert-in-the-cloud.md) · [troubleshoot](docs/how-to/troubleshoot.md)
- **Reference** — [CLI](docs/reference/cli.md) · [configuration](docs/reference/configuration.md) · [pipeline stages](docs/reference/pipeline-stages.md) · [phase 5 steps](docs/reference/phase5-steps.md) · [output layout](docs/reference/output-layout.md)
- **Explanation** — [why dual-backend](docs/explanation/why-dual-backend.md) · [how the merge works](docs/explanation/how-the-merge-works.md) · [design principles](docs/explanation/design-principles.md)
- **Architecture** — [overview with C4 diagrams](docs/architecture/architecture.md)
- **Decisions** — [ADR log (MADR)](docs/decisions/): why two backends, code token-verification,
  AGPL/MIT + subprocess, the executor port, remote hardening
- **Plugin** — [llm-wiki (query/review a vault)](docs/llm-wiki/)

## Contributing

Contributions are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md) for setup and conventions,
[GOVERNANCE.md](GOVERNANCE.md) for how the project is run and who maintains it, and the
[Code of Conduct](CODE_OF_CONDUCT.md). Where the project is headed: the [roadmap](ROADMAP.md).

**Reporting bugs.** Is the text of a converted book wrong? Use the
[conversion report](https://github.com/Sevthered/pdf2wiki/issues/new?template=conversion_report.yml).
For a crash, another defect or a feature request, open a
[GitHub issue](https://github.com/Sevthered/pdf2wiki/issues) — the bug-report template prompts for the
version, environment, steps to reproduce, and expected vs actual behavior. **Security** issues must be
reported privately per [SECURITY.md](SECURITY.md), never as a public issue.

**Repository scope.** pdf2wiki is a single repository with no separate subprojects or additional
repositories. The bundled `llm-wiki` Claude Code plugin ships in-repo under [`plugin/`](plugin/).

## Status

**Alpha.** All stages are functional. The converter was ported from a production deployment
validated on several full technical books. The coverage gate hard-stops on a gap rather than a
silent loss.

Remote (SSH) and cloud (`--mineru-cloud`) modes each have a verified end-to-end run on a real
GPU box. Those runs were a single-book conversion over SSH, and a cloud dual-pass merge. Neither mode
has been exercised at full-book batch scale yet, so prefer local mode for large runs.

## License

AGPL-3.0-or-later for the converter. This tool drives the MinerU CLI as an external process. MinerU is
not part of pdf2wiki and has its own license, the [MinerU Open Source License](https://github.com/opendatalab/MinerU/blob/master/LICENSE.md):
Apache-2.0 with additional terms.
The bundled `plugin/` (the `llm-wiki` Claude Code plugin) is **MIT**-licensed.
See [`plugin/LICENSE`](plugin/LICENSE).
