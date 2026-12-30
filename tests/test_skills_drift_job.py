"""The drift job fails a repository whose vendored skill is stale (#328)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
import yaml

from tests.render_support import render_answers

STEP = "Every vendored skill matches skills-lock.json"


def _steps(repo: Path) -> list[dict]:
    lint = yaml.safe_load((repo / ".github" / "workflows" / "lint.yml").read_text())
    return lint["jobs"]["template-drift"]["steps"]


@pytest.mark.xfail(strict=True)
@pytest.mark.parametrize("precommit", ["prek", "none"])
def test_the_drift_job_fails_on_a_stale_skill_and_says_how_to_install(
    tmp_path: Path, base_answers: dict[str, str], precommit: str
) -> None:
    answers = {**base_answers, "agentic_precommit": precommit}
    repo = render_answers(tmp_path, answers, "consumer")
    skill = repo / ".agents" / "skills" / "grilling"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("An older version.\n")

    (step,) = [step for step in _steps(repo) if step.get("name") == STEP]
    result = subprocess.run(
        ["bash", "-c", step["run"]], cwd=repo, capture_output=True, text=True
    )

    assert result.returncode == 1
    assert "grilling: .agents/skills/grilling differs" in result.stdout
    assert (
        "npx skills@1.7.6 experimental_install --frozen-lockfile --force"
        in result.stdout
    )


@pytest.mark.xfail(strict=True)
def test_the_drift_job_passes_when_every_skill_matches(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    repo = render_answers(tmp_path, base_answers, "consumer")
    (repo / "skills-lock.json").write_text(json.dumps({"version": 1, "skills": {}}))

    (step,) = [step for step in _steps(repo) if step.get("name") == STEP]
    result = subprocess.run(
        ["bash", "-c", step["run"]], cwd=repo, capture_output=True, text=True
    )

    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.xfail(strict=True)
def test_the_check_reads_the_commit_before_the_recopy_changes_the_lock(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    names = [
        step.get("name")
        for step in _steps(render_answers(tmp_path, base_answers, "consumer"))
    ]
    assert names.index(STEP) < names.index(
        "Recopy the stamped template version and diff"
    )
