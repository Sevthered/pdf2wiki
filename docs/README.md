# pdf2wiki documentation

pdf2wiki converts native-text technical-book PDFs into clean, chapter-split, LLM-ready Markdown using a
dual-pass MinerU pipeline plus fidelity-preserving post-processing.

The documentation is organized by what you want to do. Pick the entry point that matches your
need — a high-level sense of the layout will tell you where to look.

## [Tutorials](tutorials/) — learn by doing

Start here if pdf2wiki is new to you.

- [Convert your first book](tutorials/convert-your-first-book.md) — a full guided run, PDF to chapters.

## [How-to guides](how-to/) — get a specific task done

For when you already know the tool and need to accomplish something.

- [Install pdf2wiki](how-to/install.md)
- [Convert a book](how-to/convert-a-book.md)
- [Post-process and split into chapters](how-to/post-process-and-split.md)
- [Run a batch](how-to/run-a-batch.md)
- [QA a conversion](how-to/qa-a-conversion.md)
- [Compare the output of two versions](how-to/compare-two-versions.md) — the release check
- [Measure how accurate the code is](how-to/measure-code-accuracy.md) — a public test with three free books
- [Export and check the code listings of a book](how-to/export-code-listings.md)
- [Configure a remote GPU host](how-to/set-up-remote-gpu.md) *(experimental)*
- [Offload the hybrid pass to a server](how-to/offload-hybrid-to-a-server.md) — no local GPU
- [Convert in the cloud](how-to/convert-in-the-cloud.md) — no GPU, no MinerU
  *(sends the PDF to a third-party cloud)*
- [Troubleshooting](how-to/troubleshoot.md)

## [Reference](reference/) — find the facts

Precise, complete descriptions of the machinery.

- [CLI reference](reference/cli.md) — every command, flag, and default
- [Configuration](reference/configuration.md) — the config file schema
- [Pipeline stages](reference/pipeline-stages.md) — stages and their on-disk artifacts
- [Phase 5 steps](reference/phase5-steps.md) — the nine post-processors
- [Output layout](reference/output-layout.md) — what gets written, and the fidelity markers

## [Explanation](explanation/) — understand why

Background and design rationale.

- [Why a dual-backend pipeline](explanation/why-dual-backend.md)
- [How the merge works](explanation/how-the-merge-works.md)
- [Design principles](explanation/design-principles.md)
- [Dependency management](explanation/dependencies.md)

## [Architecture](architecture/)

- [Architecture](architecture/architecture.md) — arc42-style overview with C4 diagrams.

## [Decisions](decisions/)

- [Architecture decision records](decisions/README.md) — the main design decisions and the
  alternatives that pdf2wiki did not choose.

## [Security](security/)

- [Assurance case](security/assurance-case.md) — the security claims of pdf2wiki and their evidence.

## [llm-wiki plugin (Claude Code)](llm-wiki/)

A standalone Claude Code plugin. It can **consult** a knowledge vault and **review your code
against** one. This is the query side of the "LLM Wiki" pattern. See the
[llm-wiki docs](llm-wiki/README.md).

The plugin reads the `wiki/` pages of a vault. An ingest step writes them, for example from
pdf2wiki's chapters, or you write them by hand. pdf2wiki alone does not write them.

---

This doc set follows the [Diátaxis](https://diataxis.fr/) framework: tutorials, how-to guides,
reference, and explanation each serve a distinct need and are kept separate on purpose.
