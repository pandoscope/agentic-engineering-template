"""The `rerun` subcommand: stale non-green gate runs on this head SHA
are the ones re-run in place (#190).
"""

import json

import pytest

from tests.gate_support import (
    gate_rerun,
)


def gate_run(run_id, path=".github/workflows/ci-ok.yml", **overrides):
    run = {"id": run_id, "path": path, "status": "completed", "conclusion": "failure"}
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


def run_job(monkeypatch, forge):
    monkeypatch.setenv("GH_TOKEN", "t")
    monkeypatch.setenv("GITHUB_REPOSITORY", "acme/repo")
    monkeypatch.setenv("HEAD_SHA", SHA)
    monkeypatch.setenv("GATE_WORKFLOW", GATE)
    monkeypatch.setattr(gate_rerun, "paginate", forge.paginate)
    monkeypatch.setattr(gate_rerun, "post", forge.post)
    monkeypatch.setattr(gate_rerun.time, "sleep", lambda seconds: None)
    assert gate_rerun.run_rerun() == 0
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


def test_the_job_reruns_a_run_whose_pull_request_cannot_be_determined(
    monkeypatch,
):
    """No head on the run, no pull request on its head, and a failed
    lookup each leave the run in: re-run as before #389."""
    forge = FakeForge(
        runs=[
            gate_run(20),
            branch_run(21, "no-pull"),
            branch_run(22, "lookup-fails"),
        ],
        pulls_by_head={},
        failing_heads={"acme:lookup-fails"},
    )
    assert run_job(monkeypatch, forge) == ["20", "21", "22"]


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
    assert run_job(monkeypatch, forge) == ["30", "31"]


@pytest.mark.parametrize(("status", "reason"), [(403, "Forbidden"), (404, "Not Found")])
def test_a_refused_lookup_is_named_in_the_log_with_its_fallback(
    monkeypatch, capsys, status, reason
):
    """A token without `pull-requests: read` is refused the lookup, and
    the guard then does nothing. The log names the head, the failure and
    that the run was re-run without the check."""
    forge = FakeForge(
        runs=[branch_run(40, "refused")],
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
