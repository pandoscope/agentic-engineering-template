"""`record.py promote --override` on a branch whose records name no session (#452).

A record written while the session's identity did not resolve holds
`"session": null`, and records are append-only. The verb accepts such a
branch only with the principal's own sentence, stores the sentence in
the promotion commit, and never lets it cover another session's record.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

from tests.conftest import load_module
from tests.recorder_support import STORE_URL, git, install_fake_gh, make_store
from tests.test_record_promote_older_branch import (
    ACTIVE,
    RULE,
    SESSION,
    open_branch,
    record_one,
)

SENTENCE = "Yes, the records on that branch are yours: promote there."


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Build a store checked out on an older branch with an open pull request.

    Returns ``build(*writers)``, which adds one record per writer to
    `session/20261216T151324Z`, a None writer giving `"session": null`,
    then opens `session/20261217T113545Z` as SESSION and checks the older
    branch out again. ``build`` returns ``(recorder, store, older)``.
    """

    def build(*writers: str | None):
        store = make_store(tmp_path, ACTIVE)
        monkeypatch.setenv("DECISION_MEMORY_URL", STORE_URL)
        monkeypatch.delenv("CLAUDE_SESSION_ID", raising=False)
        recorder = load_module(
            f"override_recorder_{tmp_path.name}", store / "tools" / "record.py"
        )
        utc = dt.timezone.utc
        first = dt.datetime(2026, 12, 16, 15, 13, 24, tzinfo=utc)
        older = open_branch(recorder, monkeypatch, first, writers[0])
        record_one(recorder, tmp_path, "record-0")
        for number, writer in enumerate(writers[1:], start=1):
            # A later writer records on a branch of its own, which then
            # moves onto the older one.
            later = first + dt.timedelta(minutes=number)
            theirs = open_branch(recorder, monkeypatch, later, writer)
            record_one(recorder, tmp_path, f"record-{number}")
            git(store, "checkout", "--quiet", older)
            git(store, "cherry-pick", theirs)
        newest = dt.datetime(2026, 12, 17, 11, 35, 45, tzinfo=utc)
        open_branch(recorder, monkeypatch, newest, SESSION)
        git(store, "checkout", "--quiet", older)
        install_fake_gh(tmp_path, monkeypatch, FAKE_GH_OPEN_PULLS="1")
        return recorder, store, older

    return build


def promote(recorder, *extra: str) -> None:
    recorder.main(
        [
            "promote",
            "--rule",
            RULE,
            "--id",
            "reuse-mechanism",
            "--verdict",
            "Promote as recommended.",
            "--session-link",
            "https://claude.ai/code/session_backlog",
            *extra,
        ]
    )


def refusal(recorder, store: Path, *extra: str) -> str:
    """The error of a promotion that must be refused, with nothing committed."""
    head = git(store, "rev-parse", "HEAD")
    with pytest.raises(SystemExit) as refused:
        promote(recorder, *extra)
    assert git(store, "rev-parse", "HEAD") == head
    assert git(store, "status", "--porcelain") == ""
    return str(refused.value)


@pytest.mark.xfail(strict=True)
@pytest.mark.parametrize("sentence", ["", " \n "], ids=["empty", "blank"])
@pytest.mark.parametrize("writer", [None, SESSION], ids=["no-session", "this-session"])
def test_promote_refuses_an_empty_override(
    checkout, writer: str | None, sentence: str
) -> None:
    """Refused as empty also where the branch passes without an override."""
    recorder, store, _ = checkout(writer)
    assert "--override is empty" in refusal(recorder, store, "--override", sentence)
