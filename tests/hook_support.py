"""Checks that a rendered repository registers its prek pre-commit hook.

Git runs a pre-commit hook from one of two places: a file in the hooks
directory, or, from git 2.54, a ``hook.<name>.event = pre-commit`` entry
in its config. prek 0.6 writes the config entry on git 2.54 and later and
the file before that (#353), so a check that looks only for the file
fails on a host with a newer git although the hook is in place.
"""

from __future__ import annotations

import shutil
from pathlib import Path

GIT_VERSION_WRAPPER = """#!/bin/sh
# Reports git {version} to `git ... --version` and runs {git} for the rest.
for arg in "$@"; do last=$arg; done
if [ "${{last:-}}" = "--version" ]; then
    echo "git version {version}"
    exit 0
fi
exec "{git}" "$@"
"""


def fake_git_version(directory: Path, version: str) -> Path:
    """Write a ``git`` that reports ``version`` and runs the real git otherwise.

    prek asks ``git --version`` which way to register a hook, so a test
    that puts the returned directory first on PATH drives either way on
    any host. Only the version answer changes; every other call reaches
    the git that was on PATH when the wrapper was written.

    Args:
        directory: an existing directory to write ``git`` into.
        version: the version to report, e.g. ``2.56.1``.

    Returns:
        ``directory``, to put first on PATH.

    Raises:
        FileNotFoundError: no git is on PATH.
    """
    real_git = shutil.which("git")
    if real_git is None:
        raise FileNotFoundError(f"no git on PATH to wrap for version={version}")
    wrapper = directory / "git"
    wrapper.write_text(GIT_VERSION_WRAPPER.format(version=version, git=real_git))
    wrapper.chmod(0o755)
    return directory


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
