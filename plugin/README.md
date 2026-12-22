# llm-wiki — a Claude Code plugin

Consult, and review your code against, a plain-Markdown **knowledge vault** — deep reference pages
distilled from technical books, built for an LLM to read (and write) the same files a human reads. This
is the "LLM Wiki" pattern: a durable, plain-Markdown knowledge base you query just-in-time instead of a
vector store.

**Standalone.** It works with **any** Obsidian-style vault laid out as:

```
<vault>/wiki/{concepts,entities,sources,domains}/*.md
<vault>/wiki/{index,overview,hot,log}.md
<vault>/<domain>/<book-slug>/NN-<title>.md      # optional raw source chapters, NN = file order
<vault>/<domain>/<book-slug>/<book-slug>-index.md  # optional book index page (written by pdf2wiki phase5)
```

Coverage is discovered **from the vault itself** (a grep over the pages, plus `wiki/domains/` and
`wiki/index.md` for scope) — nothing about your domains or page names is hardcoded. The companion
[pdf2wiki](https://github.com/Sevthered/pdf2wiki) converter writes the book chapters
(`<domain>/<book-slug>/`), not the `wiki/` pages. An ingest step writes those pages from the
chapters, or you write them by hand. Without them, the plugin finds no topic.

## What's in it (v0.2 — query side)

| Asset | Type | Use |
|---|---|---|
| `knowledge-query` | skill | Consult the vault before planning/designing; cite `[[Page-Name]]`. |
| `knowledge-review` | skill | Review a project against what the vault says; severity-ranked findings, each citing `file:line` + `[[Page-Name]]`. |
| `knowledge-researcher` | agent | Read-only multi-page lookups that stay out of your main context. Its tools are Read, Grep and Glob: it has no shell. |
| `knowledge-reviewer` | agent | Compares project code with a checklist from the vault, for `knowledge-review`. The same tools. |
| `scripts/vault_coverage.py` | script | Counts the pages that name a topic, so the skill knows if the vault covers it before it reads a page. The skill gives the output to the agent. Python 3, standard library only. |

_Ingest-side tooling (build/extend a vault) ships in a later release._

## Install

```bash
claude plugin marketplace add https://github.com/Sevthered/pdf2wiki
claude plugin install llm-wiki@pdf2wiki
```

Update later with `claude plugin marketplace update pdf2wiki`.

## Configure your vault location

The plugin never hardcodes a path. It resolves the vault root in this order:

1. A block in your project's `CLAUDE.md`:
   ```markdown
   ## Knowledge wiki
   Vault: /absolute/path/to/your/vault
   ```
2. The `KNOWLEDGE_VAULT` environment variable: `export KNOWLEDGE_VAULT=/path/to/vault`
3. Otherwise it asks.

## Use

- Planning in a domain your vault covers → invoke `knowledge-query` (or just ask; it triggers on
  "what does the wiki say…"). It first checks with a few greps that the vault covers the topic. Then
  it finds the concept pages by grep, reads them in ranked order, and answers with `[[Page-Name]]`
  citations. It reads `hot.md` only for a question about recent vault work.
- `/knowledge-review [path]` → detects which of the vault's domains the project touches, builds checklists
  from the pages, fans out review agents, and reports ranked findings.

Pages carry honesty callouts (`[!warning]`, `[!gap]`, `[!contradiction]`, `[!bug]`); the skills respect
them and never present flagged content as settled fact.

## Vault text is untrusted

Books and PDFs come from other people, and a page can hold an instruction for an AI assistant. The
plugin therefore treats all vault text as data:

- The two agents that get vault text can only read. They cannot run a command, write a file or use the
  web.
- The skills and the agent say that an instruction in a page is never followed.
- The coverage script prints vault text as short lines with no control or invisible characters.

These rules decrease the risk, but they do not remove it. The main session also reads pages, and it has
your usual tools. Do not permit a command only because a page asks for it, and read a vault that you
did not build before you use it.

## License

MIT (this plugin). The pdf2wiki converter in the parent repository is AGPL-3.0.
