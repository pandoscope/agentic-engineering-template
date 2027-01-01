"""The commit subject guard of a released `decision-memory` stamp (#83).

A store vendors its guard and runs `copier update` when it chooses to,
so today's tooling can write a commit type
that the guard of the newest release predates.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import copier

# What a refusal has to name for its reader to repair a stale guard.
REMEDY = "copier update"
# What semantic-release tags: `tagFormat` in .releaserc.json.
RELEASE_TAG_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
# Run in the stamp's guard directory, which `-c` puts first on the import path.
ASK_GUARD = """
import json, sys
import guards
subjects = json.load(sys.stdin)
print(json.dumps({s: guards.check_commit_subject(s) for s in subjects}))
"""


def newest_release_tag(checkout: Path) -> str:
    """The highest release version tag a checkout holds.

    Args:
        checkout: a git work tree.

    Returns:
        The `v<major>.<minor>.<patch>` tag with the highest version.

    Raises:
        AssertionError: the checkout holds no release tag.
        subprocess.CalledProcessError: git failed.
    """
    tags = subprocess.run(
        ["git", "-C", str(checkout), "tag", "--list"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split()
    # DECISION:SCOPE — "the newest release tag" means the highest version:
    # not the newest tag by date, and not the newest one HEAD reaches.
    # That version's guard is the newest a store can update to.
    versions = {
        tag: tuple(map(int, match.groups()))
        for tag in tags
        if (match := RELEASE_TAG_RE.match(tag))
    }
    assert versions, (
        f"no release tag in {checkout} (tags: {tags}): fetch the tags, "
        "in CI with `fetch-depth: 0` on actions/checkout"
    )
    return max(versions, key=versions.__getitem__)


def unsignposted_refusals(answers: dict[str, str | None], tag: str) -> list[str]:
    """The refusals of a released guard that do not say how to repair them.

    Args:
        answers: each commit subject mapped to what the guard's
            `check_commit_subject` returned for it.
        tag: the release tag the guard was stamped at.

    Returns:
        One line for each subject refused without naming `copier update`,
        naming the subject and the tag. Empty when every subject is accepted
        or its refusal names the remedy.
    """
    return [
        f"the guard of {tag} refuses {subject!r} without naming `{REMEDY}`: {error}"
        for subject, error in answers.items()
        if error is not None and REMEDY not in error
    ]


def stamp_store(template: Path, tag: str, destination: Path) -> Path:
    """Stamp the `decision-memory` subtemplate as a release holds it.

    Args:
        template: the template's git work tree.
        tag: the release to stamp.
        destination: directory the store is stamped into.

    Returns:
        `destination`.

    Raises:
        Whatever copier raises, e.g. for a tag the template does not hold.
    """
    copier.run_copy(
        src_path=str(template),
        dst_path=destination,
        vcs_ref=tag,
        data={
            "agentic_subtemplate": "decision-memory",
            "agentic_merge_approvers": "actions-user",
        },
        defaults=True,
        unsafe=True,
        skip_tasks=True,
    )
    return destination


def guard_answers(store: Path, subjects: list[str]) -> dict[str, str | None]:
    """What a stamped store's `check_commit_subject` returns for each subject.

    Args:
        store: a stamped `decision-memory` store.
        subjects: commit subjects.

    Returns:
        Each subject mapped to the guard's answer: None, or its refusal.

    Raises:
        AssertionError: the stamped guard did not run.
    """
    guards = store / ".github" / "guards"
    # A process of its own: the guard imports its neighbours by bare name,
    # and this process may hold another copy of them under those names.
    result = subprocess.run(
        [sys.executable, "-c", ASK_GUARD],
        cwd=guards,
        input=json.dumps(subjects),
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, (
        f"the guard in {guards} did not run (exit {result.returncode}):\n"
        f"{result.stderr}"
    )
    return json.loads(result.stdout)
