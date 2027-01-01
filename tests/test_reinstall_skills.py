"""Which repositories the reinstall of the locked skills acts on (#328).

`scripts/dev/reinstall_skills.sh` runs here with a stand-in for `npx` that
records its arguments. tests/test_update_reinstalls_skills.py runs the
real installer.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from tests.render_support import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "scripts" / "dev" / "reinstall_skills.sh"
INSTALL = "--yes skills@1.2.3 experimental_install --frozen-lockfile --force\n"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repository whose lock names two skills and that has neither.

    `own` is a skill of the repository that the lock does not name.
    """
    folder = tmp_path / "repo"
    (folder / ".agents" / "skills" / "own").mkdir(parents=True)
    lock = {"version": 1, "skills": {"alpha": {}, "beta": {}}}
    (folder / "skills-lock.json").write_text(json.dumps(lock))
    return folder


def _reinstall(repo: Path) -> tuple[subprocess.CompletedProcess[str], str]:
    """Run the reinstall; return its result and the installer's arguments."""
    programs = repo.parent / "programs"
    programs.mkdir()
    calls = repo.parent / "calls"
    calls.touch()
    (programs / "npx").write_text('#!/usr/bin/env bash\necho "$*" >> "$CALLS"\n')
    (programs / "npx").chmod(0o755)
    path = f"{programs}{os.pathsep}{os.environ['PATH']}"
    result = subprocess.run(
        ["bash", str(SCRIPT), "1.2.3"],
        cwd=repo,
        env={**os.environ, "PATH": path, "CALLS": str(calls)},
        capture_output=True,
        text=True,
    )
    return result, calls.read_text()


def test_a_repository_without_installed_skills_is_left_out(repo: Path) -> None:
    result, calls = _reinstall(repo)

    assert result.returncode == 0, result.stderr
    assert calls == ""
    assert result.stdout == (
        "reinstall_skills: no skill of skills-lock.json has a folder under "
        ".agents/skills; nothing to reinstall.\n"
    )


def test_one_installed_skill_brings_the_missing_one_too(repo: Path) -> None:
    """The installer runs for the whole lock, not for the installed skill."""
    (repo / ".agents" / "skills" / "alpha").mkdir()

    result, calls = _reinstall(repo)

    assert (result.returncode, result.stdout) == (0, ""), result.stderr
    assert calls == INSTALL


def test_a_lock_that_cannot_be_read_does_not_stop_the_update(repo: Path) -> None:
    """Copier would drop the whole update if its migration failed."""
    (repo / "skills-lock.json").write_text("<<<<<<< before updating\n")

    result, calls = _reinstall(repo)

    assert result.returncode == 0
    assert calls == INSTALL
    assert "cannot read skills-lock.json" in result.stderr
