"""The skip a bot's maintenance PR gets, in both gates that grant it."""

import json

import pytest

from tests.gate_support import (
    gate_approval,
    gate_automated,
    gate_ticket,
)
from tests.merge_support import KEYWORDS_PATH

BOT = "pandoscope-release-bot[bot]"
AGENT = "pando-ramet"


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


def judge(monkeypatch, tmp_path, pr, reviews=()):
    """The exit codes of the ticket gate and the approval gate for `pr`,
    whose reviews the API serves."""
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
    lists = {"/repos/o/r/pulls/3/reviews": list(reviews)}
    monkeypatch.setattr(gate_ticket, "fetch", lambda path, token: pr)
    monkeypatch.setattr(gate_approval, "paginate", lambda path, token: lists[path])
    return gate_ticket.run_ticket(), gate_approval.run_approval()


def test_a_bot_pr_with_the_label_passes_both_gates(monkeypatch, tmp_path):
    assert judge(monkeypatch, tmp_path, bot_pr()) == (0, 0)


@pytest.mark.parametrize(
    "pr", [bot_pr(author=AGENT), bot_pr(labels=())], ids=["not a bot", "no label"]
)
def test_the_skip_needs_the_bot_and_the_label(monkeypatch, tmp_path, pr):
    assert not gate_automated.is_automated(pr)
    assert judge(monkeypatch, tmp_path, pr) == (1, 1)
