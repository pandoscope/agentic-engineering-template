"""The merge bot applies the gates' rule for a bot's maintenance PR
before it merges (#326): its checks run with the PR's own scripts, so a
green board does not show which rule they applied.
"""

import json

import jinja2
import pytest
import yaml

from tests.gate_support import gate_api, gate_merge
from tests.merge_support import pr, wire
from tests.test_gate_automated import APPROVED, BOT, FOREIGN, commit
from tests.test_gate_merge import BOT_MERGE

RUNS = [{"id": 1, "path": ".github/workflows/ci.yml", "status": "completed"}]
GREEN = [{"name": "merge approval", "status": "completed", "conclusion": "success"}]
MERGED = [("/repos/o/r/pulls/3/merge", {"merge_method": "merge", "sha": "abc"})]
CURRENT = {**APPROVED, "commit_id": "abc"}


def run_bot(monkeypatch, tmp_path, commits, reviews=(), required="true"):
    """What the bot merged, given a green board and a labelled PR of the
    release bot that holds `commits` and has `reviews`."""
    merged = []
    wire(monkeypatch, tmp_path, RUNS, GREEN, merged)
    (tmp_path / "approvers.json").write_text(json.dumps({"approvers": ["principal"]}))
    monkeypatch.setenv("MERGE_APPROVERS", "approvers.json")
    if required is None:
        monkeypatch.delenv("MERGE_APPROVAL_REQUIRED", raising=False)
    else:
        monkeypatch.setenv("MERGE_APPROVAL_REQUIRED", required)
    listed = pr(3, author=BOT, labels=["automated"])
    live = {**listed, "commits": len(commits), "body": "", "merge_commit_sha": "m3"}
    wired = gate_merge.fetch

    def fetch(path, token):
        if "/commits/abc/pulls" in path:
            return [listed]
        if path == "/repos/o/r/pulls/3":
            return live
        if path.startswith("/repos/o/r/pulls/3/commits?"):
            return list(commits)
        if path.startswith("/repos/o/r/pulls/3/reviews?"):
            return list(reviews)
        return wired(path, token)

    monkeypatch.setattr(gate_merge, "fetch", fetch)
    monkeypatch.setattr(gate_api, "fetch", fetch)
    assert gate_merge.run_merge() == 0
    return merged


def test_a_bot_pr_with_only_bot_commits_merges_without_a_review(monkeypatch, tmp_path):
    assert run_bot(monkeypatch, tmp_path, [commit()]) == MERGED


@pytest.mark.xfail(strict=True)
@pytest.mark.parametrize("foreign", FOREIGN.values(), ids=FOREIGN)
def test_a_foreign_commit_holds_the_merge_until_the_approval(
    monkeypatch, tmp_path, capsys, foreign
):
    commits = [commit(), foreign]
    assert run_bot(monkeypatch, tmp_path, commits) == []
    out = capsys.readouterr().out
    assert "Not merging #3: commit f0e1111 " in out
    assert "Not merging #3: no approving review" in out
    stale = {**CURRENT, "commit_id": "older12"}
    assert run_bot(monkeypatch, tmp_path, commits, [stale]) == []
    assert run_bot(monkeypatch, tmp_path, commits, [CURRENT]) == MERGED


def test_a_repository_without_the_approval_gate_needs_no_approval(
    monkeypatch, tmp_path
):
    """There a human's PR merges without an approval too."""
    commits = [FOREIGN["another author"]]
    assert run_bot(monkeypatch, tmp_path, commits, required="false") == MERGED


@pytest.mark.xfail(strict=True)
@pytest.mark.parametrize("value", [None, "", "no"])
def test_a_bot_not_told_whether_the_approval_is_required_fails(
    monkeypatch, tmp_path, value
):
    with pytest.raises((KeyError, ValueError), match="MERGE_APPROVAL_REQUIRED"):
        run_bot(monkeypatch, tmp_path, [commit()], required=value)


SOURCES = [path for path in BOT_MERGE if path.suffix == ".jinja"]


@pytest.mark.xfail(strict=True)
@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.parts[-4])
@pytest.mark.parametrize("gate", [True, False])
def test_the_workflow_tells_the_bot_the_repositorys_answer(path, gate):
    text = jinja2.Template(path.read_text()).render(
        agentic_actions_runner="ubuntu-latest", agentic_merge_approval_gate=gate
    )
    (env,) = [
        step["env"]
        for step in yaml.safe_load(text)["jobs"]["merge"]["steps"]
        if "check_gate.py merge" in step.get("run", "")
    ]
    assert env["MERGE_APPROVAL_REQUIRED"] == ("true" if gate else "false")
    assert env.get("MERGE_APPROVERS") == (
        ".github/merge-approvers.json" if gate else None
    )
