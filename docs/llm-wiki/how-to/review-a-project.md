# Review a project

The `knowledge-review` skill lints a project against what your vault actually says. Every finding is
grounded in a vault page and pinned to a `file:line` — no vibes-based lint. It is **read-only on your
code**: it reports, it does not fix. It never writes to the vault.

You need a [configured vault location](configure-vault-location.md) and the plugin
[installed](install.md).

## Run it

```
/knowledge-review [path or area]
```

- **No argument** → reviews the current project root.
- **An argument** narrows the scope — a directory (`src/api`) or a domain in words
  ("just the k8s manifests", "API security only").

## What it does

The skill runs in phases and tells you the detected scope before it does the expensive work:

1. **Detect** — reads the vault's real coverage (`wiki/domains/`) and makes a list of your project
   files. It then maps your files to the domains that the vault covers. It skips a domain with no
   signal or no vault coverage.
2. **Checklist** — for each detected domain, a `knowledge-researcher` agent writes a review checklist
   from the vault pages (must-haves, common mistakes, anti-patterns). Each item cites a
   `[[Page-Name]]`. It starts from the domain page. A domain that gets no checklist item gets no
   reviewer, and the report lists it as not covered.
3. **Review** — parallel `knowledge-reviewer` agents, which can only read, compare your code against
   each checklist item.
4. **Verify and rank** — the skill drops a finding that has no `file:line` or no `[[Page-Name]]`.
   It drops a finding that shows only an outdated practice for the era of the book (the `year`
   field). It keeps the finding if the principle is still correct. If it is not sure, it checks
   current official docs. Then it removes duplicates and ranks the results by severity.

The skill finds the coverage of each vault, so the checklists are only as broad as your vault. The
report shows a project area that the vault does not cover as *not covered*. It does not pass it.

## Read the report

The report is a severity-ranked table plus two lists:

```
## Knowledge Review — <project> — <date>
Scope: <detected domains + file counts> · Checklist items: N · Findings: M

| # | Sev | Location | Finding | Wiki guidance | Fix |
|---|-----|----------|---------|---------------|-----|
| 1 | 🔴 | path/file.go:42 | <what the code does wrong> | [[Page-Name]]: <what the page says> | <concrete fix> |

### Satisfied (spot-checks passed)
- <checklist item> — [[Page-Name]] — evidence file:line

### Not covered by the vault
- <areas reviewed only by general judgment, or skipped>
```

Severity runs 🔴 critical (security/correctness/data-loss) → 🟠 major (resilience/observability gaps) →
🟡 minor (pattern deviations) → 🔵 info (improvements). The **Satisfied** list matters: it makes
"nothing found" distinguishable from "not reviewed". The **Not covered** list tells you where the vault
was silent.

Respect the trust markers a finding may carry — a finding based on a `[!warning]`/`[!gap]`/
`[!contradiction]`-flagged page is called out as such. See
[vault layout](../reference/vault-layout.md#trust-markers).

## Go deeper

Say "thorough" or "deep" to add a second, adversarial pass. In this pass, one `knowledge-reviewer` agent
for each 🔴/🟠 finding tries to prove it wrong against the code and the vault page. A finding that fails
the check does not go into the report.

## After the report

The skill stops at reporting. Ask afterward if you want fixes applied. Your project can have its own
`wiki/` with an `index.md`. Then the skill offers to save the report under `wiki/meta/`. If not, it
offers a plain file at the project root or scratchpad.

## Related

- Reference for the skill's phases and tools: [skills and agent](../reference/skills-and-agent.md#knowledge-review-skill).
- Consult the vault while planning instead of reviewing: [query your first vault](../tutorials/query-your-first-vault.md).
