"""The commit subject guard of a released `decision-memory` stamp (#83).

A store vendors its guard and runs `copier update` when it chooses to,
so today's tooling can write a commit type
that the guard of the newest release predates.
"""

from __future__ import annotations

from pathlib import Path

# What a refusal has to name for its reader to repair a stale guard.
REMEDY = "copier update"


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
    raise NotImplementedError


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
