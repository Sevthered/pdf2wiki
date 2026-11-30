# Query your first vault

This tutorial walks you through one consultation of a knowledge vault, end to end. You point the
plugin at a vault and ask it a planning question. The plugin answers with `[[Page-Name]]` citations
from the pages of the vault.

You need the plugin installed ([install the plugin](../how-to/install.md)) and a vault to read. A vault
is any Obsidian-style directory laid out as `wiki/{concepts,entities,sources,domains}/*.md` plus
`wiki/{index,overview,hot,log}.md`. If you don't have one, the companion
[pdf2wiki](../../README.md) converter writes the chapters of your PDF books. An ingest step then
writes the `wiki/` pages from them. You can also write the pages by hand in the
[expected layout](../reference/vault-layout.md).

## Step 1 — Point the plugin at your vault

The plugin never hardcodes a path. The simplest way to set one is a block in the consuming project's
`CLAUDE.md`:

```markdown
## Knowledge wiki
Vault: /path/to/your/vault
```

That's one of three resolution methods — see [configure the vault location](../how-to/configure-vault-location.md)
for the environment variable and the ask-me fallback.

## Step 2 — Ask a planning question

In a Claude Code session inside that project, ask something in a domain the vault covers — phrased as
planning, not trivia:

```
What does the wiki say about designing a retry/backoff policy for this service?
```

The `knowledge-query` skill triggers on phrasing like "what does the wiki say" (or invoke it
explicitly with `/knowledge-query`). First, it uses a few greps over `wiki/concepts/` and
`wiki/entities/` to make sure that the vault covers the topic. Then it reads the matching pages in
ranked order. It stops when it has enough.

## Step 3 — Read the answer

The answer cites each page that it uses as `[[Page-Name]]`. It gives the mechanisms, parameter
names, defaults and trade-offs that the pages record. It is not a general-knowledge summary.
If no page covers the topic, the skill says so plainly instead of forcing a citation.

Watch for **trust markers** in the answer. Pages carry honesty callouts — `[!warning]`, `[!gap]`,
`[!contradiction]`, `[!bug]` — and the skill carries them through rather than presenting flagged
content as settled fact. See [vault layout](../reference/vault-layout.md#trust-markers).

## What you just did

You configured a vault location and asked a domain question. You got an answer that cites the vault,
and the answer stayed inside your main context. For a broad multi-page lookup, the skill starts the
[`knowledge-researcher` agent](../reference/skills-and-agent.md#knowledge-researcher-agent) instead.
The agent keeps long pages out of your context.

## Next steps

- Review a whole project against the vault: [review a project](../how-to/review-a-project.md).
- Understand why the vault is plain Markdown read just-in-time:
  [why an LLM wiki](../explanation/why-llm-wiki.md).
