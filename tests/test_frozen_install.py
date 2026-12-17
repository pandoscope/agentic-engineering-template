"""A render whose skills lock carries a tampered hash fails (#439).

The lock pins each skill to a commit and the hash the installer computes
for it, and the install task restores it frozen: a hash that does not
match what the pinned commit gives stops the render with the
installer's own message instead of rewriting the lock. This test
tampers one hash in a clone of the template and renders it, tasks
included. Needs the network.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import copier
import pytest
from copier.errors import TaskError

PROJECT_ROOT = Path(__file__).parent.parent
TEMPLATE_LOCK = Path("template/skills-lock.json.jinja")
# Host tools the post-render `_tasks` invoke.
HOST_TOOLS = ("git", "npx", "uvx", "prek")


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout


def _tampered_template(tmp_path: Path) -> Path:
    """Clone this repository's HEAD and flip the first hash of its lock."""
    source = tmp_path / "template-src"
    _git(tmp_path, "clone", "-q", str(PROJECT_ROOT), str(source))
    lock = source / TEMPLATE_LOCK
    text = lock.read_text()
    marker = '"computedHash": "'
    at = text.index(marker) + len(marker)
    flipped = "0" if text[at] != "0" else "1"
    lock.write_text(text[:at] + flipped + text[at + 1 :])
    _git(source, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "t")
    return source


def test_a_render_with_a_tampered_hash_fails(
    tmp_path: Path,
    base_answers: dict[str, str],
    capfd: pytest.CaptureFixture,
) -> None:
    missing = [tool for tool in HOST_TOOLS if shutil.which(tool) is None]
    assert not missing, f"the render test needs host tools on PATH: {missing}"

    dst_path = tmp_path / "fixture"
    dst_path.mkdir()
    _git(dst_path, "init", "-q")

    with pytest.raises(TaskError):
        copier.run_copy(
            src_path=str(_tampered_template(tmp_path)),
            dst_path=dst_path,
            data=base_answers,
            defaults=True,
            unsafe=True,
            vcs_ref="HEAD",
        )

    output = capfd.readouterr()
    assert "has changed since skills-lock.json was written" in (output.out + output.err)
