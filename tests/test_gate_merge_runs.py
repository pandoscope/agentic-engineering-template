"""The `merge` subcommand judges a run by its own conclusion, as the
verdict does: a fork's runs held for approval, or a run that did not
succeed, never merge (#406).
"""

import pytest

from tests.gate_support import GATE_COPIES
from tests.test_gate_merge import wire

HELD = {
    "id": 1,
    "path": ".github/workflows/ci.yml",
    "status": "completed",
    "conclusion": "action_required",
    "event": "pull_request",
}


@pytest.fixture(params=sorted(GATE_COPIES))
def copy(request):
    return request.param


def test_a_fork_head_held_for_approval_is_never_merged(
    monkeypatch, tmp_path, capsys, copy
):
    """A first-time contributor's fork: every run waits for approval,
    completed with no jobs. The bot judges as the verdict does: pending,
    so nothing merges until the runs are approved and complete."""
    merged = []
    merge = wire(monkeypatch, tmp_path, [HELD], [], merged, copy=copy)
    assert merge.run_merge() == 0
    assert merged == []
    assert "wait for approval" in capsys.readouterr().out


@pytest.mark.parametrize(
    "conclusion",
    [
        "cancelled",
        "timed_out",
        "startup_failure",
        "stale",
        "failure",
        "neutral",
        "skipped",
    ],
)
def test_a_run_that_did_not_succeed_holds_the_merge_whatever_its_jobs(
    monkeypatch, tmp_path, capsys, copy, conclusion
):
    merged = []
    jobs = [{"name": "test", "conclusion": "success"}]
    runs = [{**HELD, "conclusion": conclusion}]
    merge = wire(monkeypatch, tmp_path, runs, jobs, merged, copy=copy)
    assert merge.run_merge() == 0
    assert merged == []
    assert f"concluded {conclusion}" in capsys.readouterr().out


def test_a_push_run_in_flight_does_not_hold_a_green_pr_head(
    monkeypatch, tmp_path, copy
):
    """A workflow on `[push, pull_request]` at a same-repository head:
    the bot judges the pull_request run, as the verdict does."""
    green = {**HELD, "conclusion": "success"}
    push = {**green, "id": 2, "event": "push", "status": "in_progress"}
    merged = []
    jobs = [{"name": "test", "conclusion": "success"}]
    merge = wire(monkeypatch, tmp_path, [green, push], jobs, merged, copy=copy)
    assert merge.run_merge() == 0
    assert [path for path, _ in merged] == ["/repos/o/r/pulls/3/merge"]
