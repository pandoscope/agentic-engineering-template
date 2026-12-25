"""The rendered workflows cache what they install, per repository (#407)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from tests.render_support import render_answers

CACHE_ACTION = "actions/cache@"


def _steps(dst_path: Path, workflow: str, job: str) -> list[dict]:
    path = dst_path / ".github" / "workflows" / workflow
    return yaml.safe_load(path.read_text())["jobs"][job]["steps"]


def _cache_step(steps: list[dict]) -> dict:
    found = [step for step in steps if step.get("uses", "").startswith(CACHE_ACTION)]
    assert len(found) == 1, f"expected one {CACHE_ACTION} step in {steps}"
    return found[0]


def _run_step(steps: list[dict], command: str) -> dict:
    found = [step for step in steps if command in step.get("run", "")]
    assert len(found) == 1, f"expected one step running {command!r} in {steps}"
    return found[0]


@pytest.mark.xfail(strict=True)
def test_the_prek_job_restores_and_saves_the_prek_home(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """prek builds every hook environment on a run that finds none.
    A cache of prek's directory, keyed on the runner's system and on
    both hook configurations, brings them back.
    """
    dst_path = render_answers(tmp_path, base_answers, "prek-cache")
    steps = _steps(dst_path, "lint.yml", "prek")

    cache = _cache_step(steps)
    run = _run_step(steps, "prek run")

    assert re.fullmatch(rf"{CACHE_ACTION}[0-9a-f]{{40}}", cache["uses"])
    assert steps.index(cache) < steps.index(run)
    assert cache["with"]["path"] == run["env"]["PREK_HOME"]
    key = cache["with"]["key"]
    assert "${{ runner.os }}" in key
    assert "${{ runner.arch }}" in key
    hashed = "hashFiles('.pre-commit-config.yaml', '.pre-commit-config.local.yaml')"
    assert "${{ " + hashed + " }}" in key
    # A restore key would answer a changed configuration with an old cache.
    assert "restore-keys" not in cache["with"]
