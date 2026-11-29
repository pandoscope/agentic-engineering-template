"""The lint workflow's template-drift job, run against a fake checkout (#256).

The job recopies the stamped ref, prunes the glossary and fails on any
difference. When the only differences are term files the prune
deleted, the template is not what differs: the repo carries terms it no
longer links (a trimmed README index, say), and the fix is the prune.
The step's script runs here as the runner runs it, with `uvx` stubbed
so the recopy changes nothing and the repo's prune script stubbed to
delete what a real prune would.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
import yaml

from tests.render_support import render_answers

STEP = "Recopy the stamped template version and diff"
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]


def _drift_script(tmp_path: Path, answers: dict[str, str]) -> str:
    dst = render_answers(tmp_path, answers, "rendered")
    workflow = yaml.safe_load((dst / ".github" / "workflows" / "lint.yml").read_text())
    (step,) = [
        step
        for step in workflow["jobs"]["template-drift"]["steps"]
        if step.get("name") == STEP
    ]
    return step["run"]


def _checkout(tmp_path: Path, prune: str) -> Path:
    repo = tmp_path / "checkout"
    (repo / "docs" / "glossary").mkdir(parents=True)
    (repo / "docs" / "glossary" / "orphan.md").write_text("# Orphan\n")
    (repo / "AGENTS.md").write_text("# Agents\n")
    (repo / ".copier-answers.agentic.yml").write_text("_commit: v9.9.9\n")
    (repo / "scripts" / "ci").mkdir(parents=True)
    (repo / "scripts" / "ci" / "prune_glossary.sh").write_text(prune)
    subprocess.run([*GIT, "init", "-q"], cwd=repo, check=True)
    subprocess.run([*GIT, "add", "-A"], cwd=repo, check=True)
    subprocess.run(
        [*GIT, "-c", "commit.gpgsign=false", "commit", "-qm", "fixture"],
        cwd=repo,
        check=True,
    )
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "uvx").write_text("#!/usr/bin/env bash\nexit 0\n")
    (bin_dir / "uvx").chmod(0o755)
    return repo


def _run(tmp_path: Path, repo: Path, script: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}"}
    return subprocess.run(
        ["bash", "-c", script], cwd=repo, env=env, capture_output=True, text=True
    )


@pytest.mark.xfail(strict=True, reason="#256: the job blames the template")
def test_pruned_terms_alone_point_at_the_prune(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    script = _drift_script(tmp_path, base_answers)
    repo = _checkout(tmp_path, "rm docs/glossary/orphan.md\n")

    result = _run(tmp_path, repo, script)

    assert result.returncode == 1
    assert "scripts/ci/prune_glossary.sh" in result.stdout
    assert "Vendored files differ" not in result.stdout


def test_any_other_difference_still_blames_the_vendored_files(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    script = _drift_script(tmp_path, base_answers)
    repo = _checkout(tmp_path, "rm docs/glossary/orphan.md\necho edited >> AGENTS.md\n")

    result = _run(tmp_path, repo, script)

    assert result.returncode == 1
    assert "Vendored files differ" in result.stdout
