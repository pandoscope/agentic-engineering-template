"""The `aggregate` subcommand: every job of every pull_request-triggered
workflow on this head SHA succeeded (#137), written on the head as the
commit status `ci-ok` (#406).
"""

import base64
import time

import pytest

from tests.gate_support import (
    GATE_COPIES,
    ROOT,
    gate_aggregate,
    gate_copy,
)


@pytest.fixture(params=sorted(GATE_COPIES))
def copy(request):
    """The `gate_aggregate` module of each copy the gate ships in."""
    return gate_copy(request.param)["gate_aggregate"]


def test_pr_workflows_discovered_including_bare_on_and_yaml_1_1_on():
    assert gate_aggregate.expects_pr_run("on: [pull_request, push]\njobs: {}\n")
    assert gate_aggregate.expects_pr_run("on:\n  pull_request:\njobs: {}\n")
    assert gate_aggregate.expects_pr_run(
        "on:\n  pull_request:\n    types: [opened, synchronize]\njobs: {}\n"
    )


def test_narrow_types_and_other_triggers_are_not_awaited():
    assert not gate_aggregate.expects_pr_run(
        "on:\n  pull_request:\n    types: [opened]\njobs: {}\n"
    )
    assert not gate_aggregate.expects_pr_run(
        "on:\n  schedule:\n    - cron: '0 0 * * 0'\njobs: {}\n"
    )


def test_red_dependency_makes_the_gate_red_and_skipped_is_not_passed():
    runs = {"wf/a.yml": {"id": 1, "status": "completed", "conclusion": "failure"}}
    jobs = {
        1: [
            {"name": "test", "conclusion": "failure"},
            {"name": "lint", "conclusion": "skipped"},
        ]
    }
    pending, failures = gate_aggregate.aggregate_verdict(
        ["wf/a.yml"], runs, lambda i: jobs[i]
    )
    assert pending == [] and len(failures) == 2


def test_missing_or_running_workflows_are_pending_not_failed():
    runs = {"wf/a.yml": {"id": 1, "status": "in_progress"}}
    pending, failures = gate_aggregate.aggregate_verdict(
        ["wf/a.yml", "wf/b.yml"], runs, lambda i: []
    )
    assert len(pending) == 2 and failures == []


def test_a_workflow_without_a_run_fails_once_every_run_at_the_head_completed(copy):
    """A paths or branches filter that does not match leaves a PR
    workflow without a run at the head. Once every other awaited run has
    completed, no later completion comes to judge again, so the verdict
    ends red at once and names the workflow without a run."""
    runs = {"wf/a.yml": {"id": 1, "status": "completed", "conclusion": "success"}}
    jobs = {1: [{"name": "test", "conclusion": "success"}]}
    pending, failures = copy.aggregate_verdict(
        ["wf/a.yml", "wf/b.yml", "wf/c.yml"], runs, lambda i: jobs[i]
    )
    assert pending == []
    assert len(failures) == 2
    assert failures[0].startswith("wf/b.yml: ")
    assert failures[1].startswith("wf/c.yml: ")
    assert all("paths or branches filter" in failure for failure in failures)


@pytest.mark.parametrize("status", ["queued", "in_progress", "requested", "waiting"])
def test_a_workflow_without_a_run_stays_pending_while_a_run_is_in_flight(copy, status):
    """The first events at a head arrive before every run exists, so a
    workflow without a run waits while any awaited run is unfinished."""
    runs = {
        "wf/a.yml": {"id": 1, "status": "completed", "conclusion": "success"},
        "wf/b.yml": {"id": 2, "status": status},
    }
    jobs = {1: [{"name": "test", "conclusion": "success"}]}
    pending, failures = copy.aggregate_verdict(
        ["wf/a.yml", "wf/b.yml", "wf/c.yml"], runs, lambda i: jobs[i]
    )
    assert failures == []
    assert [item.split(":")[0] for item in pending] == ["wf/b.yml", "wf/c.yml"]


def test_a_later_run_of_the_workflow_without_one_turns_the_head_green(copy):
    """The red verdict for a missing run is not sticky: once that
    workflow runs at the head and succeeds, the next judgement is green."""
    jobs = {
        1: [{"name": "test", "conclusion": "success"}],
        2: [{"name": "docs", "conclusion": "success"}],
    }
    expected = ["wf/a.yml", "wf/b.yml"]
    before = {"wf/a.yml": {"id": 1, "status": "completed", "conclusion": "success"}}
    after = {
        **before,
        "wf/b.yml": {"id": 2, "status": "completed", "conclusion": "success"},
    }
    assert copy.aggregate_verdict(expected, before, lambda i: jobs[i])[1]
    assert copy.aggregate_verdict(expected, after, lambda i: jobs[i]) == ([], [])


def test_all_green_run_passes():
    runs = {"wf/a.yml": {"id": 1, "status": "completed", "conclusion": "success"}}
    jobs = {1: [{"name": "test", "conclusion": "success"}]}
    assert gate_aggregate.aggregate_verdict(["wf/a.yml"], runs, lambda i: jobs[i]) == (
        [],
        [],
    )


# #406: the aggregate judges once and writes `ci-ok` as a commit status
# on the head. It never holds a runner while it waits for other runs.


def test_the_newest_run_per_workflow_holds_the_verdict_whatever_its_event():
    listed = [
        {"id": 2, "path": "wf/a.yml", "event": "pull_request_review"},
        {"id": 1, "path": "wf/a.yml", "event": "pull_request"},
        {"id": 3, "path": "wf/b.yml", "event": "pull_request"},
    ]
    runs = gate_aggregate.newest_runs(listed)
    assert {path: run["id"] for path, run in runs.items()} == {
        "wf/a.yml": 2,
        "wf/b.yml": 3,
    }


def test_no_runs_have_no_newest_run():
    assert gate_aggregate.newest_runs([]) == {}


def test_a_failure_makes_the_status_red_whatever_is_pending():
    status = gate_aggregate.commit_status(["wf/b.yml: run 2 is queued"], ["f1", "f2"])
    assert status["state"] == "failure"
    assert status["description"].startswith("f1")
    assert "1 more" in status["description"]


def test_anything_pending_makes_the_status_pending():
    status = gate_aggregate.commit_status(["wf/b.yml: run 2 is queued"], [])
    assert status == {"state": "pending", "description": "wf/b.yml: run 2 is queued"}


def test_nothing_pending_and_no_failure_makes_the_status_green():
    status = gate_aggregate.commit_status([], [])
    assert status["state"] == "success"
    assert status["description"]


def test_a_long_description_is_cut_to_what_github_accepts():
    """GitHub refuses a status whose description runs past 140
    characters, and the whole verdict would then go unwritten."""
    status = gate_aggregate.commit_status([], ["x" * 300, "y"])
    assert len(status["description"]) <= 140
    assert status["description"].endswith("…")


WORKFLOW = "on:\n  pull_request:\njobs: {}\n"

# A completed, green run of the head's one PR workflow, which a
# pull_request event started.
PR_RUN = {
    "id": 1,
    "path": ".github/workflows/ci.yml",
    "status": "completed",
    "conclusion": "success",
    "event": "pull_request",
}


class FakeForge:
    """The API doors the verdict uses, over one head `abc` of repo o/r."""

    def __init__(self, runs, jobs, files=None):
        self.runs = runs
        self.jobs = jobs
        self.files = files or {".github/workflows/ci.yml": WORKFLOW}
        self.statuses = []

    def fetch(self, path, token):
        if path == "/repos/o/r/contents/.github/workflows?ref=abc":
            return [
                {"name": name.rsplit("/", 1)[1], "path": name} for name in self.files
            ]
        for name, text in self.files.items():
            if path == f"/repos/o/r/contents/{name}?ref=abc":
                return {"content": base64.b64encode(text.encode()).decode()}
        raise AssertionError(f"unexpected fetch {path}")

    def paginate(self, path, token, key=None):
        if path == "/repos/o/r/actions/runs?head_sha=abc":
            return self.runs
        prefix = "/repos/o/r/actions/runs/"
        assert path.startswith(prefix) and path.endswith("/jobs"), path
        return self.jobs[int(path[len(prefix) : -len("/jobs")])]

    def post_json(self, path, body, token):
        self.statuses.append((path, body))
        return 201


def run_verdict(monkeypatch, forge, module=gate_aggregate):
    """Run `module`'s `aggregate` verb once against `forge`; any wait fails."""
    for key, value in {
        "GH_TOKEN": "t",
        "GITHUB_REPOSITORY": "o/r",
        "HEAD_SHA": "abc",
        "GITHUB_RUN_ID": "77",
    }.items():
        monkeypatch.setenv(key, value)
    for door in ("fetch", "paginate", "post_json"):
        monkeypatch.setattr(module, door, getattr(forge, door))

    def no_wait(seconds):
        raise AssertionError(f"the verdict waited {seconds}s")

    monkeypatch.setattr(time, "sleep", no_wait)
    return module.run_aggregate()


def test_a_run_in_flight_writes_pending_and_the_verdict_returns_at_once(
    monkeypatch,
):
    forge = FakeForge(
        runs=[{**PR_RUN, "status": "in_progress", "conclusion": None}],
        jobs={},
    )
    assert run_verdict(monkeypatch, forge) == 0
    [(path, body)] = forge.statuses
    assert path == "/repos/o/r/statuses/abc"
    assert body["context"] == "ci-ok"
    assert body["state"] == "pending"
    assert body["target_url"].endswith("/o/r/actions/runs/77")


def test_the_last_run_to_finish_green_writes_success(monkeypatch):
    forge = FakeForge(
        runs=[
            {
                "id": 1,
                "path": ".github/workflows/ci.yml",
                "event": "pull_request",
                "status": "completed",
                "conclusion": "success",
            }
        ],
        jobs={1: [{"name": "test", "conclusion": "success"}]},
    )
    assert run_verdict(monkeypatch, forge) == 0
    assert [body["state"] for _, body in forge.statuses] == ["success"]


def test_a_red_job_writes_failure_and_names_it_in_the_log(monkeypatch, capsys):
    forge = FakeForge(
        runs=[
            {
                "id": 1,
                "path": ".github/workflows/ci.yml",
                "event": "pull_request",
                "status": "completed",
                "conclusion": "failure",
            }
        ],
        jobs={1: [{"name": "test", "conclusion": "failure"}]},
    )
    assert run_verdict(monkeypatch, forge) == 0
    assert [body["state"] for _, body in forge.statuses] == ["failure"]
    assert "::error::.github/workflows/ci.yml: job 'test'" in capsys.readouterr().out


def test_the_awaited_workflows_are_the_heads_not_the_checkouts(monkeypatch, tmp_path):
    """ci-verdict.yml runs on a workflow_run event, which checks out the
    default branch. A workflow that the head adds is awaited all the
    same, and one that only the checkout carries is not."""
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "gone.yml").write_text(WORKFLOW)
    monkeypatch.chdir(tmp_path)
    forge = FakeForge(
        runs=[
            {
                "id": 1,
                "path": ".github/workflows/ci.yml",
                "event": "pull_request",
                "status": "completed",
                "conclusion": "success",
            }
        ],
        jobs={1: [{"name": "test", "conclusion": "success"}]},
        files={
            ".github/workflows/ci.yml": WORKFLOW,
            ".github/workflows/added.yml": WORKFLOW,
            ".github/workflows/notes.md": "not a workflow",
        },
    )
    assert run_verdict(monkeypatch, forge) == 0
    [(_, body)] = forge.statuses
    assert body["state"] == "failure"
    assert "added.yml" in body["description"]
    assert "gone.yml" not in body["description"]


FILTERED = "on:\n  pull_request:\n    paths: ['docs/**']\njobs: {}\n"


def test_a_filtered_workflow_without_a_run_writes_failure_at_once(
    monkeypatch, capsys, copy
):
    """The head's other runs have all completed green; the filtered
    workflow never ran. `ci-ok` turns red on this judgement, names the
    workflow and the likely filter, and nothing waits."""
    forge = FakeForge(
        runs=[
            {
                "id": 1,
                "path": ".github/workflows/ci.yml",
                "event": "pull_request",
                "status": "completed",
                "conclusion": "success",
            }
        ],
        jobs={1: [{"name": "test", "conclusion": "success"}]},
        files={
            ".github/workflows/ci.yml": WORKFLOW,
            ".github/workflows/docs.yml": FILTERED,
        },
    )
    assert run_verdict(monkeypatch, forge, copy) == 0
    [(_, body)] = forge.statuses
    assert body["state"] == "failure"
    assert body["description"].startswith(".github/workflows/docs.yml: ")
    assert "::error::.github/workflows/docs.yml: " in capsys.readouterr().out


def test_a_filtered_workflow_stays_pending_while_a_run_is_in_flight(monkeypatch, copy):
    forge = FakeForge(
        runs=[{**PR_RUN, "status": "queued", "conclusion": None}],
        jobs={},
        files={
            ".github/workflows/ci.yml": WORKFLOW,
            ".github/workflows/docs.yml": FILTERED,
        },
    )
    assert run_verdict(monkeypatch, forge, copy) == 0
    [(_, body)] = forge.statuses
    assert body["state"] == "pending"


GITHUB = "{% if agentic_forge == 'github' %}.github{% endif %}"
VERDICT_WORKFLOWS = (
    ROOT / ".github" / "workflows" / "ci-verdict.yml",
    ROOT / "template" / GITHUB / "workflows" / "ci-verdict.yml.jinja",
    ROOT / "decision-memory" / ".github" / "workflows" / "ci-verdict.yml.jinja",
    ROOT / "evidence-memory" / ".github" / "workflows" / "ci-verdict.yml.jinja",
)


@pytest.mark.parametrize(
    "path", VERDICT_WORKFLOWS, ids=lambda p: p.parent.parent.parent.name
)
def test_the_verdict_header_says_when_a_workflow_without_a_run_turns_red(path):
    """The header's account of pending names the one case that ends
    without a run: a workflow a paths or branches filter skipped."""
    header = " ".join(
        line.lstrip("# ")
        for line in path.read_text().splitlines()
        if line.startswith("#")
    )
    assert "paths or branches filter" in header
    assert "every run at the head has completed" in header


# A pull request from a fork by a first-time contributor has its runs
# held for approval: each completes at once with the conclusion
# `action_required` and no jobs. Only a run's own conclusion of success
# makes it green, never the absence of a failed job.

HELD = {**PR_RUN, "conclusion": "action_required"}


def test_a_fork_head_held_for_approval_writes_pending_not_success(
    monkeypatch, capsys, copy
):
    forge = FakeForge(runs=[HELD], jobs={1: []})
    assert run_verdict(monkeypatch, forge, copy) == 0
    [(_, body)] = forge.statuses
    assert body["state"] == "pending"
    assert "wait for approval" in body["description"]
    assert "::error::" not in capsys.readouterr().out


def test_a_held_run_comes_first_in_the_pending_description(copy):
    runs = {
        "wf/a.yml": {"id": 1, "status": "in_progress"},
        "wf/b.yml": {**HELD, "id": 2},
    }
    pending, failures = copy.aggregate_verdict(
        ["wf/a.yml", "wf/b.yml"], runs, lambda i: []
    )
    assert failures == []
    assert pending[0].startswith("wf/b.yml: ")
    assert "wait for approval" in copy.commit_status(pending, failures)["description"]


def test_a_workflow_without_a_run_stays_pending_while_a_run_is_held(copy):
    """A held run completes once it is approved and runs, and that
    completion judges again, so a missing run is not yet a failure."""
    runs = {"wf/a.yml": {**HELD}}
    pending, failures = copy.aggregate_verdict(
        ["wf/a.yml", "wf/b.yml"], runs, lambda i: []
    )
    assert failures == []
    assert [item.split(":")[0] for item in pending] == ["wf/a.yml", "wf/b.yml"]


NOT_SUCCESS = [
    "cancelled",
    "timed_out",
    "startup_failure",
    "stale",
    "failure",
    "neutral",
    "skipped",
]


@pytest.mark.parametrize("conclusion", NOT_SUCCESS)
def test_a_run_that_did_not_succeed_writes_failure_whatever_its_jobs(
    monkeypatch, copy, conclusion
):
    """No job of the run failed, yet the run did not succeed: a run cut
    off before its jobs started shows none of them red."""
    forge = FakeForge(
        runs=[{**HELD, "conclusion": conclusion}],
        jobs={1: [{"name": "test", "conclusion": "success"}]},
    )
    assert run_verdict(monkeypatch, forge, copy) == 0
    [(_, body)] = forge.statuses
    assert body["state"] == "failure"
    assert f"concluded {conclusion}" in body["description"]


@pytest.mark.parametrize("conclusion", NOT_SUCCESS)
def test_a_newer_run_of_the_workflow_supersedes_one_that_did_not_succeed(
    monkeypatch, copy, conclusion
):
    forge = FakeForge(
        runs=[
            {**HELD, "conclusion": conclusion},
            {**HELD, "id": 2, "conclusion": "success"},
        ],
        jobs={2: [{"name": "test", "conclusion": "success"}]},
    )
    assert run_verdict(monkeypatch, forge, copy) == 0
    assert [body["state"] for _, body in forge.statuses] == ["success"]


def test_a_completed_run_without_jobs_is_never_green(monkeypatch, copy):
    forge = FakeForge(runs=[{**HELD, "conclusion": "success"}], jobs={1: []})
    assert run_verdict(monkeypatch, forge, copy) == 0
    [(_, body)] = forge.statuses
    assert body["state"] == "failure"
    assert "no jobs" in body["description"]


# A workflow on `[push, pull_request]` gets two runs at a same-repository
# pull request's head. Only runs that a pull request event started are
# judged: the verdict wakes on those alone, and the push run's
# completion starts none, so judging it would leave ci-ok pending.

PUSH_RUN = {**PR_RUN, "id": 2, "event": "push"}


def test_runs_of_other_events_hold_no_verdict():
    listed = [PR_RUN, {**PUSH_RUN, "status": "in_progress"}]
    assert gate_aggregate.newest_runs(listed) == {PR_RUN["path"]: PR_RUN}


def test_a_push_run_that_finishes_last_leaves_the_verdict_to_the_pr_run(
    monkeypatch, copy
):
    """The pull_request run completed green; the push run of the same
    workflow, newer, is still in flight and its completion will start no
    verdict. ci-ok turns green now."""
    forge = FakeForge(
        runs=[PR_RUN, {**PUSH_RUN, "status": "in_progress", "conclusion": None}],
        jobs={1: [{"name": "test", "conclusion": "success"}]},
    )
    assert run_verdict(monkeypatch, forge, copy) == 0
    assert [body["state"] for _, body in forge.statuses] == ["success"]


def test_a_red_push_run_does_not_turn_a_green_pr_head_red(monkeypatch, copy):
    forge = FakeForge(
        runs=[PR_RUN, {**PUSH_RUN, "conclusion": "failure"}],
        jobs={
            1: [{"name": "test", "conclusion": "success"}],
            2: [{"name": "test", "conclusion": "failure"}],
        },
    )
    assert run_verdict(monkeypatch, forge, copy) == 0
    assert [body["state"] for _, body in forge.statuses] == ["success"]


def test_a_push_to_a_branch_without_a_pull_request_writes_no_ci_ok(
    monkeypatch, capsys, copy
):
    """No pull request event ran at the head, so it is no pull request's
    head: the verdict writes nothing and says so."""
    forge = FakeForge(
        runs=[{**PUSH_RUN, "status": "in_progress", "conclusion": None}], jobs={}
    )
    assert run_verdict(monkeypatch, forge, copy) == 0
    assert forge.statuses == []
    assert "no run of a pull request event" in capsys.readouterr().out
