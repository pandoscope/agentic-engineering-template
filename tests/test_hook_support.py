"""Where a repository registers its pre-commit hook (#353)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests.hook_support import assert_pre_commit_registered, pre_commit_registration


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    _git(path, "init")
    return path


@pytest.mark.xfail(strict=True, reason="red: #353")
def test_a_hook_file_is_a_registration(repo: Path) -> None:
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\n")

    assert pre_commit_registration(repo) == f"file {hook}"


@pytest.mark.xfail(strict=True, reason="red: #353")
def test_a_config_hook_on_pre_commit_is_a_registration(repo: Path) -> None:
    _git(repo, "config", "--local", "hook.lint.event", "pre-commit")
    _git(repo, "config", "--local", "hook.lint.command", "true")

    assert pre_commit_registration(repo) == "config hook.lint"


@pytest.mark.xfail(strict=True, reason="red: #353")
def test_a_config_hook_on_another_event_is_none(repo: Path) -> None:
    _git(repo, "config", "--local", "hook.lint.event", "commit-msg")
    _git(repo, "config", "--local", "hook.lint.command", "true")

    assert pre_commit_registration(repo) is None


@pytest.mark.xfail(strict=True, reason="red: #353")
def test_a_fresh_repository_registers_nothing(repo: Path) -> None:
    assert pre_commit_registration(repo) is None


@pytest.mark.xfail(strict=True, reason="red: #353")
def test_a_directory_outside_git_is_an_error(tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()

    with pytest.raises(subprocess.CalledProcessError):
        pre_commit_registration(plain)


@pytest.mark.xfail(strict=True, reason="red: #353")
def test_the_assertion_returns_the_registration(repo: Path) -> None:
    _git(repo, "config", "--local", "hook.lint.event", "pre-commit")

    assert assert_pre_commit_registered(repo) == "config hook.lint"


@pytest.mark.xfail(strict=True, reason="red: #353")
def test_the_assertion_fails_without_a_registration(repo: Path) -> None:
    with pytest.raises(AssertionError, match="register a pre-commit git hook"):
        assert_pre_commit_registered(repo)
