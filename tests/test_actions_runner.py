"""The `agentic_actions_runner` answer reaches every rendered workflow (#400)."""

from __future__ import annotations

from pathlib import Path

import yaml

from tests.render_support import render_answers


def test_every_rendered_job_runs_on_the_answered_runner(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """A workflow copied verbatim keeps `ubuntu-latest` whatever the
    answer says: gate-rerun.yml did, while its siblings rendered the
    answer. Checking every job of every rendered workflow catches the
    next one.
    """
    answers = {**base_answers, "agentic_actions_runner": "own-runner-label"}
    dst_path = render_answers(tmp_path, answers, "runner-github")

    workflows = sorted((dst_path / ".github" / "workflows").glob("*.yml"))
    assert workflows, "no rendered workflows found"
    for path in workflows:
        workflow = yaml.safe_load(path.read_text())
        for name, job in workflow.get("jobs", {}).items():
            if "uses" in job:  # a reusable-workflow call has no runner
                continue
            assert job.get("runs-on") == "own-runner-label", (path.name, name)
