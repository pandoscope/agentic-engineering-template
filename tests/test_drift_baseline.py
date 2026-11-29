"""scripts/ci/drift_baseline.sh seeds a repo's drift baseline once (#269).

The drift hook fails on every finding a repo carries the day it
arrives. The seed grandfathers them: the script writes
`.drift-baseline.json` when the file is missing and leaves an existing
one alone, so only a committed `--write-baseline` ever shrinks it. The
copier task and the template-update workflow both run it.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.render_support import PROJECT_ROOT, render_answers
from tests.test_prune_glossary import _git, _pin

SCRIPT = PROJECT_ROOT / "template" / "scripts" / "ci" / "drift_baseline.sh"
BASELINE = ".drift-baseline.json"


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    for name in ("README.md", "AGENTS.md"):
        shutil.copy2(PROJECT_ROOT / name, repo / name)
    shutil.copytree(PROJECT_ROOT / "docs", repo / "docs")
    (repo / "scripts" / "ci").mkdir(parents=True)
    shutil.copy2(SCRIPT, repo / "scripts" / "ci" / SCRIPT.name)
    (repo / "scripts" / "ci" / "disambiguate-version").write_text(f"{_pin()}\n")
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "fixture")
    return repo


def _seed(repo: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", "scripts/ci/drift_baseline.sh"],
        cwd=repo,
        capture_output=True,
        text=True,
    )


@pytest.fixture(autouse=True)
def _needs_uvx() -> None:
    if shutil.which("uvx") is None:
        pytest.skip("the seed runs disambiguate through uvx")


def test_a_missing_baseline_is_written_from_the_current_findings(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)

    result = _seed(repo)

    assert result.returncode == 0, result.stderr
    baseline = json.loads((repo / BASELINE).read_text())
    assert baseline["version"] == 1
    assert isinstance(baseline["findings"], list)


def test_an_existing_baseline_is_left_alone(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    sentinel = '{"version": 1, "findings": ["README.md:unlinked-term:sentinel"]}\n'
    (repo / BASELINE).write_text(sentinel)

    result = _seed(repo)

    assert result.returncode == 0, result.stderr
    assert (repo / BASELINE).read_text() == sentinel


@pytest.mark.xfail(strict=True, reason="#256: the seed runs on outside a work tree")
def test_outside_a_git_work_tree_the_seed_says_so_and_writes_nothing(
    tmp_path: Path,
) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    shutil.copytree(PROJECT_ROOT / "docs", plain / "docs")
    (plain / "scripts" / "ci").mkdir(parents=True)
    shutil.copy2(SCRIPT, plain / "scripts" / "ci" / SCRIPT.name)
    (plain / "scripts" / "ci" / "disambiguate-version").write_text(f"{_pin()}\n")
    (plain / "README.md").write_text("# Plain\n")

    result = subprocess.run(
        ["bash", "scripts/ci/drift_baseline.sh"],
        cwd=plain,
        capture_output=True,
        text=True,
        env={**os.environ, "GIT_CEILING_DIRECTORIES": str(tmp_path)},
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().splitlines() == [
        "drift_baseline: not inside a git work tree, nothing to seed"
    ]
    assert not (plain / BASELINE).exists()


def test_the_stamped_seed_is_not_executable(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    """Same rule as #249: `copier update` writes a new file 100644 whatever
    mode the template committed, so a 100755 source makes every
    consumer's drift check see a mode flip. The task and the update
    workflow run the seed through `bash`, so the bit does nothing.
    """
    dst_path = render_answers(tmp_path, base_answers, "seed-mode")
    seed = dst_path / "scripts" / "ci" / "drift_baseline.sh"
    assert not seed.stat().st_mode & 0o111, (
        "drift_baseline.sh must not be executable — copier update cannot carry the bit"
    )
