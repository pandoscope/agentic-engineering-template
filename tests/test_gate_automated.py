"""The skip a bot's maintenance PR gets, in both gates that grant it.

It holds only while every commit of the PR is the bot's own (#326).
"""

import json
from urllib.parse import parse_qs, urlsplit

import pytest

from tests.gate_support import (
    gate_api,
    gate_approval,
    gate_automated,
    gate_ticket,
)
from tests.merge_support import KEYWORDS_PATH

BOT = "pandoscope-release-bot[bot]"
AGENT = "pando-ramet"
APPROVED = {
    "user": {"login": "principal"},
    "state": "APPROVED",
    "commit_id": "headsha",
}


def commit(sha="b071111aaaa", author=BOT, committer="web-flow", verified=True):
    """A commit as `GET /pulls/{n}/commits` lists it; by default one the
    bot created through the API and GitHub signed."""
    return {
        "sha": sha,
        "author": author and {"login": author},
        "committer": committer and {"login": committer},
        "commit": {"verification": {"verified": verified}},
    }


def bot_pr(author=BOT, labels=("automated",), body="No ticket named.", count=1):
    """A template update PR as `GET /pulls/{n}` returns it."""
    return {
        "number": 3,
        "body": body,
        "commits": count,
        "head": {"ref": "chore/template-update-v9.9.9", "sha": "headsha"},
        "labels": [{"name": name} for name in labels],
        "user": {"login": author},
    }


def judge(monkeypatch, tmp_path, pr, commits=(), reviews=()):
    """The exit codes of the ticket gate and the approval gate for `pr`,
    whose commits and reviews the API serves page by page."""
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": pr}))
    approvers = tmp_path / "merge-approvers.json"
    approvers.write_text('{"approvers": ["principal"]}')
    for key, value in {
        "GITHUB_EVENT_PATH": event,
        "GITHUB_REPOSITORY": "o/r",
        "GH_TOKEN": "t",
        "REFERENCE_KEYWORDS": KEYWORDS_PATH,
        "MERGE_APPROVERS": approvers,
    }.items():
        monkeypatch.setenv(key, str(value))
    lists = {
        "/repos/o/r/pulls/3/commits": list(commits),
        "/repos/o/r/pulls/3/reviews": list(reviews),
        "/repos/o/r/issues/7/timeline": [],
    }

    def fetch(path, token):
        url = urlsplit(path)
        if url.path == "/repos/o/r/pulls/3":
            return pr
        page = int(parse_qs(url.query)["page"][0])
        return lists[url.path][(page - 1) * 100 : page * 100]

    monkeypatch.setattr(gate_api, "fetch", fetch)
    monkeypatch.setattr(gate_ticket, "fetch", fetch)
    return gate_ticket.run_ticket(), gate_approval.run_approval()


def test_a_bot_pr_with_only_bot_commits_passes_both_gates(monkeypatch, tmp_path):
    commits = [commit("b071111aaaa"), commit("b072222aaaa")]
    assert judge(monkeypatch, tmp_path, bot_pr(count=2), commits) == (0, 0)


@pytest.mark.parametrize(
    "pr", [bot_pr(author=AGENT), bot_pr(labels=())], ids=["not a bot", "no label"]
)
def test_the_skip_needs_the_bot_and_the_label(monkeypatch, tmp_path, pr):
    assert not gate_automated.is_automated(pr)
    assert judge(monkeypatch, tmp_path, pr, [commit()]) == (1, 1)


FOREIGN = {
    "another author": commit("f0e1111aaaa", author="claude", committer="claude"),
    "another author in the web editor": commit("f0e1111aaaa", author=AGENT),
    "a rebase by another account": commit("f0e1111aaaa", committer=AGENT),
    "no verified signature": commit("f0e1111aaaa", verified=False),
    "an author without an account": commit("f0e1111aaaa", author=None),
    "a committer without an account": commit("f0e1111aaaa", committer=None),
}


@pytest.mark.parametrize("foreign", FOREIGN.values(), ids=FOREIGN)
def test_a_foreign_commit_ends_the_skip_in_both_gates(
    monkeypatch, tmp_path, capsys, foreign
):
    """pandoscope/meta#180: a session's commit on the bot's branch.
    pandoscope/site#19: a rebase that kept the bot as the author. Both
    messages name the first such commit, not a later one."""
    commits = [commit(), foreign, commit("1a7e111aaaa", author=AGENT)]
    assert judge(monkeypatch, tmp_path, bot_pr(count=3), commits) == (1, 1)
    out = capsys.readouterr().out
    assert out.count("commit f0e1111 ") == 2
    assert "1a7e111" not in out


def test_after_a_foreign_commit_each_gate_asks_for_its_own_evidence(
    monkeypatch, tmp_path
):
    commits = [commit(), FOREIGN["another author"]]
    unnamed = bot_pr(count=2)
    ticketed = bot_pr(count=2, body="ADVANCES #7")
    assert judge(monkeypatch, tmp_path, unnamed, commits, [APPROVED]) == (1, 0)
    assert judge(monkeypatch, tmp_path, ticketed, commits) == (0, 1)
    assert judge(monkeypatch, tmp_path, ticketed, commits, [APPROVED]) == (0, 0)


@pytest.mark.xfail(strict=True)
@pytest.mark.parametrize(
    ("served", "count"),
    [(250, 251), (250, 250), (0, 1), (1, None)],
    ids=["past the cap", "at the cap", "one missing", "no count to check against"],
)
def test_a_commit_list_that_may_be_cut_off_gets_no_skip(
    monkeypatch, tmp_path, capsys, served, count
):
    """The API lists at most 250 commits. A commit it leaves out was
    never judged, so the skip does not hold. A list of exactly 250 may
    be a cut one."""
    commits = [commit()] * served
    assert judge(monkeypatch, tmp_path, bot_pr(count=count), commits) == (1, 1)
    assert capsys.readouterr().out.count(f"lists {served} commits") == 2


def test_the_longest_whole_list_keeps_the_skip(monkeypatch, tmp_path):
    commits = [commit()] * 249
    assert judge(monkeypatch, tmp_path, bot_pr(count=249), commits) == (0, 0)
