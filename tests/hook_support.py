"""Checks that a rendered repository registers its prek pre-commit hook.

Git runs a pre-commit hook from one of two places: a file in the hooks
directory, or, from git 2.54, a ``hook.<name>.event = pre-commit`` entry
in its config. prek 0.6 writes the config entry on git 2.54 and later and
the file before that (#353), so a check that looks only for the file
fails on a host with a newer git although the hook is in place.
"""

from __future__ import annotations

import shlex
import shutil
import subprocess
from pathlib import Path

# Mirrored pair: the commands of the prek task in copier.yml `_tasks`, which
# is the authoritative side, in the order its `&&` chain runs them.
# test_hook_support.py checks that the task still runs these.
PREK_TASK_COMMANDS = ("git rev-parse --is-inside-work-tree", "prek install")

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
    # --git-path follows core.hooksPath, as git does when it looks for the file.
    hook_path = subprocess.run(
        ["git", "rev-parse", "--git-path", "hooks/pre-commit"],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    hook_file = repo / hook_path
    if hook_file.is_file():
        return f"file {hook_file}"

    # The repository's own config only: a hook in the user's global config
    # is no proof that the render registered one.
    listing = subprocess.run(
        ["git", "config", "--local", "--get-regexp", r"^hook\..*\.event$"],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    # git config exits 1, printing nothing, when no key matches.
    if listing.returncode == 1 and not listing.stdout and not listing.stderr:
        return None
    listing.check_returncode()
    for line in listing.stdout.splitlines():
        key, _, event = line.partition(" ")
        if event == "pre-commit":
            return f"config {key.removesuffix('.event')}"
    return None


def assert_pre_commit_registered(repo: Path) -> str:
    """Fail unless ``repo`` registers a pre-commit hook.

    Args:
        repo: a git work tree that a render with tasks wrote into.

    Returns:
        The registration, as :func:`pre_commit_registration` names it.

    Raises:
        AssertionError: ``repo`` registers no pre-commit hook.
    """
    registration = pre_commit_registration(repo)
    assert registration is not None, (
        f"prek install must register a pre-commit git hook in repo={repo}\n"
        f"The prek task's commands, run again there:\n{prek_task_report(repo)}"
    )
    return registration


def prek_task_report(repo: Path) -> str:
    """Run the prek task's commands in ``repo`` and say what each did.

    copier runs the task as one `&&` chain behind `|| true` (#257), so a
    failure inside it is silent and its output carries no command name.
    The commands run here one by one, in the task's order, and the first
    failure ends the run as `&&` would.

    Args:
        repo: the directory the task ran in.

    Returns:
        One block per command run: the command, its exit status, its
        stdout and its stderr.
    """
    blocks = []
    for command in PREK_TASK_COMMANDS:
        result = subprocess.run(
            shlex.split(command),
            cwd=repo,
            capture_output=True,
            text=True,
        )
        blocks.append(
            f"`{command}` exited {result.returncode}\n"
            f"stdout:\n{result.stdout}\n"
            f"stderr:\n{result.stderr}"
        )
        if result.returncode != 0:
            break
    return "\n".join(blocks)
