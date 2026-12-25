# An update delivers the shared terms

A shared glossary term keeps its one text in `template/docs/glossary/`,
and a repository resolves it from a stamped file that the template owns.
Every `copier update` ends by delivering the terms:
a file that differs takes the template's text,
and a term the repository pruned comes back when a Markdown file links it.
A check in every stamped repository fails on an own text for a shared term.
The [principal](../glossary/principal.md) ruled on 2026-12-17 that a glossary article exists only once
([#427](https://github.com/pandoscope/agentic-engineering-template/issues/427)),
and left the way a repository resolves a term to that ticket.

[ADR 0001](0001-shared-glossary-terms-ship-with-the-scaffold.md) already shipped the terms with the scaffold.
Copier alone did not keep them one text.
It merges a term file that a repository changed, so the own text survives or meets the new one in conflict markers.
It never restores a file the repository removed, and the glossary prune removes every term nothing links.
A new text that links a pruned term therefore broke the link in each repository that had pruned it:
on 2026-12-23 `pandoscope/pandoscope` lacked `llm-agent` and `large-language-model`,
which the current texts of four terms it carries link.

## Considered Options

- **A reference that `disambiguate` follows into the template.**
  No stamped copy, but `disambiguate` resolves a term within one repository,
  and the site shows each repository's `docs` folder with the links in it.
  Both would need a resolver across repositories.
- **Stamp the full set everywhere and stop pruning.**
  Every link resolves, but each repository then carries terms it never uses,
  and its glossary lint reports them as orphans.
- **A step in the template-update workflow.**
  An update runs the workflow file of the release before it,
  so the first update would miss the step, and an update by hand always would.

## Consequences

- The delivery is a migration in `copier.yml`.
  Copier runs it under `--skip-tasks` too, and takes it from the new release.
- An update discards a repository's own edit to a shared term, and names each file it replaces.
  The edit stays visible in the update's diff.
- The check compares with the release that stamped the repository.
  Between a release that changes a shared text and a repository's update to it,
  that repository still shows the older text;
  the weekly audit of the template-update workflow fails while a repository is behind.
- A repository cannot define a term under a name the template owns.
  To change a shared term, it changes this repository.
