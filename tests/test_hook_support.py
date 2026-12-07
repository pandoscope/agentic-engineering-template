"""Where a repository registers its pre-commit hook (#353)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
import yaml

from tests.hook_support import (
    PREK_TASK_COMMANDS,
    assert_pre_commit_registered,
    pre_commit_registration,
)

PROJECT_ROOT = Path(__file__).parent.parent


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    _git(path, "init")
    return path


def test_a_hook_file_is_a_registration(repo: Path) -> None:
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\n")

    assert pre_commit_registration(repo) == f"file {hook}"


def test_a_config_hook_on_pre_commit_is_a_registration(repo: Path) -> None:
    _git(repo, "config", "--local", "hook.lint.event", "pre-commit")
    _git(repo, "config", "--local", "hook.lint.command", "true")

    assert pre_commit_registration(repo) == "config hook.lint"


def test_a_config_hook_on_another_event_is_none(repo: Path) -> None:
    _git(repo, "config", "--local", "hook.lint.event", "commit-msg")
    _git(repo, "config", "--local", "hook.lint.command", "true")

    assert pre_commit_registration(repo) is None


def test_a_fresh_repository_registers_nothing(repo: Path) -> None:
    assert pre_commit_registration(repo) is None


def test_a_directory_outside_git_is_an_error(tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()

    with pytest.raises(subprocess.CalledProcessError):
        pre_commit_registration(plain)


def test_the_assertion_returns_the_registration(repo: Path) -> None:
    _git(repo, "config", "--local", "hook.lint.event", "pre-commit")

    assert assert_pre_commit_registered(repo) == "config hook.lint"


def test_the_assertion_fails_without_a_registration(repo: Path) -> None:
    with pytest.raises(AssertionError, match="register a pre-commit git hook"):
        assert_pre_commit_registered(repo)


def test_the_reported_commands_are_the_prek_tasks_in_order() -> None:
    tasks = yaml.safe_load((PROJECT_ROOT / "copier.yml").read_text())["_tasks"]
    prek_tasks = [task for task in tasks if "prek install" in task]
    assert len(prek_tasks) == 1, f"expected one prek task in copier.yml: {prek_tasks}"
    task = prek_tasks[0]

    positions = [task.find(command) for command in PREK_TASK_COMMANDS]

    assert -1 not in positions, f"commands={PREK_TASK_COMMANDS} task={task!r}"
    assert positions == sorted(positions), (
        f"commands={PREK_TASK_COMMANDS} task={task!r}"
    )


@pytest.mark.xfail(strict=True, reason="red: #353")
def test_a_failing_prek_install_is_named_with_its_output(
    repo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    prek = bin_dir / "prek"
    prek.write_text("#!/bin/sh\necho prek-said-out\necho prek-said-err >&2\nexit 3\n")
    prek.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")

    with pytest.raises(AssertionError) as failure:
        assert_pre_commit_registered(repo)

    message = str(failure.value)
    assert "`prek install` exited 3" in message
    assert "prek-said-out" in message
    assert "prek-said-err" in message
