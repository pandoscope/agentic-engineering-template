"""The merge bot and the gate re-run react to the completion of a CI gate
run, and run their one job only for a run that a pull request event
started (#434). `ci-ok` stays a job of the CI gate.

Each pin holds in the rendered template and in this repository's
stamp; the stores' merge bots are byte-identical to the template's
(test_gate_copies.py).
"""

import json
from pathlib import Path

import pytest
import yaml

from tests.gate_support import ROOT, gate_merge, gate_rerun
from tests.render_support import render_answers

WORKFLOWS = Path(".github") / "workflows"


@pytest.fixture(scope="module")
def rendered(tmp_path_factory) -> Path:
    answers = {
        "agentic_project_name": "Snake Farm",
        "agentic_project_description": "A sample Snake farming project.",
        "agentic_project_slug": "snake-farm",
        "agentic_precommit": "prek",
        "agentic_forge": "github",
        "agentic_repo_owner": "actions-user",
        "agentic_merge_approvers": "actions-user",
    }
    tmp_path = tmp_path_factory.mktemp("gate-workflows")
    return render_answers(tmp_path, answers, "react") / WORKFLOWS


@pytest.fixture(params=["rendered", "stamped"])
def workflows(request, rendered) -> Path:
    """The workflow directory of the rendered template, or this
    repository's own stamp."""
    if request.param == "rendered":
        return rendered
    return ROOT / WORKFLOWS


def load(path: Path) -> dict:
    return yaml.safe_load(path.read_text())


def triggers(workflow: dict) -> dict:
    """The `on:` mapping; YAML 1.1 reads a bare `on` key as True."""
    return workflow.get("on", workflow.get(True))


def the_job(workflow: dict) -> dict:
    [job] = workflow["jobs"].values()
    return job


def step_env(job: dict) -> dict:
    return next(step["env"] for step in job["steps"] if "run" in step)


def assert_reacts_to_gate_completions(workflow: dict, gate_name: str) -> None:
    """The workflow fires on `workflow_run` alone, for the completion of
    the CI gate, never cancels a job in flight, and runs its one job
    only for the events of `PR_EVENTS`."""
    on = triggers(workflow)
    assert list(on) == ["workflow_run"]
    assert on["workflow_run"] == {"workflows": [gate_name], "types": ["completed"]}
    assert workflow["concurrency"]["cancel-in-progress"] is False
    events = json.dumps(list(gate_rerun.PR_EVENTS), separators=(", ", ": "))
    assert the_job(workflow)["if"] == (
        f"contains(fromJSON('{events}'), github.event.workflow_run.event)"
    ), "the job runs for the events of PR_EVENTS, no other"


def test_the_merge_bot_fires_on_the_completion_of_a_gate_run(workflows):
    gate_name = load(workflows / "ci-ok.yml")["name"]
    workflow = load(workflows / "bot-merge.yml")
    assert_reacts_to_gate_completions(workflow, gate_name)
    env = step_env(the_job(workflow))
    assert env["GATE_RUN_ID"] == "${{ github.event.workflow_run.id }}"
    assert "HEAD_SHA" not in env
    assert "BOT_MERGE_TIMEOUT" not in env


def test_the_merge_bots_concurrency_group_is_the_runs_head_branch(workflows):
    """Two pull requests on one head commit sit on two branches. A group
    keyed by the commit would let one's pending job replace the
    other's, and that run's completion would go unjudged."""
    group = load(workflows / "bot-merge.yml")["concurrency"]["group"]
    assert "github.event.workflow_run.head_repository.full_name" in group
    assert "github.event.workflow_run.head_branch" in group
    assert "head_sha" not in group


def test_the_gate_rerun_fires_on_the_completion_of_a_gate_run(workflows):
    gate_name = load(workflows / "ci-ok.yml")["name"]
    workflow = load(workflows / "gate-rerun.yml")
    assert_reacts_to_gate_completions(workflow, gate_name)
    assert "github.event.workflow_run.head_sha" in workflow["concurrency"]["group"]
    env = step_env(the_job(workflow))
    assert env["HEAD_SHA"] == "${{ github.event.workflow_run.head_sha }}"
    assert env["GATE_WORKFLOW"] == ".github/workflows/ci-ok.yml"
    assert "GATE_RERUN_TIMEOUT" not in env


def test_ci_ok_stays_a_job_of_the_ci_gate(workflows):
    """The bot reads the job by the name the gate gives it; the job
    still runs the aggregate in the pull request's own gate run."""
    gate = load(workflows / "ci-ok.yml")
    jobs = {job["name"]: job for job in gate["jobs"].values()}
    ci_ok = jobs[gate_merge.GATE_JOB]
    assert ci_ok["steps"][-1]["run"] == "python3 scripts/ci/check_gate.py aggregate"
    assert "pull_request" in triggers(gate)
