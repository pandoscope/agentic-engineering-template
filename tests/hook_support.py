"""Checks that a rendered repository registers its prek pre-commit hook.

Git runs a pre-commit hook from one of two places: a file in the hooks
directory, or, from git 2.54, a ``hook.<name>.event = pre-commit`` entry
in its config. prek 0.6 writes the config entry on git 2.54 and later and
the file before that (#353), so a check that looks only for the file
fails on a host with a newer git although the hook is in place.
"""

from __future__ import annotations

from pathlib import Path


def pre_commit_registration(repo: Path) -> str | None:
    """Name where ``repo`` registers a pre-commit hook, if anywhere.

    Args:
        repo: a git work tree.

    Returns:
        ``file <path>`` when the hooks directory holds a pre-commit file;
        else ``config hook.<name>`` for the first repository config entry
        whose event is pre-commit; else None.

    Raises:
        subprocess.CalledProcessError: git fails on ``repo``, for one
            because it is no work tree.
    """
    raise NotImplementedError


def assert_pre_commit_registered(repo: Path) -> str:
    """Fail unless ``repo`` registers a pre-commit hook.

    Args:
        repo: a git work tree that a render with tasks wrote into.

    Returns:
        The registration, as :func:`pre_commit_registration` names it.

    Raises:
        AssertionError: ``repo`` registers no pre-commit hook.
    """
    raise NotImplementedError
