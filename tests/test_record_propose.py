"""`record.py propose` writes every `pref-proposal` commit: a proposal of
any content, and a change to an existing one (#449, finding 1 of
review_spec-fidelity_sonnet_aet455_2).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.conftest import load_module
from tests.recorder_support import (
    STORE_URL,
    git,
    install_fake_gh,
    make_store,
    rule,
)
from tests.test_record_empty import changed_files, is_pushed
from tests.test_record_flow import edit_flow, last_subject, violation

PROPOSAL = "proposals/2026-07-30-scopes-a-document.md"
GAIN = "scopes-a-document gains a third session"
REORDER = "move machine-checks above simplest-shape (3 contests, 3 wins)"
REORDER_TEXT = """# Reorder: machine-checks above simplest-shape

[[machine-checks]] beat [[simplest-shape]] in 3 of 3 contests:

- 20261101T101500Z-a
- 20261102T101500Z-b
- 20261103T101500Z-c
"""


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A recorder with an open session on a store that holds one proposal.

    Returns ``(recorder, store)``.
    """
    rules = [
        rule("simplest-shape", "Takes the simplest shape."),
        rule("machine-checks", "Prefers machine checks."),
    ]
    store = make_store(tmp_path, rules)
    (store / "proposals").mkdir()
    (store / PROPOSAL).write_text("Two sessions.\n", encoding="utf-8")
    git(store, "add", "proposals")
    git(store, "commit", "--quiet", "-m", "chore: seed a proposal")
    git(store, "push", "--quiet", "origin", "main")
    monkeypatch.setenv("DECISION_MEMORY_URL", STORE_URL)
    install_fake_gh(tmp_path, monkeypatch)
    recorder = load_module(
        f"propose_recorder_{tmp_path.name}", store / "tools" / "record.py"
    )
    recorder.main(["open"])
    return recorder, store


def add_evidence(store: Path) -> None:
    with open(store / PROPOSAL, "a", encoding="utf-8") as proposal:
        proposal.write("\nA third session agrees.\n")


def refused(recorder, store: Path, argv: list[str], match: str) -> None:
    """Assert that `propose` refuses `argv` and writes nothing."""
    head = git(store, "rev-parse", "HEAD")
    status = git(store, "status", "--porcelain")
    with pytest.raises(SystemExit, match=match):
        recorder.main(["propose", *argv])
    assert git(store, "rev-parse", "HEAD") == head
    assert git(store, "status", "--porcelain") == status


# --proposal: a change to an existing file


@pytest.mark.parametrize("staged", [False, True])
def test_added_evidence_is_committed_within_the_flow(session, staged) -> None:
    recorder, store = session
    add_evidence(store)
    if staged:
        git(store, "add", PROPOSAL)
    recorder.main(["propose", "--rule", GAIN, "--proposal", PROPOSAL])
    assert last_subject(store) == f"pref-proposal: {GAIN}"
    assert changed_files(store) == PROPOSAL
    assert git(store, "show", f"HEAD:{PROPOSAL}") == (
        "Two sessions.\n\nA third session agrees.\n"
    )
    assert is_pushed(store)
    assert violation(store) is None


def test_a_change_takes_its_subject_from_the_flow_file(session) -> None:
    recorder, store = session
    edit_flow(store, "pref-proposal", subject="pref-proposal: new {rule}")
    add_evidence(store)
    recorder.main(["propose", "--rule", GAIN, "--proposal", PROPOSAL])
    assert last_subject(store) == f"pref-proposal: new {GAIN}"


def test_an_unchanged_proposal_is_refused(session) -> None:
    argv = ["--rule", GAIN, "--proposal", PROPOSAL]
    refused(*session, argv, "is unchanged")


def test_a_deleted_proposal_is_refused(session) -> None:
    recorder, store = session
    (store / PROPOSAL).unlink()
    argv = ["--rule", GAIN, "--proposal", PROPOSAL]
    refused(recorder, store, argv, f"may not delete {PROPOSAL}")


def test_a_file_outside_the_proposals_is_refused(session) -> None:
    recorder, store = session
    (store / "tools" / "record.py").write_text("changed\n", encoding="utf-8")
    argv = ["--rule", GAIN, "--proposal", "tools/record.py"]
    refused(recorder, store, argv, r"tools/record\.py is no proposal")


@pytest.mark.parametrize("renames", ["true", "copies", "false"])
def test_a_staged_rename_is_refused_for_the_deletion_it_holds(session, renames) -> None:
    """Review 3 of #455, finding 1: git showed the rename by its new path
    alone, and the deletion of the old proposal went into the commit."""
    recorder, store = session
    git(store, "config", "diff.renames", renames)
    renamed = "proposals/2026-07-30-renamed.md"
    git(store, "mv", PROPOSAL, renamed)
    argv = ["--rule", GAIN, "--proposal", renamed]
    refused(recorder, store, argv, f"already staged.*delete {re.escape(PROPOSAL)}")


def test_a_staged_rename_from_outside_the_proposals_is_refused(session) -> None:
    recorder, store = session
    renamed = "proposals/2026-07-30-config.md"
    git(store, "mv", "store.config.json", renamed)
    argv = ["--rule", GAIN, "--proposal", renamed]
    refused(recorder, store, argv, r"delete store\.config\.json")


# --from: a new file of any content


def test_a_reorder_proposal_keeps_its_own_text(session, tmp_path) -> None:
    recorder, store = session
    source = tmp_path / "reorder.md"
    source.write_text(REORDER_TEXT, encoding="utf-8")
    recorder.main(
        [
            "propose",
            "--rule",
            REORDER,
            "--slug",
            "reorder-machine-checks",
            "--from",
            str(source),
        ]
    )
    assert last_subject(store) == f"pref-proposal: {REORDER}"
    name = changed_files(store)
    assert re.fullmatch(r"proposals/\d{4}-\d\d-\d\d-reorder-machine-checks\.md", name)
    assert git(store, "show", f"HEAD:{name}") == REORDER_TEXT
    assert is_pushed(store)
    assert violation(store) is None


def test_an_empty_text_is_refused(session, tmp_path) -> None:
    source = tmp_path / "empty.md"
    source.write_text(" \n", encoding="utf-8")
    argv = ["--rule", REORDER, "--from", str(source)]
    refused(*session, argv, "is empty")


def test_a_second_proposal_under_one_name_is_refused(session, tmp_path) -> None:
    recorder, store = session
    source = tmp_path / "text.md"
    source.write_text("One.\n", encoding="utf-8")
    argv = ["--rule", REORDER, "--slug", "one", "--from", str(source)]
    recorder.main(["propose", *argv])
    refused(recorder, store, argv, "--proposal")


# both


def test_a_blank_subject_is_refused(session) -> None:
    recorder, store = session
    add_evidence(store)
    argv = ["--rule", " ", "--proposal", PROPOSAL]
    refused(recorder, store, argv, "--rule")


@pytest.mark.parametrize("option", ["--proposal", "--from"])
def test_a_proposal_off_a_session_branch_is_refused(session, tmp_path, option) -> None:
    """The commit is pushed as it lands, so it needs the session's branch."""
    recorder, store = session
    git(store, "checkout", "--quiet", "-b", "claude/other")
    add_evidence(store)
    source = tmp_path / "text.md"
    source.write_text("One.\n", encoding="utf-8")
    value = {"--proposal": PROPOSAL, "--from": str(source)}[option]
    refused(recorder, store, ["--rule", GAIN, option, value], "claude/other")


def test_the_options_for_a_new_and_a_changed_file_exclude_each_other(
    session, capsys
) -> None:
    argv = ["--rule", GAIN, "--proposal", PROPOSAL, "--from", "text.md"]
    refused(*session, argv, "2")
    assert "not allowed with argument" in capsys.readouterr().err


def test_a_slug_for_an_existing_file_is_refused(session) -> None:
    recorder, store = session
    add_evidence(store)
    argv = ["--rule", GAIN, "--proposal", PROPOSAL, "--slug", "other"]
    refused(recorder, store, argv, "--slug")
