# The skills lock pins by commit

`skills-lock.json` pins each skill at a commit:
every entry names its source's commit SHA in `ref`,
and the copy task installs with `--frozen-lockfile`,
so a hash that does not match its commit fails the render.
A skill changes in a stamped repository only through a pull request
that moves its `ref` and `computedHash` together.
The principal ruled so on 2026-12-17, as a step toward [#291](https://github.com/pandoscope/agentic-engineering-template/issues/291),
which takes the checked-in skills out of the stamped repositories.
How to bump a skill: [docs/conventions.md](../conventions.md#pinned-skills).

This replaces the ruling of 2026-07-25 on [#57](https://github.com/pandoscope/agentic-engineering-template/issues/57):
the lock stays a manifest, and trust sits with the source repository.
That ruling rested on the CLI not being able to pin.
skills 1.7.6 can: a lock entry carries a `ref` that may be a commit SHA,
and `--frozen-lockfile` fails on a hash that does not match the fetched skill.

The manifest broke where it was meant to hold.
An entry with no `ref` installs its source's default branch,
so each change to a locked skill there left the template's hash stale.
The copy recorded the new hash, the update rendered the old one,
and "Conflict detection (copier update)" failed on every pull request of this repository.
The hash was refreshed by hand four times between 2026-11-05 and 2026-12-17,
and the grilling hash drifted three times on 2026-12-17 alone ([#436](https://github.com/pandoscope/agentic-engineering-template/issues/436)).

## Considered Options

- **Freeze the lock with no `ref`.** Louder, but the install still fetches each default branch,
  so every stamp breaks when a locked skill changes.
- **Leave `skills-lock.json` out of the conflict job's check.** The job goes green,
  but the drift is hidden and stamped repositories stay unpinned.
- **Pin to release tags of the sources.** Readable, but pandoscope/skills has no tags,
  and a tag can move.

## Consequences

- A render is reproducible: the same template commit installs the same skills.
- No change to a source reaches a stamped repository until a pull request moves its entry.
  An automated pull request that bumps the refs is its own ticket.
