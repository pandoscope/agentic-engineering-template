"""The record lane of the `approval` subcommand (#410).

In an evidence store, a pull request that only adds tier-1 records
passes `merge approval` without a review, once the guard and the leak
scans are green on its head. Every other pull request waits for an
allowlisted human, as everywhere else.
"""

import base64
import json

from tests.gate_support import gate_approval

LANE = "records/"
REQUIRED = ["guards", "leaks"]


def added(name, status="added"):
    return {"filename": name, "status": status}


def job(name, conclusion="success", status="completed"):
    return {"name": name, "status": status, "conclusion": conclusion}


# record_lane_refusals ------------------------------------------------------


def test_only_added_tier_one_records_take_the_lane():
    files = [added("records/a.json"), added("records/b.json")]
    tiers = {"records/a.json": 1, "records/b.json": 1}
    assert gate_approval.record_lane_refusals(files, tiers, LANE) == []


def test_a_tier_two_record_waits_for_a_human():
    files = [added("records/a.json"), added("records/b.json")]
    tiers = {"records/a.json": 1, "records/b.json": 2}
    refusals = gate_approval.record_lane_refusals(files, tiers, LANE)
    assert len(refusals) == 1
    assert "records/b.json" in refusals[0] and "tier 2" in refusals[0]


def test_a_change_outside_the_records_waits_for_a_human():
    files = [added("records/a.json"), added("README.md", status="modified")]
    tiers = {"records/a.json": 1}
    refusals = gate_approval.record_lane_refusals(files, tiers, LANE)
    assert len(refusals) == 1
    assert "README.md" in refusals[0] and "outside records/" in refusals[0]


def test_a_sibling_directory_is_not_under_the_records():
    files = [added("records-old/a.json")]
    refusals = gate_approval.record_lane_refusals(files, {}, LANE)
    assert len(refusals) == 1
    assert "outside records/" in refusals[0]


def test_an_edit_deletion_or_rename_of_a_record_waits_for_a_human():
    for status in ("modified", "removed", "renamed"):
        files = [added("records/a.json", status=status)]
        refusals = gate_approval.record_lane_refusals(files, {}, LANE)
        assert len(refusals) == 1, status
        assert status in refusals[0] and "records/a.json" in refusals[0]


def test_an_unreadable_record_waits_for_a_human():
    files = [added("records/a.json")]
    refusals = gate_approval.record_lane_refusals(files, {"records/a.json": None}, LANE)
    assert len(refusals) == 1
    assert "records/a.json" in refusals[0] and "tier" in refusals[0]


def test_a_boolean_tier_is_not_tier_one():
    """`True == 1` in Python; the guard refuses a boolean tier, and so
    does the lane."""
    files = [added("records/a.json")]
    refusals = gate_approval.record_lane_refusals(files, {"records/a.json": True}, LANE)
    assert len(refusals) == 1


def test_a_pull_request_that_adds_nothing_waits_for_a_human():
    refusals = gate_approval.record_lane_refusals([], {}, LANE)
    assert len(refusals) == 1
    assert "no record" in refusals[0]


# lane_job_verdict ----------------------------------------------------------


def test_green_required_jobs_leave_nothing_pending_or_failed():
    jobs = [job("guards"), job("leaks"), job("merge approval", status="in_progress")]
    assert gate_approval.lane_job_verdict(REQUIRED, jobs) == ([], [])


def test_a_required_job_not_yet_seen_or_running_is_pending():
    jobs = [job("leaks", conclusion=None, status="in_progress")]
    pending, failures = gate_approval.lane_job_verdict(REQUIRED, jobs)
    assert failures == []
    assert len(pending) == 2
    assert any("guards" in line for line in pending)
    assert any("leaks" in line for line in pending)


def test_a_required_job_that_did_not_succeed_fails_the_lane():
    jobs = [job("guards", conclusion="failure"), job("leaks", conclusion="skipped")]
    pending, failures = gate_approval.lane_job_verdict(REQUIRED, jobs)
    assert pending == []
    assert len(failures) == 2
    assert any("guards" in line and "failure" in line for line in failures)
    assert any("leaks" in line and "skipped" in line for line in failures)


# run_approval --------------------------------------------------------------


def record(tier):
    text = json.dumps({"v": 1, "type": "evidence", "tier": tier})
    return {"encoding": "base64", "content": base64.b64encode(text.encode()).decode()}


def wire(monkeypatch, tmp_path, files, records, reviews=None, jobs=None, lane=True):
    """Point `run_approval` at a fake forge. Returns the API paths it read."""
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"number": 7}}))
    approvers = tmp_path / "merge-approvers.json"
    approvers.write_text('{"approvers": ["approver"]}')
    env = {
        "GH_TOKEN": "t",
        "GITHUB_REPOSITORY": "o/r",
        "GITHUB_EVENT_PATH": str(event),
        "MERGE_APPROVERS": str(approvers),
        "GITHUB_RUN_ID": "50",
        "GITHUB_WORKFLOW_REF": "o/r/.github/workflows/ci-ok.yml@refs/pull/7/merge",
        "CI_OK_TIMEOUT": "0",
    }
    if lane:
        env["RECORD_LANE"] = LANE
        env["RECORD_LANE_JOBS"] = " ".join(REQUIRED)
    else:
        monkeypatch.delenv("RECORD_LANE", raising=False)
        monkeypatch.delenv("RECORD_LANE_JOBS", raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)

    pr = {
        "number": 7,
        "user": {"login": "orchestrator[bot]"},
        "labels": [],
        "head": {"sha": "headsha"},
    }
    monkeypatch.setattr(gate_approval, "live_pr", lambda payload, token: pr)
    monkeypatch.setattr(gate_approval.time, "sleep", lambda seconds: None)
    if jobs is None:
        jobs = [job("guards"), job("leaks")]
    runs = [
        {"id": 40, "path": ".github/workflows/guards.yml", "status": "completed"},
        {"id": 41, "path": ".github/workflows/ci-ok.yml", "status": "completed"},
    ]
    jobs_by_run = {
        40: [j for j in jobs if j["name"] == "guards"],
        41: [job("leaks", conclusion="failure")],
        50: [j for j in jobs if j["name"] != "guards"],
    }
    read = []

    def paginate(path, token, key=None):
        read.append(path)
        if path == "/repos/o/r/pulls/7/files":
            return files
        if path == "/repos/o/r/pulls/7/reviews":
            return reviews or []
        if path == "/repos/o/r/actions/runs?head_sha=headsha&event=pull_request":
            assert key == "workflow_runs"
            return runs
        run_id = int(path.split("/runs/")[1].split("/")[0])
        assert key == "jobs"
        return jobs_by_run[run_id]

    def fetch(path, token):
        read.append(path)
        for name, content in records.items():
            if path == f"/repos/o/r/contents/{name}?ref=headsha":
                return content
        raise AssertionError(f"unexpected fetch {path}")

    monkeypatch.setattr(gate_approval, "paginate", paginate)
    monkeypatch.setattr(gate_approval, "fetch", fetch)
    return read


APPROVAL = [
    {"user": {"login": "approver"}, "state": "APPROVED", "commit_id": "headsha"}
]


def test_run_passes_tier_one_records_without_a_review(monkeypatch, tmp_path, capsys):
    """Acceptance: a PR that adds only tier-1 records passes `merge
    approval` without a review, and the log names the lane it took."""
    wire(
        monkeypatch,
        tmp_path,
        [added("records/a.json"), added("records/b.json")],
        {"records/a.json": record(1), "records/b.json": record(1)},
    )
    assert gate_approval.run_approval() == 0
    out = capsys.readouterr().out
    assert "record lane" in out
    assert "human lane" not in out


def test_run_holds_a_tier_two_record_until_a_human_approves(
    monkeypatch, tmp_path, capsys
):
    """Acceptance: a tier-2 record keeps the human lane of #103."""
    files = [added("records/a.json"), added("records/b.json")]
    records = {"records/a.json": record(1), "records/b.json": record(2)}
    wire(monkeypatch, tmp_path, files, records)
    assert gate_approval.run_approval() == 1
    out = capsys.readouterr().out
    assert "human lane" in out
    assert "records/b.json" in out and "tier 2" in out
    assert "no approving review" in out

    wire(monkeypatch, tmp_path, files, records, reviews=APPROVAL)
    assert gate_approval.run_approval() == 0


def test_run_holds_a_change_outside_the_records_until_a_human_approves(
    monkeypatch, tmp_path, capsys
):
    """Acceptance: a PR that touches the tools, the schema, the
    workflows or the docs waits for an allowlisted human."""
    files = [added("records/a.json"), added("tools/capture.py", status="modified")]
    records = {"records/a.json": record(1)}
    wire(monkeypatch, tmp_path, files, records)
    assert gate_approval.run_approval() == 1
    out = capsys.readouterr().out
    assert "human lane" in out
    assert "tools/capture.py" in out

    wire(monkeypatch, tmp_path, files, records, reviews=APPROVAL)
    assert gate_approval.run_approval() == 0


def test_run_holds_tier_one_records_while_the_guard_is_red(
    monkeypatch, tmp_path, capsys
):
    """The lane requires the guard and the leak scans green on the
    head; a red one sends the PR to the human lane and is named."""
    wire(
        monkeypatch,
        tmp_path,
        [added("records/a.json")],
        {"records/a.json": record(1)},
        jobs=[job("guards", conclusion="failure"), job("leaks")],
    )
    assert gate_approval.run_approval() == 1
    out = capsys.readouterr().out
    assert "human lane" in out
    assert "guards" in out and "failure" in out


def test_run_holds_tier_one_records_while_a_scan_is_still_running(
    monkeypatch, tmp_path, capsys
):
    """At the gate's timeout a pending required job is no pass."""
    wire(
        monkeypatch,
        tmp_path,
        [added("records/a.json")],
        {"records/a.json": record(1)},
        jobs=[job("guards"), job("leaks", conclusion=None, status="in_progress")],
    )
    assert gate_approval.run_approval() == 1
    out = capsys.readouterr().out
    assert "human lane" in out
    assert "leaks" in out


def test_run_without_a_record_lane_reads_no_files(monkeypatch, tmp_path, capsys):
    """A repository whose workflow sets no RECORD_LANE has only the
    human lane, and says so."""
    read = wire(
        monkeypatch,
        tmp_path,
        [added("records/a.json")],
        {"records/a.json": record(1)},
        lane=False,
    )
    assert gate_approval.run_approval() == 1
    out = capsys.readouterr().out
    assert "record lane: off" in out
    assert "human lane" in out
    assert "/repos/o/r/pulls/7/files" not in read
