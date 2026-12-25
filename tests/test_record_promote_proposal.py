"""`record.py promote --proposal`: the promotion commit also holds the
change or the deletion of the promoted proposal (#449, finding 0 of
review_spec-fidelity_sonnet_aet455_2).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.conftest import load_module
from tests.recorder_support import STORE_URL, git, install_fake_gh, make_store
from tests.test_record_empty import is_pushed
from tests.test_record_flow import violation
from tests.test_record_promote import ACTIVE, RULE, promote

PROPOSAL = "proposals/2026-12-11-reuse.md"
OTHER = "proposals/2026-12-12-other.md"


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A recorder with an open session on a store that holds two proposals.

    Returns ``(recorder, store)``.
    """
    store = make_store(tmp_path, ACTIVE)
    (store / "proposals").mkdir()
    for name in (PROPOSAL, OTHER):
        (store / name).write_text(f"# Proposal\n\n- {RULE}\n", encoding="utf-8")
    git(store, "add", "proposals")
    git(store, "commit", "--quiet", "-m", "chore: seed proposals")
    git(store, "push", "--quiet", "origin", "main")
    monkeypatch.setenv("DECISION_MEMORY_URL", STORE_URL)
    install_fake_gh(tmp_path, monkeypatch)
    recorder = load_module(
        f"promote_proposal_recorder_{tmp_path.name}", store / "tools" / "record.py"
    )
    recorder.main(["open"])
    return recorder, store


def delete_staged(store: Path) -> None:
    git(store, "rm", "--quiet", PROPOSAL)


def delete_unstaged(store: Path) -> None:
    (store / PROPOSAL).unlink()


def change_staged(store: Path) -> None:
    (store / PROPOSAL).write_text("promoted\n", encoding="utf-8")
    git(store, "add", PROPOSAL)


def change_unstaged(store: Path) -> None:
    (store / PROPOSAL).write_text("promoted\n", encoding="utf-8")


@pytest.mark.parametrize(
    "edit, status",
    [
        (delete_staged, "D"),
        (delete_unstaged, "D"),
        (change_staged, "M"),
        (change_unstaged, "M"),
    ],
)
def test_the_promotion_commit_holds_the_change_of_its_proposal(
    session, edit, status
) -> None:
    recorder, store = session
    edit(store)
    promote(recorder, "--proposal", PROPOSAL)
    assert git(store, "show", "--name-status", "--format=", "HEAD").splitlines() == [
        "M\tpreferences.json",
        "M\tpreferences.txt",
        f"{status}\t{PROPOSAL}",
    ]
    assert git(store, "status", "--porcelain") == ""
    assert is_pushed(store)
    assert violation(store) is None


def refused(recorder, store: Path, *extra: str) -> str:
    """The message with which `promote` refuses, having written nothing."""
    head = git(store, "rev-parse", "HEAD")
    status = git(store, "status", "--porcelain")
    with pytest.raises(SystemExit) as refusal:
        promote(recorder, *extra)
    assert git(store, "rev-parse", "HEAD") == head
    assert git(store, "status", "--porcelain") == status
    return str(refusal.value)


MAY_CHANGE = (
    "preferences.json (change), preferences.txt (change), "
    "proposals/{name}.md (change or delete, at most 1)"
)


@pytest.mark.parametrize("extra", [[], ["--proposal", PROPOSAL]])
def test_another_staged_file_is_refused_with_what_the_kind_may_change(
    session, extra
) -> None:
    recorder, store = session
    delete_unstaged(store)
    git(store, "rm", "--quiet", OTHER)
    message = refused(recorder, store, *extra)
    assert OTHER in message and MAY_CHANGE in message


def test_a_staged_proposal_without_the_option_is_refused(session) -> None:
    recorder, store = session
    delete_staged(store)
    message = refused(recorder, store)
    assert PROPOSAL in message and MAY_CHANGE in message


@pytest.mark.parametrize(
    "path", ["tools/record.py", "preferences.json", "proposals/a/b.md"]
)
def test_a_file_that_is_no_proposal_is_refused(session, path) -> None:
    message = refused(*session, "--proposal", path)
    assert path in message and MAY_CHANGE in message


def test_a_new_proposal_is_refused(session) -> None:
    """The kind may change or delete a proposal, not add one."""
    recorder, store = session
    (store / "proposals" / "new.md").write_text("new\n", encoding="utf-8")
    message = refused(recorder, store, "--proposal", "proposals/new.md")
    assert "may not add proposals/new.md" in message and MAY_CHANGE in message


def test_an_unchanged_proposal_is_refused(session) -> None:
    message = refused(*session, "--proposal", PROPOSAL)
    assert f"{PROPOSAL} is unchanged" in message


def test_a_proposal_the_store_never_held_is_refused(session) -> None:
    message = refused(*session, "--proposal", "proposals/typo.md")
    assert "proposals/typo.md does not exist" in message
