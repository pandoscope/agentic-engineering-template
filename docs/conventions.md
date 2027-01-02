# Agentic Engineering Template — Project Conventions

Repo-specific rules referenced from [AGENTS.md](../AGENTS.md). This file is
seeded once by the agentic template and never overwritten by `copier update` —
edit it freely.

## Template-First Changes (Self-Application)

This repo is the template AND uses itself as a template: root artifacts that
have a counterpart under `template/` (`AGENTS.md`, `CLAUDE.md`,
`skills-lock.json`, `scripts/doctor.sh`, `scripts/agent-shims/`, …) are
template *output*, never hand-edited. Editing both places duplicates work;
editing only the root drifts from the template. When unsure whether a root
file is templated, check for its counterpart under `template/` (e.g.
`template/CLAUDE.md.jinja`) before editing.

For any change touching a templated file, always follow this route:

1. Edit only the source under `template/` (plus `copier.yml`, `extensions/`,
   tests).
2. Commit the template-only change(s).
3. Self-apply: render the template from the current branch and adopt the
   rendered output for the affected root files verbatim:

   ```bash
   uv run copier copy --trust --defaults --skip-tasks --vcs-ref HEAD \
     --data agentic_project_name="Agentic Engineering Template" \
     --data agentic_project_description="Copier template for agentic engineering scaffolding" \
     --data agentic_project_slug=agentic-engineering-template \
     --data agentic_repo_owner=pandoscope \
     --data agentic_merge_approvers=pando-genet \
     --data agentic_key_prefix=pando \
     . <tmp-render-dir>
   ```

4. Copy the affected files from the render into the repo root and commit them
   as a separate `chore: reapply template to self` commit.

This doubles as a proving ground: the self-applied root files are the rendered
template output, reviewed in the same PR as the template change.

The route is enforced, not merely conventional: a commit that edits a template
source and the root file it stamps is rejected, by the `self-application-route`
prek hook at commit time and by the `Template-first route (per commit)` CI job
over every commit a PR adds. State cannot catch this — a hand-edit that happens
to match the render leaves a valid tree — so provenance is checked where the
information still exists, at the commit boundary.

Exception: root files that intentionally diverge from the template are NOT
overwritten by self-application. The authoritative list is
`DELIBERATE_DIVERGENCE` in `scripts/dev/self_application.py`, read by both the
state check (`tests/test_self_application.py`, which fails the build when the
root and the render disagree anywhere else) and the route guard — so adding a
template file forces a decision: adopt it at root, or list it with a reason.
Paths in copier's `_skip_if_exists` are excluded structurally (they are seeded
once and can never match) rather than listed as choices.

Step 3 is not optional. The shared glossary terms live under
`template/docs/glossary/`, which is never a glossary root, so they become real
terms only once stamped into this repo's own `docs/glossary/`. A stale stamp
means the glossary being linted is not the glossary being shipped.

### Self-application is verified at HEAD

The self-application invariant is verified at HEAD.
A per-commit walk of a branch therefore leaves `test_self_application` out:
the root must match the render at HEAD,
and may differ from it in the commits before the stamp.

No commit order keeps every commit green.
The stamp cannot come before the template change,
because the template has nothing new to render until then.
If the stamp follows the template change,
every commit from that change until the stamp is red.
One commit cannot hold both,
because the `self-application-route` check rejects it.

## Pinned Skills

`skills-lock.json` pins each skill at a commit of its source.
Every entry carries `ref`, the full 40-character commit SHA,
and `computedHash`, the hash of the skill's folder at that commit.
The copy task installs with `--frozen-lockfile`:
the CLI fetches each skill at its `ref`,
and a hash that does not match fails the render.
A change on a source's default branch reaches no stamped repository on its own.
Every update reinstalls all skills of the lock by a migration, `scripts/dev/reinstall_skills.sh`,
and the drift job fails a repository whose vendored skill differs from its lock entry.
The reinstall and the drift check leave out a repository where none of the locked skills has a folder under `.agents/skills`,
such as the source of the skills.
A repository that lost all its installed skills is therefore not reported.
The CLI's version is the `agentic_skills_version` default in `copier.yml`.
The decision and the ruling it replaces: [ADR 0003](adr/0003-the-skills-lock-pins-by-commit.md).

A skill changes in a stamped repository only through a pull request
that moves its `ref` and `computedHash` together.
In this repository, bump a skill this way:

1. Pick the new commit of the skill's source.
2. Compute the skill's hash at that commit with the pinned CLI,
   in a scratch directory that holds only the entry:

   ```bash
   tmp=$(mktemp -d)
   jq --arg skill grilling --arg ref <new-sha> \
     '.skills |= with_entries(select(.key == $skill)) | .skills[].ref = $ref' \
     skills-lock.json > "$tmp/skills-lock.json"
   (cd "$tmp" && npx skills@1.7.6 experimental_install --no-frozen-lockfile)
   jq -r '.skills[].computedHash' "$tmp/skills-lock.json"
   ```

   The CLI installs the skill at `ref` and writes its hash into the scratch lock.
   The hash is a sha256 over every file in the skill's folder,
   sorted by relative path, each file's path followed by its content.
3. Write the new `ref` and `computedHash` into `template/skills-lock.json.jinja`,
   then self-apply it to the root `skills-lock.json` by the [template-first route](#template-first-changes-self-application).
4. Run `uv run pytest tests/test_update_idempotence.py`:
   the copy installs every skill frozen, so a wrong hash fails it.

The template's release delivers the moved entry to every stamped repository.
