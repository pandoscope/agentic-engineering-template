"""The `aggregate` subcommand: every job of every pull_request-triggered
workflow on this head SHA succeeded (#137).
"""

import base64
import time

from tests.gate_support import (
    gate_aggregate,
)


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
    runs = {"wf/a.yml": {"id": 1, "status": "completed"}}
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


def test_all_green_run_passes():
    runs = {"wf/a.yml": {"id": 1, "status": "completed"}}
    jobs = {1: [{"name": "test", "conclusion": "success"}]}
    assert gate_aggregate.aggregate_verdict(["wf/a.yml"], runs, lambda i: jobs[i]) == (
        [],
        [],
    )


def test_own_run_judged_by_siblings_and_never_waits_for_itself():
    jobs = [
        {"name": "ci-ok", "status": "in_progress", "conclusion": None},
        {"name": "ticket", "status": "completed", "conclusion": "success"},
        {"name": "review answers", "status": "in_progress", "conclusion": None},
    ]
    pending, failures = gate_aggregate.own_verdict(jobs)
    assert len(pending) == 1 and failures == []
    jobs[2] = {"name": "review answers", "status": "completed", "conclusion": "failure"}
    pending, failures = gate_aggregate.own_verdict(jobs)
    assert pending == [] and len(failures) == 1


def test_own_workflow_path_is_static_never_listed():
    """A review-event re-run is invisible to an event=pull_request run
    listing, so the gate's own path must come from GITHUB_WORKFLOW_REF —
    a lookup through the listing misses itself and judges its own
    workflow by a sibling run the concurrency group already cancelled.
    """
    ref = "o/r/.github/workflows/ci-ok.yml@refs/pull/146/merge"
    assert gate_aggregate.own_workflow_path(ref, "o/r") == ".github/workflows/ci-ok.yml"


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


def run_verdict(monkeypatch, forge):
    """Run the `aggregate` verb once against `forge`; any wait fails."""
    for key, value in {
        "GH_TOKEN": "t",
        "GITHUB_REPOSITORY": "o/r",
        "HEAD_SHA": "abc",
        "GITHUB_RUN_ID": "77",
    }.items():
        monkeypatch.setenv(key, value)
    for door in ("fetch", "paginate", "post_json"):
        monkeypatch.setattr(gate_aggregate, door, getattr(forge, door))

    def no_wait(seconds):
        raise AssertionError(f"the verdict waited {seconds}s")

    monkeypatch.setattr(time, "sleep", no_wait)
    return gate_aggregate.run_aggregate()


def test_a_run_in_flight_writes_pending_and_the_verdict_returns_at_once(
    monkeypatch,
):
    forge = FakeForge(
        runs=[{"id": 1, "path": ".github/workflows/ci.yml", "status": "in_progress"}],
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
        runs=[{"id": 1, "path": ".github/workflows/ci.yml", "status": "completed"}],
        jobs={1: [{"name": "test", "conclusion": "success"}]},
    )
    assert run_verdict(monkeypatch, forge) == 0
    assert [body["state"] for _, body in forge.statuses] == ["success"]


def test_a_red_job_writes_failure_and_names_it_in_the_log(monkeypatch, capsys):
    forge = FakeForge(
        runs=[{"id": 1, "path": ".github/workflows/ci.yml", "status": "completed"}],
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
        runs=[{"id": 1, "path": ".github/workflows/ci.yml", "status": "completed"}],
        jobs={1: [{"name": "test", "conclusion": "success"}]},
        files={
            ".github/workflows/ci.yml": WORKFLOW,
            ".github/workflows/added.yml": WORKFLOW,
            ".github/workflows/notes.md": "not a workflow",
        },
    )
    assert run_verdict(monkeypatch, forge) == 0
    [(_, body)] = forge.statuses
    assert body["state"] == "pending"
    assert "added.yml" in body["description"]
    assert "gone.yml" not in body["description"]
