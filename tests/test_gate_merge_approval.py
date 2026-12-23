"""The merge bot judges the approval itself (#454): a pull request's
checks run with the pull request's own workflow file, so a green board
does not show that the approval job ran, or what it ran with.
"""

import jinja2
import pytest
import yaml

from tests.gate_support import gate_merge
from tests.merge_support import APPROVED, wire
from tests.test_gate_merge import BOT_MERGE

RUNS = [{"id": 1, "path": ".github/workflows/ci.yml", "status": "completed"}]
# Every job the pull request's own workflow file left standing is green.
NO_APPROVAL_JOB = [{"name": "ci-ok", "status": "completed", "conclusion": "success"}]
GREEN_APPROVAL_JOB = [
    *NO_APPROVAL_JOB,
    {"name": "merge approval", "status": "completed", "conclusion": "success"},
]
MERGED = [("/repos/o/r/pulls/3/merge", {"merge_method": "merge", "sha": "abc"})]
SESSION = "session/20261217T120000Z"
RECORD = ("decision(skills): x — y", [("added", "decisions/x.json")])


def run_bot(monkeypatch, tmp_path, jobs, **world):
    """What the bot merged, given the board `jobs` and the pull request
    that `world` describes (`merge_support.wire`)."""
    merged = []
    wire(monkeypatch, tmp_path, RUNS, jobs, merged, **world)
    assert gate_merge.run_merge() == 0
    return merged


def test_a_pull_request_without_the_approval_job_needs_the_approval(
    monkeypatch, tmp_path, capsys
):
    """The failing example of #454: the head removed the job."""
    assert run_bot(monkeypatch, tmp_path, NO_APPROVAL_JOB, reviews=()) == []
    assert "Not merging #3: no approving review" in capsys.readouterr().out


def test_an_approval_of_an_older_head_does_not_merge(monkeypatch, tmp_path, capsys):
    stale = {**APPROVED, "commit_id": "older12"}
    assert run_bot(monkeypatch, tmp_path, NO_APPROVAL_JOB, reviews=(stale,)) == []
    assert "approval by principal is stale" in capsys.readouterr().out


def test_a_current_approval_merges(monkeypatch, tmp_path):
    assert run_bot(monkeypatch, tmp_path, NO_APPROVAL_JOB) == MERGED


@pytest.mark.parametrize("message", ["chore: widen the flow", "decision(skills): x"])
def test_a_session_that_edits_its_own_judge_is_blocked(
    monkeypatch, tmp_path, capsys, message
):
    """Review of #455, finding 0: a session deletes the `ref:` lines of
    the approval job and widens the flow file, so its own approval job
    is green. The bot judges with the default branch's flow file."""
    edits = [
        ("modified", ".github/workflows/ci-ok.yml"),
        ("modified", ".github/session-flow.json"),
    ]
    merged = run_bot(
        monkeypatch,
        tmp_path,
        GREEN_APPROVAL_JOB,
        reviews=(),
        ref=SESSION,
        commits=[RECORD, (message, edits)],
        store=True,
    )
    assert merged == []
    assert "Not merging #3: this session pull request" in capsys.readouterr().out


def test_a_session_pull_request_within_the_flow_merges_without_a_review(
    monkeypatch, tmp_path
):
    world = {"reviews": (), "ref": SESSION, "commits": [RECORD], "store": True}
    assert run_bot(monkeypatch, tmp_path, GREEN_APPROVAL_JOB, **world) == MERGED


def test_a_merge_that_reverts_a_workflow_of_main_is_blocked(
    monkeypatch, tmp_path, capsys
):
    """Review 3 of #455, finding 0: after a workflow change landed on main,
    the session ran `git merge -s ours origin/main -m "pref-extract: sync"`.
    The merge lists no file; the pull request reverts the workflow."""
    merged = run_bot(
        monkeypatch,
        tmp_path,
        GREEN_APPROVAL_JOB,
        reviews=(),
        ref=SESSION,
        commits=[RECORD, ("pref-extract: sync", [])],
        merge=2,
        diff=[*RECORD[1], ("modified", ".github/workflows/guards.yml")],
        store=True,
    )
    assert merged == []
    out = capsys.readouterr().out
    assert "commit 0000002" in out
    assert ".github/workflows/guards.yml" in out


def test_a_session_branch_outside_a_decision_store_needs_the_approval(
    monkeypatch, tmp_path
):
    world = {"reviews": (), "ref": SESSION, "commits": [RECORD]}
    assert run_bot(monkeypatch, tmp_path, GREEN_APPROVAL_JOB, **world) == []


def test_a_repository_that_answered_no_to_the_gate_needs_no_approval(
    monkeypatch, tmp_path
):
    merged = []
    wire(monkeypatch, tmp_path, RUNS, NO_APPROVAL_JOB, merged, reviews=())
    monkeypatch.setenv("MERGE_APPROVAL_REQUIRED", "false")
    assert gate_merge.run_merge() == 0
    assert merged == MERGED


@pytest.mark.parametrize("value", [None, "", "no"])
def test_a_bot_not_told_whether_the_approval_is_required_fails(
    monkeypatch, tmp_path, value
):
    merged = []
    wire(monkeypatch, tmp_path, RUNS, NO_APPROVAL_JOB, merged)
    if value is None:
        monkeypatch.delenv("MERGE_APPROVAL_REQUIRED")
    else:
        monkeypatch.setenv("MERGE_APPROVAL_REQUIRED", value)
    with pytest.raises((KeyError, ValueError), match="MERGE_APPROVAL_REQUIRED"):
        gate_merge.run_merge()
    assert merged == []


def job_env(path, job, verb, **answers):
    """The environment of the step that runs `check_gate.py <verb>` in the
    workflow file `path`, rendered with `answers`."""
    text = path.read_text()
    if path.suffix == ".jinja":
        text = jinja2.Template(text).render(
            agentic_actions_runner="ubuntu-latest",
            reference_keywords=lambda: {"allowed": {}, "no_commit_marker": ""},
            **answers,
        )
    (env,) = [
        step["env"]
        for step in yaml.safe_load(text)["jobs"][job]["steps"]
        if f"check_gate.py {verb}" in step.get("run", "")
    ]
    return env


APPROVAL_INPUTS = {"MERGE_APPROVERS", "APPROVAL_EXEMPT_HEAD_PREFIX", "SESSION_FLOW"}
SOURCES = [path for path in BOT_MERGE if path.suffix == ".jinja"]


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.parts[-4])
@pytest.mark.parametrize("subtemplate", ["template", "decision-memory"])
def test_the_bot_judges_with_the_inputs_of_the_approval_job(path, subtemplate):
    """The two workflows render the same names from the same answers: a
    store that exempts its sessions in one exempts them in both."""
    answers = {
        "agentic_subtemplate": subtemplate,
        "agentic_merge_approval_gate": True,
    }
    bot = job_env(path, "merge", "merge", **answers)
    gate = path.with_name("ci-ok.yml.jinja")
    approval = job_env(gate, "approval", "approval", **answers)
    assert bot["MERGE_APPROVAL_REQUIRED"] == "true"
    assert {k: v for k, v in bot.items() if k in APPROVAL_INPUTS} == {
        k: v for k, v in approval.items() if k in APPROVAL_INPUTS
    }


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.parts[-4])
def test_a_repository_without_the_gate_tells_the_bot_so(path):
    bot = job_env(path, "merge", "merge", agentic_merge_approval_gate=False)
    assert bot["MERGE_APPROVAL_REQUIRED"] == "false"
    assert "MERGE_APPROVERS" not in bot
