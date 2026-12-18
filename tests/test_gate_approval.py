"""The `approval` subcommand: an allowlisted human's latest review
approves the current head commit, or authored the PR (#187).
"""

import json

import pytest

from tests.gate_support import (
    gate_approval,
)


def review(user, state, commit="headsha", when=1):
    return {"user": {"login": user}, "state": state, "commit_id": commit, "when": when}


def test_current_approval_from_an_approver_passes():
    problems, escaped = gate_approval.approval_violations(
        [review("approver", "APPROVED")], ["approver"], "bot[bot]", [], "headsha"
    )
    assert problems == [] and not escaped


def test_stale_approval_names_both_commits():
    problems, _ = gate_approval.approval_violations(
        [review("approver", "APPROVED", commit="oldsha1")],
        ["approver"],
        "x",
        [],
        "headsha1",
    )
    assert len(problems) == 1
    assert "stale" in problems[0]
    assert "oldsha1" in problems[0] and "headsha" in problems[0]


def test_latest_review_wins_and_comments_do_not_overwrite():
    reviews = [
        review("approver", "APPROVED", commit="oldsha"),
        review("approver", "CHANGES_REQUESTED"),
        review("approver", "COMMENTED"),
    ]
    problems, _ = gate_approval.approval_violations(
        reviews, ["approver"], "x", [], "headsha"
    )
    assert any("requested changes" in p for p in problems)
    reviews.append(review("approver", "APPROVED"))
    problems, _ = gate_approval.approval_violations(
        reviews, ["approver"], "x", [], "headsha"
    )
    assert problems == []


def test_non_approver_reviews_do_not_count():
    problems, _ = gate_approval.approval_violations(
        [review("stranger", "APPROVED")], ["approver"], "x", [], "headsha"
    )
    assert any("no approving review" in p for p in problems)


def test_approver_author_passes_without_a_review():
    problems, escaped = gate_approval.approval_violations(
        [], ["approver"], "approver", [], "headsha"
    )
    assert problems == [] and not escaped


def test_automated_escape_is_bot_only_for_approval_too():
    _, escaped = gate_approval.approval_violations(
        [], ["approver"], "updater[bot]", ["automated"], "headsha"
    )
    assert escaped
    problems, escaped = gate_approval.approval_violations(
        [], ["approver"], "human", ["automated"], "headsha"
    )
    assert problems and not escaped


def test_empty_approver_list_is_loud(tmp_path, monkeypatch):
    config = tmp_path / "merge-approvers.json"
    config.write_text('{"approvers": []}')
    monkeypatch.setenv("MERGE_APPROVERS", str(config))
    try:
        gate_approval.approvers_config()
    except ValueError as err:
        assert "no approvers" in str(err)
    else:
        raise AssertionError("an empty approver list must refuse, not pass")


# The decision store's session pull requests (#446): the answers in the
# Ask session are the promotion, so a session branch needs no approving
# review there. Every other branch still does.

STORE = "acme/decision-memory"


def pull(ref, head_repo=STORE, base_repo=STORE, author="session-user"):
    return {
        "number": 7,
        "user": {"login": author},
        "labels": [],
        "head": {"ref": ref, "sha": "headsha", "repo": {"full_name": head_repo}},
        "base": {"repo": {"full_name": base_repo}},
    }


@pytest.mark.xfail(strict=True, reason="red")
def test_a_session_branch_of_the_store_is_exempt():
    assert gate_approval.session_exempt(pull("session/20261217T120000Z"), "session/")


@pytest.mark.xfail(strict=True, reason="red")
def test_another_branch_of_the_store_is_not_exempt():
    assert not gate_approval.session_exempt(pull("claude/446-x"), "session/")
    assert not gate_approval.session_exempt(pull("template-update"), "session/")
    assert not gate_approval.session_exempt(pull("sessions/x"), "session/")


@pytest.mark.xfail(strict=True, reason="red")
def test_a_session_branch_of_a_fork_is_not_exempt():
    pr = pull("session/20261217T120000Z", head_repo="stranger/decision-memory")
    assert not gate_approval.session_exempt(pr, "session/")


@pytest.mark.xfail(strict=True, reason="red")
def test_a_deleted_head_repository_is_not_exempt():
    pr = pull("session/20261217T120000Z")
    pr["head"]["repo"] = None
    assert not gate_approval.session_exempt(pr, "session/")


@pytest.mark.xfail(strict=True, reason="red")
def test_no_prefix_exempts_nothing():
    assert not gate_approval.session_exempt(pull("session/20261217T120000Z"), "")


def run_gate(monkeypatch, tmp_path, pr, prefix):
    """Run the approval job against `pr`, with no review on it."""
    approvers = tmp_path / "merge-approvers.json"
    approvers.write_text('{"approvers": ["principal"]}')
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": pr}))
    monkeypatch.setenv("GH_TOKEN", "token")
    monkeypatch.setenv("GITHUB_REPOSITORY", STORE)
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    monkeypatch.setenv("MERGE_APPROVERS", str(approvers))
    if prefix is None:
        monkeypatch.delenv("APPROVAL_EXEMPT_HEAD_PREFIX", raising=False)
    else:
        monkeypatch.setenv("APPROVAL_EXEMPT_HEAD_PREFIX", prefix)
    monkeypatch.setattr(gate_approval, "live_pr", lambda payload, token: payload)
    monkeypatch.setattr(gate_approval, "paginate", lambda path, token: [])
    return gate_approval.run_approval()


@pytest.mark.xfail(strict=True, reason="red")
def test_the_gate_passes_a_store_session_pr_without_a_review(
    monkeypatch, tmp_path, capsys
):
    pr = pull("session/20261217T120000Z")
    assert run_gate(monkeypatch, tmp_path, pr, "session/") == 0
    out = capsys.readouterr().out
    assert "session/20261217T120000Z" in out
    assert "no approving review" in out
    assert "::error::" not in out


def test_the_gate_still_wants_a_review_on_another_store_branch(
    monkeypatch, tmp_path, capsys
):
    assert run_gate(monkeypatch, tmp_path, pull("claude/446-x"), "session/") == 1
    assert "::error::no approving review" in capsys.readouterr().out


def test_the_gate_still_wants_a_review_without_the_prefix(
    monkeypatch, tmp_path, capsys
):
    """A repository that renders no prefix, a template repo or an
    evidence store, exempts no branch, `session/` included."""
    pr = pull("session/20261217T120000Z")
    assert run_gate(monkeypatch, tmp_path, pr, None) == 1
    assert "::error::no approving review" in capsys.readouterr().out
