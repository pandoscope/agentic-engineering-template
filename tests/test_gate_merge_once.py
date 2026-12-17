"""The merge bot judges once, on the completion of a CI gate run (#434).

It merges the pull request that the run belongs to when the run's
`ci-ok` job succeeded at that pull request's current head, and does
nothing otherwise. Each requirement holds in every copy of the gate
scripts.
"""

import urllib.parse

import pytest

from tests.gate_support import GATE_COPIES, gate_merge
from tests.test_gate_merge import gate_jobs, gate_run, pr, wire


@pytest.fixture(params=sorted(GATE_COPIES))
def copy(request):
    return request.param


def no_wait(seconds):
    raise AssertionError(f"the bot waited {seconds}s")


def merged_numbers(merged):
    return [path.split("/")[-2] for path, _ in merged]


def test_a_green_ci_ok_merges_the_runs_pull_request(monkeypatch, tmp_path, copy):
    merged = []
    merge = wire(monkeypatch, tmp_path, gate_run(), gate_jobs(), merged, copy=copy)
    monkeypatch.setattr(merge.time, "sleep", no_wait)
    assert merge.run_merge() == 0
    assert merged == [
        ("/repos/o/r/pulls/3/merge", {"merge_method": "merge", "sha": "abc"})
    ]


@pytest.mark.parametrize(
    "conclusion", ["failure", "cancelled", "skipped", "timed_out", None]
)
def test_a_ci_ok_that_did_not_succeed_merges_nothing(
    monkeypatch, tmp_path, capsys, copy, conclusion
):
    merged = []
    jobs = gate_jobs(ci_ok=conclusion)
    merge = wire(monkeypatch, tmp_path, gate_run(), jobs, merged, copy=copy)
    assert merge.run_merge() == 0
    assert merged == []
    assert "ci-ok" in capsys.readouterr().out


def test_a_gate_run_without_a_ci_ok_job_merges_nothing(
    monkeypatch, tmp_path, capsys, copy
):
    merged = []
    jobs = gate_jobs()[:1]
    merge = wire(monkeypatch, tmp_path, gate_run(), jobs, merged, copy=copy)
    assert merge.run_merge() == 0
    assert merged == []
    assert "no ci-ok job" in capsys.readouterr().out


def test_the_bot_judges_the_run_that_started_it_and_no_other(
    monkeypatch, tmp_path, copy
):
    """The bot reads its gate run and that run's jobs, and lists no run
    at the head: another run's verdict neither starts nor stops it."""
    merged = []
    merge = wire(monkeypatch, tmp_path, gate_run(), gate_jobs(), merged, copy=copy)
    assert merge.run_merge() == 0
    runs_read = [path for path in merge.reads if "/actions/" in path]
    assert runs_read == ["/repos/o/r/actions/runs/1", "/repos/o/r/actions/runs/1/jobs"]


def test_a_run_still_in_flight_ends_the_job_without_a_wait(
    monkeypatch, tmp_path, capsys, copy
):
    """The run was re-run after its completion started the bot. The bot
    ends at once: the completion of that attempt starts it again."""
    merged = []
    run = gate_run(status="in_progress", conclusion=None)
    merge = wire(monkeypatch, tmp_path, run, gate_jobs(ci_ok=None), merged, copy=copy)
    monkeypatch.setattr(merge.time, "sleep", no_wait)
    assert merge.run_merge() == 0
    assert merged == []
    out = capsys.readouterr().out
    assert "run 1 is in_progress" in out
    assert "starts the bot again" in out


def test_no_copy_carries_a_merge_timeout_or_a_poll_loop():
    for directory in GATE_COPIES.values():
        text = (directory / "gate_merge.py").read_text()
        assert "BOT_MERGE_TIMEOUT" not in text, directory
        assert "while True" not in text, directory


class TwoPullRequestsOnOneCommit:
    """A repository where #3 on `o:feature` and #4 on `o:other` are both
    open at head `abc`. Gate run 1 judged #3 and gate run 2 judged #4.
    The `ci-ok` of each run succeeded when its pull request is approved.

    The API answers as GitHub does: the pulls listing filters by head
    branch, while the pull requests of the commit and the runs at the
    head SHA name both pull requests and both runs. `writes` lists
    every path the bot wrote to.
    """

    def __init__(self, approved):
        self.approved = set(approved)
        self.pulls = {3: "o:feature", 4: "o:other"}
        self.runs = {1: gate_run(id=1), 2: gate_run(id=2, head_branch="other")}
        self.judged = {1: 3, 2: 4}
        self.writes = []

    def pull(self, number):
        return {**pr(number), "head": {"sha": "abc", "label": self.pulls[number]}}

    def jobs(self, run_id):
        green = self.judged[run_id] in self.approved
        return gate_jobs(ci_ok="success" if green else "failure")

    def fetch(self, path, token):
        for run_id, run in self.runs.items():
            if path == f"/repos/o/r/actions/runs/{run_id}":
                return run
        if path == "/repos/o/r/commits/abc/pulls":
            return [self.pull(n) for n in self.pulls]
        for number in self.pulls:
            if path == f"/repos/o/r/pulls/{number}":
                return {**self.pull(number), "body": "", "merge_commit_sha": "m"}
        raise AssertionError(f"unexpected fetch {path}")

    def paginate(self, path, token, key=None):
        for run_id in self.runs:
            if path == f"/repos/o/r/actions/runs/{run_id}/jobs":
                return self.jobs(run_id)
        if path.startswith("/repos/o/r/actions/runs?"):
            return list(self.runs.values())
        if path.startswith("/repos/o/r/commits/abc/pulls"):
            return [self.pull(n) for n in self.pulls]
        prefix = "/repos/o/r/pulls?"
        assert path.startswith(prefix), f"unexpected listing {path}"
        query = urllib.parse.parse_qs(path[len(prefix) :])
        [head] = query["head"]
        return [self.pull(n) for n, label in self.pulls.items() if label == head]

    def write(self, path, body, token):
        self.writes.append(path)
        return 200


def wire_two(monkeypatch, tmp_path, forge, run_id, copy):
    """Wire `copy`'s merge bot to `forge`, started by the completion of
    gate run `run_id`."""
    merge = wire(monkeypatch, tmp_path, gate_run(), gate_jobs(), [], copy=copy)
    monkeypatch.setenv("GATE_RUN_ID", str(run_id))
    for door in ("fetch", "paginate"):
        monkeypatch.setattr(merge, door, getattr(forge, door))
    for door in ("put_json", "patch_json", "post_json"):
        monkeypatch.setattr(merge, door, forge.write)
    return merge


def test_two_open_pull_requests_on_one_head_commit_do_not_merge_each_other(
    monkeypatch, tmp_path, copy
):
    """Both are approved, so each one's gate run is green. The
    completion of #3's run merges #3, and #4 is not touched: its own
    run's completion judges it."""
    forge = TwoPullRequestsOnOneCommit(approved=[3, 4])
    merge = wire_two(monkeypatch, tmp_path, forge, run_id=1, copy=copy)
    assert merge.run_merge() == 0
    assert forge.writes == ["/repos/o/r/pulls/3/merge"]


def test_a_red_run_of_one_pull_request_does_not_merge_the_approved_other(
    monkeypatch, tmp_path, capsys, copy
):
    """#3 is approved and #4 is not. The completion of #4's run, red for
    want of an approval, merges nothing, though #3 sits on the same
    commit with a green run of its own."""
    forge = TwoPullRequestsOnOneCommit(approved=[3])
    merge = wire_two(monkeypatch, tmp_path, forge, run_id=2, copy=copy)
    assert merge.run_merge() == 0
    assert forge.writes == []
    assert "gate run 2" in capsys.readouterr().out


def test_two_open_pull_requests_on_one_head_branch_merge_neither(
    monkeypatch, tmp_path, capsys, copy
):
    """One branch opened against two bases: the run does not say which
    of the two it judged, so the bot merges neither and names both."""
    merged = []
    pulls = [pr(3), pr(4)]
    merge = wire(
        monkeypatch, tmp_path, gate_run(), gate_jobs(), merged, pulls=pulls, copy=copy
    )
    assert merge.run_merge() == 0
    assert merged == []
    out = capsys.readouterr().out
    assert "#3" in out
    assert "#4" in out


@pytest.mark.parametrize(
    "pulls",
    [[], [pr(3, state="closed")]],
    ids=["no-pull-request", "closed"],
)
def test_a_run_without_an_open_pull_request_merges_nothing(
    monkeypatch, tmp_path, capsys, copy, pulls
):
    merged = []
    merge = wire(
        monkeypatch, tmp_path, gate_run(), gate_jobs(), merged, pulls=pulls, copy=copy
    )
    assert merge.run_merge() == 0
    assert merged == []
    assert "o:feature" in capsys.readouterr().out


def test_a_run_without_a_head_repository_merges_nothing(
    monkeypatch, tmp_path, capsys, copy
):
    """A fork deleted since its run: the run names no head to find its
    pull request by."""
    merged = []
    run = gate_run(head_repository=None)
    merge = wire(monkeypatch, tmp_path, run, gate_jobs(), merged, copy=copy)
    assert merge.run_merge() == 0
    assert merged == []
    assert "no head" in capsys.readouterr().out


def test_a_pull_request_whose_head_moved_on_is_not_merged(
    monkeypatch, tmp_path, capsys, copy
):
    """The run judged `abc`; the pull request has since moved to `def`.
    Its next gate run judges the new head."""
    merged = []
    pulls = [pr(3, sha="def")]
    merge = wire(
        monkeypatch, tmp_path, gate_run(), gate_jobs(), merged, pulls=pulls, copy=copy
    )
    assert merge.run_merge() == 0
    assert merged == []
    out = capsys.readouterr().out
    assert "abc" in out
    assert "def" in out


def test_a_draft_is_never_merged(monkeypatch, tmp_path, capsys, copy):
    merged = []
    pulls = [pr(3, draft=True)]
    merge = wire(
        monkeypatch, tmp_path, gate_run(), gate_jobs(), merged, pulls=pulls, copy=copy
    )
    assert merge.run_merge() == 0
    assert merged == []
    assert "draft" in capsys.readouterr().out


def test_a_gate_run_held_for_approval_is_never_merged(
    monkeypatch, tmp_path, capsys, copy
):
    """A first-time contributor's fork: GitHub holds the run, completed
    as `action_required`, with no jobs."""
    merged = []
    run = gate_run(conclusion="action_required")
    merge = wire(monkeypatch, tmp_path, run, [], merged, copy=copy)
    assert merge.run_merge() == 0
    assert merged == []
    assert "wait for approval" in capsys.readouterr().out


@pytest.mark.parametrize("event", ["push", "workflow_dispatch", "schedule"])
def test_a_run_of_another_event_neither_starts_nor_satisfies_a_merge(
    monkeypatch, tmp_path, capsys, copy, event
):
    merged = []
    run = gate_run(event=event)
    merge = wire(monkeypatch, tmp_path, run, gate_jobs(), merged, copy=copy)
    assert merge.run_merge() == 0
    assert merged == []
    assert event in capsys.readouterr().out


@pytest.mark.parametrize(
    "event", ["pull_request", "pull_request_review", "pull_request_review_comment"]
)
def test_a_run_of_each_pull_request_event_counts(monkeypatch, tmp_path, copy, event):
    merged = []
    run = gate_run(event=event)
    merge = wire(monkeypatch, tmp_path, run, gate_jobs(), merged, copy=copy)
    assert merge.run_merge() == 0
    assert merged_numbers(merged) == ["3"]


def test_gate_verdict_names_why_a_run_merges_nothing():
    def jobs_of(run_id):
        return gate_jobs()

    assert gate_merge.gate_verdict(gate_run(), jobs_of) is None
    assert "push" in gate_merge.gate_verdict(gate_run(event="push"), jobs_of)
    assert "queued" in gate_merge.gate_verdict(gate_run(status="queued"), jobs_of)


def test_pull_request_of_returns_the_one_open_pull_request_at_the_runs_head():
    assert gate_merge.pull_request_of([pr(3)], gate_run()) == (pr(3), None)
    for pulls in ([], [pr(3), pr(4)], [pr(3, draft=True)], [pr(3, sha="x")]):
        found, reason = gate_merge.pull_request_of(pulls, gate_run())
        assert found is None
        assert reason
