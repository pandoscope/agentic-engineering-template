"""`record.py promote` on an older branch of the same session (#448).

One session opens several branches over its life, and the state file
names only its newest. The backlog promotes on the pull request whose
records the verdict came from, so the verb accepts a checkout on any
session branch whose pull request is open and whose records, if it adds
any, this session wrote, and refuses every other.
"""

from __future__ import annotations

import datetime as dt
import json
import types
from pathlib import Path

import pytest

from tests.conftest import load_module
from tests.recorder_support import STORE_URL, git, install_fake_gh, make_store, rule


SESSION = "session_backlog"
RULE = "Reuses a mechanism the project already runs before designing a new one."
ACTIVE = [rule("machine-checks", "Prefers machine checks over model checks.")]
DRAFT = {
    "slug": "older-branch",
    "project": "aet",
    "question": "Does the promotion land where its verdict came from?",
    "context": "session-local facts",
    "options": [
        {
            "slot": 1,
            "label": "yes",
            "role": "prediction+recommendation",
            "rules_cited": [],
            "reasoning": "the PR holds the records",
        },
        {"slot": 2, "label": "no", "if_clause": "if only the newest counts"},
    ],
    "prediction_stream": "cold",
    "artifact_ref": None,
    "chosen_slot": 1,
    "chosen": "yes",
    "correction": False,
    "rejections": [],
    "outcome": "hit",
}


def clock(recorder, monkeypatch: pytest.MonkeyPatch, when: dt.datetime) -> None:
    """Make the recorder read `when` as now, so two opens name two branches."""

    class Frozen(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return when

    monkeypatch.setattr(
        recorder, "dt", types.SimpleNamespace(datetime=Frozen, timezone=dt.timezone)
    )


def open_branch(recorder, monkeypatch, when: dt.datetime, session: str | None) -> str:
    """Open a session branch at ``when``; ``session=None`` opens without a key."""
    clock(recorder, monkeypatch, when)
    recorder.main(["open"] + (["--session", session] if session else []))
    return "session/" + when.strftime("%Y%m%dT%H%M%SZ")


def record_one(recorder, tmp_path: Path, slug: str) -> None:
    drafts = tmp_path / f"{slug}.json"
    drafts.write_text(json.dumps([{**DRAFT, "slug": slug}]))
    recorder.main(["record", "--from", str(drafts)])


@pytest.fixture
def two_branches(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A session that recorded on `session/20261216T151324Z`, then opened
    `session/20261217T113545Z`, and is checked out on the older one again.

    Returns ``(recorder, store, older, newer)``.
    """
    store = make_store(tmp_path, ACTIVE)
    monkeypatch.setenv("DECISION_MEMORY_URL", STORE_URL)
    monkeypatch.delenv("CLAUDE_SESSION_ID", raising=False)
    recorder = load_module(
        f"older_branch_recorder_{tmp_path.name}", store / "tools" / "record.py"
    )
    utc = dt.timezone.utc
    older = open_branch(
        recorder,
        monkeypatch,
        dt.datetime(2026, 12, 16, 15, 13, 24, tzinfo=utc),
        SESSION,
    )
    record_one(recorder, tmp_path, "older-branch")
    newer = open_branch(
        recorder,
        monkeypatch,
        dt.datetime(2026, 12, 17, 11, 35, 45, tzinfo=utc),
        SESSION,
    )
    record_one(recorder, tmp_path, "newer-branch")
    git(store, "checkout", "--quiet", older)
    return recorder, store, older, newer


def promote(recorder) -> None:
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
        ]
    )


def test_promote_lands_on_an_older_branch_of_this_session(
    two_branches, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The case of #448: the commit lands on the older branch, and is pushed."""
    recorder, store, older, _ = two_branches
    install_fake_gh(tmp_path, monkeypatch, FAKE_GH_OPEN_PULLS="1")
    promote(recorder)
    assert git(store, "rev-parse", "--abbrev-ref", "HEAD").strip() == older
    assert git(store, "log", "-1", "--format=%s").strip() == f"pref-promote: {RULE}"
    advertised = git(store, "ls-remote", "origin", older).split()
    assert advertised[0] == git(store, "rev-parse", "HEAD").strip()


def test_promote_asks_the_forge_for_the_branch_open_pull_request(
    two_branches, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder, _, older, _ = two_branches
    log = install_fake_gh(tmp_path, monkeypatch, FAKE_GH_OPEN_PULLS="1")
    promote(recorder)
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    assert any(
        call[:1] == ["api"]
        and f"head=acme:{older}" in call[1]
        and "state=open" in call[1]
        for call in calls
    ), calls


def test_promote_refuses_an_older_branch_without_an_open_pull_request(
    two_branches, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder, store, older, _ = two_branches
    install_fake_gh(tmp_path, monkeypatch, FAKE_GH_OPEN_PULLS="0")
    head = git(store, "rev-parse", "HEAD")
    with pytest.raises(SystemExit) as refusal:
        promote(recorder)
    assert older in str(refusal.value)
    assert "open pull request" in str(refusal.value)
    assert git(store, "rev-parse", "HEAD") == head


def test_promote_refuses_when_the_forge_cannot_say_whether_a_pull_request_is_open(
    two_branches, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No answer is no permission: the fake refuses every call."""
    recorder, store, older, _ = two_branches
    install_fake_gh(tmp_path, monkeypatch)
    head = git(store, "rev-parse", "HEAD")
    with pytest.raises(SystemExit) as refusal:
        promote(recorder)
    assert older in str(refusal.value)
    assert git(store, "rev-parse", "HEAD") == head


def test_promote_refuses_a_session_branch_of_another_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = make_store(tmp_path, ACTIVE)
    monkeypatch.setenv("DECISION_MEMORY_URL", STORE_URL)
    monkeypatch.delenv("CLAUDE_SESSION_ID", raising=False)
    recorder = load_module(
        f"other_session_recorder_{tmp_path.name}", store / "tools" / "record.py"
    )
    utc = dt.timezone.utc
    theirs = open_branch(
        recorder,
        monkeypatch,
        dt.datetime(2026, 12, 16, 9, 0, 0, tzinfo=utc),
        "session_other",
    )
    record_one(recorder, tmp_path, "their-record")
    open_branch(
        recorder, monkeypatch, dt.datetime(2026, 12, 17, 9, 0, 0, tzinfo=utc), SESSION
    )
    git(store, "checkout", "--quiet", theirs)
    install_fake_gh(tmp_path, monkeypatch, FAKE_GH_OPEN_PULLS="1")
    head = git(store, "rev-parse", "HEAD")
    with pytest.raises(SystemExit) as refusal:
        promote(recorder)
    assert theirs in str(refusal.value)
    assert SESSION in str(refusal.value)
    assert git(store, "rev-parse", "HEAD") == head


def test_promote_still_refuses_a_branch_that_is_no_session_branch(
    two_branches, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder, store, _, _ = two_branches
    install_fake_gh(tmp_path, monkeypatch, FAKE_GH_OPEN_PULLS="1")
    git(store, "checkout", "--quiet", "main")
    with pytest.raises(SystemExit) as refusal:
        promote(recorder)
    assert "'main'" in str(refusal.value)


@pytest.fixture
def older_branch_without_records(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A session that opened `session/20261216T151324Z` and recorded nothing
    there, then opened `session/20261217T113545Z`, and is checked out on the
    older one again.

    Returns ``(recorder, store, older)``.
    """
    store = make_store(tmp_path, ACTIVE)
    monkeypatch.setenv("DECISION_MEMORY_URL", STORE_URL)
    monkeypatch.delenv("CLAUDE_SESSION_ID", raising=False)
    recorder = load_module(
        f"empty_branch_recorder_{tmp_path.name}", store / "tools" / "record.py"
    )
    utc = dt.timezone.utc
    older = open_branch(
        recorder,
        monkeypatch,
        dt.datetime(2026, 12, 16, 15, 13, 24, tzinfo=utc),
        SESSION,
    )
    open_branch(
        recorder,
        monkeypatch,
        dt.datetime(2026, 12, 17, 11, 35, 45, tzinfo=utc),
        SESSION,
    )
    record_one(recorder, tmp_path, "newer-branch")
    git(store, "checkout", "--quiet", older)
    return recorder, store, older


def test_promote_lands_on_an_older_branch_without_records(
    older_branch_without_records, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No record names another session, so the branch passes as this session's."""
    recorder, store, older = older_branch_without_records
    install_fake_gh(tmp_path, monkeypatch, FAKE_GH_OPEN_PULLS="1")
    promote(recorder)
    assert git(store, "rev-parse", "--abbrev-ref", "HEAD").strip() == older
    assert git(store, "log", "-1", "--format=%s").strip() == f"pref-promote: {RULE}"


def test_promote_refuses_an_older_branch_without_records_and_without_an_open_pull_request(
    older_branch_without_records, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder, store, older = older_branch_without_records
    install_fake_gh(tmp_path, monkeypatch, FAKE_GH_OPEN_PULLS="0")
    head = git(store, "rev-parse", "HEAD")
    with pytest.raises(SystemExit) as refusal:
        promote(recorder)
    assert older in str(refusal.value)
    assert "open pull request" in str(refusal.value)
    assert git(store, "rev-parse", "HEAD") == head


def keyless_session(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    record_on_older: bool,
    session_key: str,
):
    """A session whose state file names no session.

    It opens `session/20261216T151324Z` with no `--session` and no
    CLAUDE_SESSION_ID, records there if ``record_on_older``, opens
    `session/20261217T113545Z` the same way, and is checked out on the older
    one again. ``session_key`` is "null" to keep the `session: null` that
    `open` wrote, or "missing" to drop the key from the state file.

    Returns ``(recorder, store, older)``.
    """
    store = make_store(tmp_path, ACTIVE)
    monkeypatch.setenv("DECISION_MEMORY_URL", STORE_URL)
    monkeypatch.delenv("CLAUDE_SESSION_ID", raising=False)
    recorder = load_module(
        f"keyless_recorder_{tmp_path.name}", store / "tools" / "record.py"
    )
    utc = dt.timezone.utc
    older = open_branch(
        recorder,
        monkeypatch,
        dt.datetime(2026, 12, 16, 15, 13, 24, tzinfo=utc),
        None,
    )
    if record_on_older:
        record_one(recorder, tmp_path, "older-branch")
    open_branch(
        recorder,
        monkeypatch,
        dt.datetime(2026, 12, 17, 11, 35, 45, tzinfo=utc),
        None,
    )
    git(store, "checkout", "--quiet", older)
    state_path = store / ".recorder-session.json"
    state = json.loads(state_path.read_text())
    assert state["session"] is None
    if session_key == "missing":
        del state["session"]
    state_path.write_text(json.dumps(state))
    return recorder, store, older


@pytest.mark.parametrize("session_key", ["null", "missing"])
def test_promote_lands_on_an_older_branch_without_records_when_the_state_names_no_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, session_key: str
) -> None:
    """The empty set of record sessions passes with or without a session key."""
    recorder, store, older = keyless_session(
        tmp_path, monkeypatch, record_on_older=False, session_key=session_key
    )
    install_fake_gh(tmp_path, monkeypatch, FAKE_GH_OPEN_PULLS="1")
    promote(recorder)
    assert git(store, "rev-parse", "--abbrev-ref", "HEAD").strip() == older
    assert git(store, "log", "-1", "--format=%s").strip() == f"pref-promote: {RULE}"


@pytest.mark.parametrize("session_key", ["null", "missing"])
def test_promote_refuses_an_older_branch_with_records_when_the_state_names_no_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, session_key: str
) -> None:
    """A branch that holds records needs the state file's session key."""
    recorder, store, older = keyless_session(
        tmp_path, monkeypatch, record_on_older=True, session_key=session_key
    )
    install_fake_gh(tmp_path, monkeypatch, FAKE_GH_OPEN_PULLS="1")
    head = git(store, "rev-parse", "HEAD")
    with pytest.raises(SystemExit) as refusal:
        promote(recorder)
    assert older in str(refusal.value)
    assert git(store, "rev-parse", "HEAD") == head
