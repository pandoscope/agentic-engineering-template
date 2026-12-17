"""A copy followed by an update at the same template ref changes nothing (#423).

The CI job "Conflict detection (copier update)" stamps a fixture and then
updates it against the same ref; any path the update leaves dirty fails it.
The skills lock pins a content hash per skill and no ref, so the copy's
`npx skills … --no-frozen-lockfile` task installs each source's default
branch and records that content's hash. When the template's lock carries a
stale hash, the copy records the new one and the update renders the old one:
measured on #421, where pandoscope/skills#408 had rewritten `grilling`.

This test runs that path in the suite, tasks included. Needs the network.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import copier

PROJECT_ROOT = Path(__file__).parent.parent
ANSWERS_FILE = ".copier-answers.agentic.yml"
# Host tools the post-render `_tasks` invoke.
HOST_TOOLS = ("git", "npx", "uvx", "prek")


def _git(dst_path: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=dst_path, check=True, capture_output=True, text=True
    ).stdout


def test_copy_then_update_at_the_same_ref_leaves_the_tree_clean(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """The update renders what the copy left, the skills lock included.

    Only the answers file may change: it records the resolved commit.
    """
    missing = [tool for tool in HOST_TOOLS if shutil.which(tool) is None]
    assert not missing, f"the update test needs host tools on PATH: {missing}"

    dst_path = tmp_path / "fixture"
    dst_path.mkdir()
    # The tasks run from the work tree's top level, as on a real first stamp.
    _git(dst_path, "init", "-q")
    copier.run_copy(
        src_path=str(PROJECT_ROOT),
        dst_path=dst_path,
        data=base_answers,
        defaults=True,
        unsafe=True,
        vcs_ref="HEAD",
    )
    _git(dst_path, "add", "-A")
    # The stamp's own hooks are not under test here.
    _git(dst_path, "commit", "-qm", "chore: generated fixture", "--no-verify")

    copier.run_update(
        dst_path=dst_path,
        data=base_answers,
        answers_file=ANSWERS_FILE,
        defaults=True,
        overwrite=True,
        unsafe=True,
        vcs_ref="HEAD",
    )

    rejects = sorted(str(p.relative_to(dst_path)) for p in dst_path.rglob("*.rej"))
    assert not rejects, f"the update left unresolved conflicts: {rejects}"
    dirty = [
        line
        for line in _git(dst_path, "status", "--porcelain").splitlines()
        if not line.endswith(f" {ANSWERS_FILE}")
    ]
    diff = _git(dst_path, "diff")
    assert not dirty, f"the update left the tree dirty: {dirty}\n{diff}"
