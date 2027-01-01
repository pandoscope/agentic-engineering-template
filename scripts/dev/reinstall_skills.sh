#!/usr/bin/env bash
# Bring a stamped repository's vendored skills to what its lock names (#328).
#
# Usage: reinstall_skills.sh <version of the skills CLI>
#
# Runs as a migration of every `copier update` (copier.yml `_migrations`),
# from the template's checkout, in the updated repository. Without
# --force the installer leaves every skill alone whose folder exists,
# whatever its content. With it, each folder is emptied and written anew,
# so a file that its source dropped goes too. A folder that the lock does
# not name is left alone. --frozen-lockfile keeps the lock as it is: a
# skill whose hash does not match its commit is not installed.
#
# A repository where none of the locked skills has a folder is left out.
# The source of the skills is one: it has a lock and installs no skill.
#
# Exits 0 when the install failed as well; see the fallbacks below.
set -euo pipefail

version="${1:?version of the skills CLI required}"

# On a self-hosted runner npm's default cache in HOME is shared between
# repositories. A job's own directory ends with the job.
if [ -n "${RUNNER_TEMP:-}" ]; then
    export npm_config_cache="${npm_config_cache:-$RUNNER_TEMP/npm}"
fi

# DECISION:FALLBACK — when the lock cannot be read (the update left conflict
# markers in it), no one can tell which skills have a folder. The installer
# runs as for any repository. The session is told on stderr, and the drift
# job fails until the lock is repaired. Covered by
# test_a_lock_that_cannot_be_read_does_not_stop_the_update.
if ! installed="$(
    python3 - <<'PYTHON'
import json
from pathlib import Path

lock = json.loads(Path("skills-lock.json").read_text(encoding="utf-8"))
for name in lock["skills"]:
    if Path(".agents/skills", name).is_dir():
        print(name)
PYTHON
)"; then
    echo "reinstall_skills: cannot read skills-lock.json; running the installer anyway." >&2
elif [ -z "$installed" ]; then
    echo "reinstall_skills: no skill of skills-lock.json has a folder under .agents/skills; nothing to reinstall."
    exit 0
fi

# DECISION:SEC — in the template-update workflow the installer runs where
# the checkout holds the release bot's push token. Its version is fixed,
# and the update already runs copier there.
# DECISION:FALLBACK — when the installer cannot run (no npx, no network, a
# hash that does not match), the skills stay as they are and the update
# goes on: copier drops the whole update when a migration fails. The
# session is told on stderr, the update pull request names every stale
# skill, and the drift job fails until the install is committed. Covered
# by test_without_the_installer_the_pull_request_names_the_stale_skills.
if ! npx --yes "skills@$version" experimental_install --frozen-lockfile --force </dev/null; then
    {
        echo "reinstall_skills: skills@$version did not install every skill of skills-lock.json."
        echo "reinstall_skills: scripts/check_skills_lock.py names the stale ones."
    } >&2
fi
