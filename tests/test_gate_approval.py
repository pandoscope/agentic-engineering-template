"""The `approval` subcommand: an allowlisted human's latest review
approves the current head commit, or authored the PR (#187).
"""

import json


import pytest

from tests.gate_support import (
    ROOT,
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


def pull(ref, head_repo=STORE, base_repo=STORE, author="session-user", commits=1):
    return {
        "commits": commits,
        "number": 7,
        "user": {"login": author},
        "labels": [],
        "head": {"ref": ref, "sha": "headsha", "repo": {"full_name": head_repo}},
        "base": {"repo": {"full_name": base_repo}},
    }


def test_a_session_branch_of_the_store_is_exempt():
    assert gate_approval.session_exempt(pull("session/20261217T120000Z"), "session/")


def test_another_branch_of_the_store_is_not_exempt():
    assert not gate_approval.session_exempt(pull("claude/446-x"), "session/")
    assert not gate_approval.session_exempt(pull("template-update"), "session/")
    assert not gate_approval.session_exempt(pull("sessions/x"), "session/")


def test_a_session_branch_of_a_fork_is_not_exempt():
    pr = pull("session/20261217T120000Z", head_repo="stranger/decision-memory")
    assert not gate_approval.session_exempt(pr, "session/")


def test_a_deleted_head_repository_is_not_exempt():
    pr = pull("session/20261217T120000Z")
    pr["head"]["repo"] = None
    assert not gate_approval.session_exempt(pr, "session/")


def test_no_prefix_exempts_nothing():
    assert not gate_approval.session_exempt(pull("session/20261217T120000Z"), "")


FLOW_FILE = ROOT / "decision-memory" / ".github" / "session-flow.json"
RECORD = ("decision(skills): x — y", [("added", "decisions/x.json")])


def run_gate(
    monkeypatch, tmp_path, pr, prefix, commits=(RECORD,), reviews=(), diff=None, merge=0
):
    """Run the approval job against `pr`, whose commits are `commits`,
    each a `(message, [(status, path), ...])` pair, and whose reviews
    are `reviews`. `diff` lists the files of the pull request as a whole,
    by default those of its commits; the commit number `merge`, counted
    from 1, has two parents."""
    if diff is None:
        diff = [file for _, files in commits for file in files]
    shas = [f"{index:07d}cafe" for index in range(1, len(commits) + 1)]
    served = {
        f"/repos/{STORE}/pulls/7/reviews": list(reviews),
        f"/repos/{STORE}/pulls/7/commits": [
            {
                "sha": sha,
                "commit": {"message": message},
                "parents": [{"sha": "p"}] * (2 if index == merge else 1),
            }
            for index, (sha, (message, _)) in enumerate(zip(shas, commits), 1)
        ],
        f"/repos/{STORE}/pulls/7/files": [
            {"status": status, "filename": path} for status, path in diff
        ],
    }
    for sha, (_, files) in zip(shas, commits):
        served[f"/repos/{STORE}/commits/{sha}"] = [
            {"status": status, "filename": path} for status, path in files
        ]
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
        monkeypatch.delenv("SESSION_FLOW", raising=False)
    else:
        monkeypatch.setenv("APPROVAL_EXEMPT_HEAD_PREFIX", prefix)
        monkeypatch.setenv("SESSION_FLOW", str(FLOW_FILE))
    monkeypatch.setattr(gate_approval, "live_pr", lambda payload, token: payload)
    monkeypatch.setattr(
        gate_approval, "paginate", lambda path, token, key=None: served[path]
    )
    return gate_approval.run_approval()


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


# A session pull request is exempt only while its commits stay within the
# session flow (#449).

SESSION = "session/20261217T120000Z"
PREDICTION = ("prediction(skills): a — y", [("added", "predictions/a.json")])
CONFIRMATION = ("pred-confirm: a\n\nAsked: Is it so?\nAnswer: yes\nSession: s", [])


@pytest.mark.parametrize(
    "commits, named",
    [
        ([RECORD, ("chore: tidy", [])], ["0000002", "chore: tidy"]),
        (
            [("decision(skills): x", [*RECORD[1], ("modified", "preferences.json")])],
            ["0000001", "preferences.json"],
        ),
        (
            [("decision(skills): x", [("modified", ".github/workflows/ci-ok.yml")])],
            ["0000001", ".github/workflows/ci-ok.yml"],
        ),
        ([PREDICTION], ["0000001", "predictions/a.json"]),
        (
            [PREDICTION, ("pred-confirm: a\n\nAsked: Is it so?\nAnswer:", [])],
            ["0000001", "predictions/a.json"],
        ),
    ],
)
def test_a_session_pr_outside_the_flow_needs_the_review(
    monkeypatch, tmp_path, capsys, commits, named
):
    pr = pull(SESSION, commits=len(commits))
    assert run_gate(monkeypatch, tmp_path, pr, "session/", commits) == 1
    errors = [
        line for line in capsys.readouterr().out.splitlines() if "::error::" in line
    ]
    assert all(name in errors[0] for name in named)
    assert "no approving review" in errors[1]


def test_a_confirmed_prediction_needs_no_review(monkeypatch, tmp_path):
    pr = pull(SESSION, commits=2)
    commits = [PREDICTION, CONFIRMATION]
    assert run_gate(monkeypatch, tmp_path, pr, "session/", commits) == 0


def test_the_principals_approval_passes_a_session_pr_outside_the_flow(
    monkeypatch, tmp_path, capsys
):
    commits = [("chore: tidy", [])]
    approval = review("principal", "APPROVED")
    args = (monkeypatch, tmp_path, pull(SESSION), "session/", commits, [approval])
    assert run_gate(*args) == 0
    assert "::error::" not in capsys.readouterr().out


def test_a_commit_list_the_api_cut_short_is_not_exempt(monkeypatch, tmp_path, capsys):
    """The API lists at most 250 commits of a pull request. What it left
    out was never judged."""
    pr = pull(SESSION, commits=251)
    assert run_gate(monkeypatch, tmp_path, pr, "session/") == 1
    assert "1 of 251 commits" in capsys.readouterr().out


def test_a_file_list_the_api_cut_short_is_not_exempt(monkeypatch, tmp_path, capsys):
    """The API lists at most 3000 files of a commit."""
    files = [("added", f"proposals/{index}.md") for index in range(3000)]
    commits = [("pref-proposal: r", files)]
    assert run_gate(monkeypatch, tmp_path, pull(SESSION), "session/", commits) == 1
    assert "0000001" in capsys.readouterr().out


SYNC = ("pref-extract: sync", [])


def test_a_merge_commit_needs_the_review(monkeypatch, tmp_path, capsys):
    """The first lock of review 3 of #455, finding 0: the commit is named
    even where the pull request as a whole stays within the flow."""
    commits = [RECORD, SYNC]
    pr = pull(SESSION, commits=2)
    assert run_gate(monkeypatch, tmp_path, pr, "session/", commits, merge=2) == 1
    error = capsys.readouterr().out.splitlines()[0]
    assert "::error::" in error
    assert "0000002" in error and "merge commit" in error


def test_a_net_change_no_commit_lists_needs_the_review(monkeypatch, tmp_path, capsys):
    """The second lock: the path is named even where every commit passes."""
    diff = [*RECORD[1], ("modified", ".github/workflows/guards.yml")]
    commits = [RECORD, SYNC]
    pr = pull(SESSION, commits=2)
    assert run_gate(monkeypatch, tmp_path, pr, "session/", commits, diff=diff) == 1
    error = capsys.readouterr().out.splitlines()[0]
    assert "::error::" in error
    assert ".github/workflows/guards.yml" in error


def test_a_net_diff_the_api_cut_short_is_not_exempt(monkeypatch, tmp_path, capsys):
    """The API lists at most 3000 files of a pull request."""
    diff = [("added", f"proposals/{index}.md") for index in range(3000)]
    args = (monkeypatch, tmp_path, pull(SESSION), "session/")
    assert run_gate(*args, diff=diff) == 1
    assert "this pull request changes 3000 files" in capsys.readouterr().out


def test_a_prefix_without_a_flow_file_fails(monkeypatch, tmp_path):
    monkeypatch.setitem(globals(), "FLOW_FILE", tmp_path / "missing.json")
    with pytest.raises(FileNotFoundError):
        run_gate(monkeypatch, tmp_path, pull(SESSION), "session/")
