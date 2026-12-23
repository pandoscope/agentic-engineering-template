"""`record.py extract` and `record.py confirm-prediction` write the two
commits of the session flow that change no file (#449).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.conftest import load_module
from tests.gate_support import gate_session
from tests.recorder_support import (
    FLOW_PATH,
    STORE_SOURCE,
    STORE_URL,
    git,
    install_fake_gh,
    make_store,
)
from tests.test_record_flow import DRAFT, edit_flow, last_subject, session_commits

SESSION_LINK = "https://claude.ai/code/session_asked"


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A recorder with an open session that holds two predictions.

    Returns ``(recorder, store, ids)``.
    """
    store = make_store(tmp_path, [])
    monkeypatch.setenv("DECISION_MEMORY_URL", STORE_URL)
    install_fake_gh(tmp_path, monkeypatch)
    recorder = load_module(
        f"empty_recorder_{tmp_path.name}", store / "tools" / "record.py"
    )
    recorder.main(["open"])
    drafts = tmp_path / "drafts.json"
    drafts.write_text(json.dumps([{**DRAFT, "slug": slug} for slug in ("one", "two")]))
    recorder.main(["record", "--predict", "--from", str(drafts)])
    ids = sorted(path.stem for path in (store / "predictions").glob("*.json"))
    return recorder, store, ids


def confirm(recorder, prediction_id: str, **overrides: str) -> int:
    values = {
        "--id": prediction_id,
        "--question": "Do you confirm the choice of one?",
        "--answer": "Yes, agreed.",
        "--session-link": SESSION_LINK,
        **overrides,
    }
    return recorder.main(
        ["confirm-prediction", *[word for pair in values.items() for word in pair]]
    )


def body(store: Path) -> str:
    return git(store, "log", "-1", "--format=%b").strip()


def changed_files(store: Path) -> str:
    return git(store, "show", "--name-only", "--format=", "HEAD").strip()


def is_pushed(store: Path) -> bool:
    head = git(store, "rev-parse", "HEAD")
    return head == git(store, "rev-parse", "@{upstream}")


def violation(store: Path) -> str | None:
    flow = json.loads((store / FLOW_PATH).read_text(encoding="utf-8"))
    return gate_session.flow_violation(session_commits(store), flow)


# extract


@pytest.mark.xfail(strict=True, reason="red")
def test_extract_writes_and_pushes_the_empty_pass_commit(session) -> None:
    recorder, store, _ = session
    recorder.main(
        ["extract", "--summary", "4 records —\n 1 proposal", "--body", "Miss: a."]
    )
    assert last_subject(store) == "pref-extract: 4 records — 1 proposal"
    assert body(store) == "Miss: a."
    assert changed_files(store) == ""
    assert is_pushed(store)


@pytest.mark.xfail(strict=True, reason="red")
def test_extract_takes_its_subject_from_the_flow_file(session) -> None:
    recorder, store, _ = session
    edit_flow(store, "pref-extract", subject="pref-extract: pass {summary}")
    recorder.main(["extract", "--summary", "no records"])
    assert last_subject(store) == "pref-extract: pass no records"


@pytest.mark.xfail(strict=True, reason="red")
def test_extract_refuses_an_empty_summary(session) -> None:
    recorder, store, _ = session
    before = git(store, "rev-parse", "HEAD")
    with pytest.raises(SystemExit, match="summary"):
        recorder.main(["extract", "--summary", "  "])
    assert git(store, "rev-parse", "HEAD") == before


@pytest.mark.xfail(strict=True, reason="red")
def test_extract_refuses_a_branch_that_is_no_session_branch(session) -> None:
    recorder, store, _ = session
    git(store, "checkout", "--quiet", "main")
    before = git(store, "rev-parse", "HEAD")
    with pytest.raises(SystemExit, match="'main'"):
        recorder.main(["extract", "--summary", "no records"])
    assert git(store, "rev-parse", "HEAD") == before


# confirm-prediction


@pytest.mark.xfail(strict=True, reason="red")
def test_a_confirmation_quotes_the_question_the_answer_and_the_session(
    session,
) -> None:
    recorder, store, ids = session
    confirm(recorder, ids[0], **{"--answer": "Yes,\nagreed."})
    assert last_subject(store) == f"pred-confirm: {ids[0]}"
    assert body(store).splitlines() == [
        "Asked: Do you confirm the choice of one?",
        "Answer: Yes, agreed.",
        f"Session: {SESSION_LINK}",
    ]
    assert changed_files(store) == ""
    assert is_pushed(store)


@pytest.mark.xfail(strict=True, reason="red")
def test_the_check_accepts_a_prediction_once_its_confirmation_is_written(
    session,
) -> None:
    """One commit confirms one prediction, so the check names the second
    until it has a confirmation of its own."""
    recorder, store, ids = session
    assert ids[0] in violation(store)
    confirm(recorder, ids[0])
    assert ids[1] in violation(store) and ids[0] not in violation(store)
    confirm(recorder, ids[1])
    assert violation(store) is None


@pytest.mark.xfail(strict=True, reason="red")
@pytest.mark.parametrize("argument", ["--question", "--answer", "--session-link"])
@pytest.mark.parametrize("empty", ["", " \n", '""'])
def test_a_confirmation_with_an_empty_line_is_refused(session, argument, empty) -> None:
    recorder, store, ids = session
    before = git(store, "rev-parse", "HEAD")
    with pytest.raises(SystemExit, match=argument):
        confirm(recorder, ids[0], **{argument: empty})
    assert git(store, "rev-parse", "HEAD") == before


@pytest.mark.xfail(strict=True, reason="red")
def test_a_confirmation_of_an_unknown_prediction_is_refused(session) -> None:
    recorder, store, _ = session
    before = git(store, "rev-parse", "HEAD")
    with pytest.raises(SystemExit, match="no-such-prediction"):
        confirm(recorder, "no-such-prediction")
    assert git(store, "rev-parse", "HEAD") == before


@pytest.mark.xfail(strict=True, reason="red")
def test_a_confirmation_off_a_session_branch_is_refused(session) -> None:
    recorder, store, ids = session
    git(store, "checkout", "--quiet", "-b", "claude/other")
    with pytest.raises(SystemExit, match="claude/other"):
        confirm(recorder, ids[0])
    assert last_subject(store).startswith("prediction(")


@pytest.mark.xfail(strict=True, reason="red")
def test_the_commit_lint_accepts_a_confirmation() -> None:
    guards = load_module(
        "empty_guards", STORE_SOURCE / ".github" / "guards" / "guards.py"
    )
    assert guards.check_commit_subject("pred-confirm: 20261223T000000Z-one") is None
