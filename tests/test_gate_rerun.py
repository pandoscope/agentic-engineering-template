"""The `rerun` subcommand: stale non-green gate runs on this head SHA
are the ones re-run in place (#190).
"""

import json
import time

import pytest

from tests.gate_support import (
    GATE_COPIES,
    gate_copy,
    gate_rerun,
)


def gate_run(run_id, path=".github/workflows/ci-ok.yml", **overrides):
    """A gate run whose latest attempt started at minute `run_id` and
    was last updated half a minute later."""
    run = {
        "id": run_id,
        "path": path,
        "status": "completed",
        "conclusion": "failure",
        "event": "pull_request",
        "run_started_at": f"2026-01-01T00:{run_id:02d}:00Z",
        "updated_at": f"2026-01-01T00:{run_id:02d}:30Z",
    }
    run.update(overrides)
    return run


def test_stale_gate_runs_are_completed_non_green_gate_runs_oldest_first():
    runs = [
        gate_run(3, conclusion="success"),
        gate_run(2, conclusion="cancelled"),
        gate_run(5),
        gate_run(4, path=".github/workflows/ci.yml"),
    ]
    stale = gate_rerun.stale_gate_runs(runs, ".github/workflows/ci-ok.yml")
    assert [run["id"] for run in stale] == [2, 5]


def test_a_skipped_gate_run_is_not_stale():
    """`skipped` passes required-check evaluation, so there is no red
    to supersede — re-running it would only spend Actions minutes."""
    runs = [gate_run(1, conclusion="skipped")]
    assert gate_rerun.stale_gate_runs(runs, ".github/workflows/ci-ok.yml") == []


def test_an_in_flight_gate_run_is_not_stale_and_reports_as_busy():
    """A queued or running gate run is about to publish the current
    verdict — re-running under it would race the concurrency group and
    cancel it, which is the failure mode the separate workflow exists
    to avoid (#190)."""
    runs = [
        gate_run(1, status="in_progress", conclusion=None),
        gate_run(2, status="queued", conclusion=None),
        gate_run(3, path=".github/workflows/ci.yml", status="queued", conclusion=None),
    ]
    assert gate_rerun.stale_gate_runs(runs, ".github/workflows/ci-ok.yml") == []
    assert gate_rerun.gate_busy(runs, ".github/workflows/ci-ok.yml")
    assert not gate_rerun.gate_busy(
        [gate_run(1)] + runs[2:], ".github/workflows/ci-ok.yml"
    )


# #389: a closed pull request that shares the head commit of an open
# one must not have its gate runs re-run. Its `merge approval` and
# `ci-ok` fail for want of an approval, and GitHub shows those failures
# on the open pull request's commit.

GATE = ".github/workflows/ci-ok.yml"
SHA = "abc123"


def branch_run(run_id, branch, owner="acme", **overrides):
    """A gate run as `GET /actions/runs` reports it once its pull
    request is closed: `pull_requests` comes back empty, so the run's
    pull request is known only through its head branch."""
    return gate_run(
        run_id,
        head_branch=branch,
        head_repository={"owner": {"login": owner}},
        pull_requests=[],
        **overrides,
    )


def test_a_runs_head_is_the_owner_and_branch_it_ran_on():
    assert gate_rerun.run_head(branch_run(1, "feature/x")) == "acme:feature/x"


def test_a_run_without_a_head_branch_or_repository_has_no_head():
    assert gate_rerun.run_head(gate_run(1)) is None
    assert gate_rerun.run_head(gate_run(1, head_branch="x")) is None
    assert (
        gate_rerun.run_head(gate_run(1, head_repository=None, head_branch="x")) is None
    )


def test_a_run_whose_only_pull_requests_are_closed_belongs_to_a_closed_one():
    pulls = {"acme:old": [{"number": 7, "state": "closed"}]}
    assert gate_rerun.of_closed_pull_request(branch_run(1, "old"), pulls)


def test_a_run_whose_branch_has_an_open_pull_request_does_not():
    """A branch can carry a closed pull request and a later open one;
    the run may be the open one's, so it stays in."""
    pulls = {
        "acme:new": [
            {"number": 7, "state": "closed"},
            {"number": 9, "state": "open"},
        ]
    }
    assert not gate_rerun.of_closed_pull_request(branch_run(1, "new"), pulls)


def test_a_run_whose_pull_request_cannot_be_determined_is_not_left_out():
    """No head, no pull request on the head, or a failed lookup (None):
    the run is re-run as before #389."""
    assert not gate_rerun.of_closed_pull_request(gate_run(1), {})
    assert not gate_rerun.of_closed_pull_request(
        branch_run(1, "gone"), {"acme:gone": []}
    )
    assert not gate_rerun.of_closed_pull_request(
        branch_run(1, "failed"), {"acme:failed": None}
    )


class FakeForge:
    """The two API doors `run_rerun` uses, over fixed data."""

    def __init__(self, runs, pulls_by_head, failing_heads=(), failures=None):
        self.runs = runs
        self.pulls_by_head = pulls_by_head
        self.failing_heads = set(failing_heads)
        self.failures = failures or {}
        self.pull_lookups = []
        self.reruns = []

    def paginate(self, path, token, key=None):
        if path.startswith("/repos/acme/repo/actions/runs?"):
            assert f"head_sha={SHA}" in path
            return self.runs
        prefix = "/repos/acme/repo/pulls?"
        assert path.startswith(prefix), path
        query = gate_rerun.urllib.parse.parse_qs(path[len(prefix) :])
        assert query["state"] == ["all"]
        head = query["head"][0]
        self.pull_lookups.append(head)
        if head in self.failing_heads:
            raise gate_rerun.urllib.error.HTTPError(path, 502, "Bad Gateway", {}, None)
        if head in self.failures:
            raise self.failures[head](path)
        return self.pulls_by_head.get(head, [])

    def post(self, path, token):
        self.reruns.append(path)
        return 201


def run_job(monkeypatch, forge, sleep=lambda seconds: None, module=gate_rerun):
    """Run `module`'s `rerun` verb once against `forge`; returns the ids
    of the runs it re-ran."""
    monkeypatch.setenv("GH_TOKEN", "t")
    monkeypatch.setenv("GITHUB_REPOSITORY", "acme/repo")
    monkeypatch.setenv("HEAD_SHA", SHA)
    monkeypatch.setenv("GATE_WORKFLOW", GATE)
    monkeypatch.setattr(module, "paginate", forge.paginate)
    monkeypatch.setattr(module, "post", forge.post)
    monkeypatch.setattr(time, "sleep", sleep)
    assert module.run_rerun() == 0
    return [path.split("/")[-2] for path in forge.reruns]


def test_the_job_reruns_only_the_open_pull_requests_gate_runs(monkeypatch):
    """The skills#346 case: the open pull request's branch was moved
    forward to the head of the closed one, so both pull requests' red
    gate runs sit on one commit."""
    forge = FakeForge(
        runs=[
            branch_run(10, "follow-up"),
            branch_run(11, "parent"),
            branch_run(12, "follow-up", conclusion="cancelled"),
            branch_run(13, "parent", conclusion="success"),
        ],
        pulls_by_head={
            "acme:follow-up": [{"number": 361, "state": "closed"}],
            "acme:parent": [{"number": 346, "state": "open"}],
        },
    )
    assert run_job(monkeypatch, forge) == ["11"]


def test_the_job_looks_up_each_head_once(monkeypatch):
    forge = FakeForge(
        runs=[branch_run(10, "follow-up"), branch_run(12, "follow-up")],
        pulls_by_head={"acme:follow-up": [{"number": 361, "state": "closed"}]},
    )
    assert run_job(monkeypatch, forge) == []
    assert forge.pull_lookups == ["acme:follow-up"]


@pytest.mark.parametrize(
    "run",
    [gate_run(20), branch_run(21, "no-pull"), branch_run(22, "lookup-fails")],
    ids=["no-head", "no-pull-request", "lookup-fails"],
)
def test_the_job_reruns_a_run_whose_pull_request_cannot_be_determined(monkeypatch, run):
    """No head on the run, no pull request on its head, and a failed
    lookup each leave the run in: re-run as before #389."""
    forge = FakeForge(
        runs=[run, gate_run(23, conclusion="success")],
        pulls_by_head={},
        failing_heads={"acme:lookup-fails"},
    )
    assert run_job(monkeypatch, forge) == [str(run["id"])]


# #397: every way the lookup of a head's pull requests can fail leads to
# the one fallback, and the job's log says so.


def http_error(status, reason):
    def raise_for(path):
        return gate_rerun.urllib.error.HTTPError(path, status, reason, {}, None)

    return raise_for


def no_json(path):
    """What `json.load` raises on a body that is no JSON."""
    return json.JSONDecodeError("Expecting value", "<html>", 0)


@pytest.mark.parametrize(
    "failure",
    [
        lambda path: gate_rerun.urllib.error.URLError(
            ConnectionResetError(104, "Connection reset by peer")
        ),
        lambda path: gate_rerun.urllib.error.URLError(
            OSError(-3, "Temporary failure in name resolution")
        ),
        lambda path: TimeoutError("The read operation timed out"),
        no_json,
    ],
    ids=["connection-reset", "dns", "timeout", "no-json"],
)
def test_a_lookup_that_fails_off_http_reruns_the_run(monkeypatch, failure):
    """A lookup that ends in no HTTP error ended the job in a traceback
    before it posted one re-run. Each now re-runs the run as before #389."""
    forge = FakeForge(
        runs=[branch_run(30, "flaky"), branch_run(31, "parent")],
        pulls_by_head={"acme:parent": [{"number": 346, "state": "open"}]},
        failures={"acme:flaky": failure},
    )
    assert run_job(monkeypatch, forge) == ["30"]


@pytest.mark.parametrize(("status", "reason"), [(403, "Forbidden"), (404, "Not Found")])
def test_a_refused_lookup_is_named_in_the_log_with_its_fallback(
    monkeypatch, capsys, status, reason
):
    """A token without `pull-requests: read` is refused the lookup, and
    the guard then does nothing. The log names the head, the failure and
    that the run was re-run without the check."""
    forge = FakeForge(
        runs=[branch_run(40, "refused"), gate_run(41, conclusion="success")],
        pulls_by_head={},
        failures={"acme:refused": http_error(status, reason)},
    )
    assert run_job(monkeypatch, forge) == ["40"]

    warnings = [
        line
        for line in capsys.readouterr().out.splitlines()
        if line.startswith("::warning::")
    ]
    assert len(warnings) == 1, warnings
    warning = warnings[0]
    assert "acme:refused" in warning
    assert f"HTTP Error {status}: {reason}" in warning
    assert "re-run without the closed pull request check" in warning


# #434: the re-run reacts to a gate run's completion. It re-runs one
# stale run per completion and never holds a runner while it waits.


def test_the_newest_gate_run_holds_the_verdict_and_is_never_a_candidate(copy):
    runs = [gate_run(1), gate_run(2, conclusion="cancelled"), gate_run(3)]
    candidates = copy.rerun_candidates(runs, GATE)
    assert [run["id"] for run in candidates] == [1, 2]


def test_a_run_re_run_since_the_newest_run_finished_is_no_candidate(copy):
    """Its re-run already judged the live data the newest run judged,
    so a second re-run would only repeat it. This is what ends the
    chain: each completion re-runs one run, and each run once."""
    runs = [
        gate_run(1, run_started_at="2026-01-01T00:05:00Z"),
        gate_run(2),
        gate_run(3, conclusion="success"),
    ]
    assert [run["id"] for run in copy.rerun_candidates(runs, GATE)] == [2]


def test_no_gate_run_has_no_candidate():
    runs = [gate_run(1, path=".github/workflows/ci.yml")]
    assert gate_rerun.rerun_candidates(runs, GATE) == []


def no_wait(seconds):
    raise AssertionError(f"the re-run waited {seconds}s")


def test_a_busy_gate_ends_the_job_at_once(monkeypatch, capsys, copy):
    """The run in flight starts the job again when it completes."""
    forge = FakeForge(
        runs=[gate_run(1), gate_run(2, status="in_progress", conclusion=None)],
        pulls_by_head={},
    )
    assert run_job(monkeypatch, forge, sleep=no_wait, module=copy) == []
    assert "in flight" in capsys.readouterr().out


def test_one_stale_run_is_re_run_per_completion(monkeypatch, copy):
    """Two re-runs at once would meet in the gate's concurrency group,
    and the second would cancel the first. The job re-runs the oldest
    candidate; the completion of that re-run starts the job again."""
    forge = FakeForge(
        runs=[gate_run(1), gate_run(2), gate_run(3, conclusion="success")],
        pulls_by_head={},
    )
    assert run_job(monkeypatch, forge, sleep=no_wait, module=copy) == ["1"]


def test_a_refused_re_run_moves_on_to_the_next_candidate(monkeypatch, capsys):
    forge = FakeForge(
        runs=[gate_run(1), gate_run(2), gate_run(3, conclusion="success")],
        pulls_by_head={},
    )
    refused = []

    def post(path, token):
        if not refused:
            refused.append(path)
            raise gate_rerun.urllib.error.HTTPError(path, 409, "Conflict", {}, None)
        forge.reruns.append(path)
        return 201

    forge.post = post
    assert run_job(monkeypatch, forge, sleep=no_wait) == ["2"]
    assert "rerun of 1 refused" in capsys.readouterr().out


@pytest.fixture(params=sorted(GATE_COPIES))
def copy(request):
    """The `gate_rerun` module of each copy the gate ships in."""
    return gate_copy(request.param)["gate_rerun"]


def test_a_gate_run_held_for_approval_is_not_stale(copy):
    """A fork's held run has not run: re-running it would run a first
    contributor's code without the approval the run waits for."""
    runs = [gate_run(1, conclusion="action_required")]
    assert copy.stale_gate_runs(runs, GATE) == []


def test_a_held_gate_run_is_never_re_run(monkeypatch, copy):
    forge = FakeForge(
        runs=[
            gate_run(1, conclusion="action_required"),
            gate_run(2, conclusion="action_required"),
        ],
        pulls_by_head={},
    )
    assert run_job(monkeypatch, forge, sleep=no_wait, module=copy) == []


def test_a_gate_run_of_another_event_neither_busies_nor_holds_the_job(
    monkeypatch, copy
):
    """The verdict judges the runs that a pull request event started, and
    so does the re-run: a push's run of the gate in flight, or red, is
    neither a run to wait for nor one to re-run."""
    forge = FakeForge(
        runs=[
            gate_run(1),
            gate_run(2, conclusion="success"),
            gate_run(3, event="push"),
            gate_run(4, event="push", status="in_progress", conclusion=None),
        ],
        pulls_by_head={},
    )
    assert run_job(monkeypatch, forge, sleep=no_wait, module=copy) == ["1"]


def test_a_run_re_run_before_the_newest_run_finished_is_still_a_candidate():
    """A re-run that started while the newest run was in flight judged
    older data than the newest run did."""
    runs = [
        gate_run(1, run_started_at="2026-01-01T00:02:10Z"),
        gate_run(2, conclusion="success"),
    ]
    assert [run["id"] for run in gate_rerun.rerun_candidates(runs, GATE)] == [1]


def test_a_held_run_is_never_a_candidate(copy):
    runs = [gate_run(1, conclusion="action_required"), gate_run(2)]
    assert copy.rerun_candidates(runs, GATE) == []


def test_the_chain_of_re_runs_ends(monkeypatch, copy):
    """Each completion starts the job once more. Replaying those
    completions, every stale run is re-run once, the newest never, and
    the job then finds nothing left to re-run."""
    runs = [gate_run(1), gate_run(2), gate_run(3), gate_run(4)]
    re_run = []
    for minute in range(10, 20):
        forge = FakeForge(runs=runs, pulls_by_head={})
        done = run_job(monkeypatch, forge, sleep=no_wait, module=copy)
        if not done:
            break
        [run_id] = done
        re_run.append(run_id)
        for run in runs:
            if str(run["id"]) == run_id:
                run["run_started_at"] = f"2026-01-01T00:{minute:02d}:00Z"
    assert re_run == ["1", "2", "3"]


def test_pr_runs_keeps_the_runs_of_pull_request_events(copy):
    listed = [
        gate_run(1, event="push"),
        gate_run(2, event="pull_request_review"),
        gate_run(3),
        gate_run(4, event="pull_request_review_comment"),
        gate_run(5, event="workflow_dispatch"),
    ]
    assert [run["id"] for run in copy.pr_runs(listed)] == [2, 3, 4]


def test_no_copy_carries_a_rerun_timeout_or_a_poll_loop():
    for directory in GATE_COPIES.values():
        text = (directory / "gate_rerun.py").read_text()
        assert "GATE_RERUN_TIMEOUT" not in text, directory
        assert "while True" not in text, directory
