"""The docstring form of the stamped Python scripts (#485).

A stamped repo cannot edit these files, and some repos turn on D213 and
D413, which this repo's own ruff configuration leaves off.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from tests.render_support import PROJECT_ROOT


def _ruff_rev() -> str:
    """The ruff version this repo's own prek hook pins.

    Raises:
        AssertionError: the config has no ruff repo entry.
    """
    config = (PROJECT_ROOT / ".pre-commit-config.yaml").read_text()
    match = re.search(r"astral-sh/ruff-pre-commit\n\s+rev: v(\S+)", config)
    assert match, "no ruff hook in .pre-commit-config.yaml"
    return match.group(1)


def _scripts_outside_ci(repo: Path) -> list[str]:
    """The Python files of `repo` outside `scripts/ci`, relative to it.

    Repositories exclude `scripts/ci` from ruff themselves.
    """
    paths = (path.relative_to(repo) for path in repo.rglob("*.py"))
    return sorted(
        path.as_posix() for path in paths if not path.is_relative_to("scripts/ci")
    )


@pytest.mark.xfail(strict=True, reason="red: check_shared_glossary.py breaks both")
def test_stamped_scripts_pass_the_stricter_docstring_rules(render_project) -> None:
    repo = render_project()
    scripts = _scripts_outside_ci(repo)
    assert "scripts/check_shared_glossary.py" in scripts

    result = subprocess.run(
        [
            "uvx",
            f"ruff@{_ruff_rev()}",
            "check",
            "--isolated",
            "--select=D213,D413",
            "--output-format=concise",
            *scripts,
        ],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
