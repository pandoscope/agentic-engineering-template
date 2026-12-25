"""The recorder writes the commits of an extraction pass, so no agent
edits the active set or writes a subject by hand (#449).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tests.conftest import load_module
from tests.recorder_support import (
    STORE_SOURCE,
    STORE_URL,
    git,
    install_fake_gh,
    make_store,
    rule,
)
from tests.test_record_empty import changed_files, is_pushed
from tests.test_record_flow import edit_flow, last_subject, violation

SMALL = "Prefers small diffs."
# Its text holds the other rule's, so a match by text would find the
# wrong one.
SMALL_AND_TESTED = "Prefers small diffs. Every one has a test."


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A recorder with an open session on a store of two rules.

    Returns ``(recorder, store)``.
    """
    rules = [rule("tested-diffs", SMALL_AND_TESTED), rule("small-diffs", SMALL)]
    store = make_store(tmp_path, rules)
    monkeypatch.setenv("DECISION_MEMORY_URL", STORE_URL)
    install_fake_gh(tmp_path, monkeypatch)
    recorder = load_module(
        f"pass_recorder_{tmp_path.name}", store / "tools" / "record.py"
    )
    recorder.main(["open"])
    return recorder, store


def active(store: Path) -> dict[str, dict]:
    data = json.loads((store / "preferences.json").read_text(encoding="utf-8"))
    return {entry["id"]: entry for entry in data["rules"]}


def refused(recorder, store: Path, argv: list[str], match: str) -> None:
    """Assert that `argv` is refused and leaves the store untouched."""
    before = git(store, "rev-parse", "HEAD")
    with pytest.raises(SystemExit, match=match):
        recorder.main(argv)
    assert git(store, "rev-parse", "HEAD") == before
    assert git(store, "status", "--porcelain").strip() == ""


# confirm-rule


def test_a_confirmation_raises_one_counter_and_is_within_the_flow(session) -> None:
    recorder, store = session
    before = active(store)
    recorder.main(["confirm-rule", "--id", "small-diffs"])
    after = active(store)
    assert after["tested-diffs"] == before["tested-diffs"]
    assert after["small-diffs"]["confirmed"] == 3
    assert after["small-diffs"]["independent"] == 1
    assert after["small-diffs"]["last"] > before["small-diffs"]["last"]
    assert last_subject(store) == f"pref-confirm: {SMALL} (n=3)"
    assert changed_files(store) == "preferences.json"
    assert is_pushed(store)
    assert violation(store) is None


def test_a_confirmation_passes_the_guards_counter_math(session) -> None:
    recorder, store = session
    recorder.main(["confirm-rule", "--id", "small-diffs", "--independent"])
    guards = load_module(
        "pass_guards", STORE_SOURCE / ".github" / "guards" / "guards.py"
    )
    old, new = (
        json.loads(git(store, "show", f"{ref}:preferences.json"))
        for ref in ("HEAD~1", "HEAD")
    )
    assert guards.validate_pref_confirm_change(old, new) == []
    assert active(store)["small-diffs"]["independent"] == 2


def test_a_confirmation_takes_its_subject_from_the_flow_file(session) -> None:
    recorder, store = session
    edit_flow(store, "pref-confirm", subject="pref-confirm: {count} for {rule}")
    recorder.main(["confirm-rule", "--id", "small-diffs"])
    assert last_subject(store) == f"pref-confirm: 3 for {SMALL}"


def test_a_confirmation_of_an_unknown_rule_is_refused(session) -> None:
    refused(*session, ["confirm-rule", "--id", "no-such-rule"], "no-such-rule")


def test_a_confirmation_off_a_session_branch_is_refused(session) -> None:
    recorder, store = session
    git(store, "checkout", "--quiet", "-b", "claude/other")
    refused(recorder, store, ["confirm-rule", "--id", "small-diffs"], "claude/other")


def test_a_confirmation_on_a_stale_render_is_refused(session) -> None:
    recorder, store = session
    (store / "preferences.txt").write_text("stale\n")
    git(store, "commit", "--quiet", "-am", "chore: stale render")
    refused(recorder, store, ["confirm-rule", "--id", "small-diffs"], "preferences.txt")


# drift

FINDING = "Three records chose the larger diff: a, b and c."


def drift(tmp_path: Path, text: str = FINDING, **overrides: str) -> list[str]:
    source = tmp_path / "finding.md"
    source.write_text(text, encoding="utf-8")
    values = {
        "--id": "small-diffs",
        "--slug": "large-diffs",
        "--summary": "small diffs mispredict\n refactors (3 records)",
        "--from": str(source),
        **overrides,
    }
    return ["drift", *[word for pair in values.items() for word in pair]]


def test_a_drift_flag_names_the_rule_and_is_within_the_flow(session, tmp_path) -> None:
    recorder, store = session
    before = active(store)
    recorder.main(drift(tmp_path))
    assert last_subject(store) == (
        "pref-drift: small diffs mispredict refactors (3 records)"
    )
    name = changed_files(store)
    assert re.fullmatch(r"proposals/\d{4}-\d\d-\d\d-drift-large-diffs\.md", name)
    text = (store / name).read_text(encoding="utf-8")
    assert "[[small-diffs]]" in text and FINDING in text
    assert active(store) == before
    assert is_pushed(store)
    assert violation(store) is None


def test_a_drift_flag_takes_subject_and_path_from_the_flow_file(
    session, tmp_path
) -> None:
    recorder, store = session
    edit_flow(
        store,
        "pref-drift",
        subject="pref-drift: flag {summary}",
        changes=[{"path": "moved/{name}.md", "may": ["add"]}],
    )
    recorder.main(drift(tmp_path, **{"--summary": "x"}))
    assert last_subject(store) == "pref-drift: flag x"
    assert changed_files(store).startswith("moved/")


@pytest.mark.parametrize(
    "overrides, match",
    [
        ({"--id": "no-such-rule"}, "no-such-rule"),
        ({"--slug": "Not A Slug"}, "Not A Slug"),
        ({"--summary": " "}, "--summary"),
        ({"text": " \n"}, "text of the drift flag"),
    ],
)
def test_an_incomplete_drift_flag_is_refused(
    session, tmp_path, overrides, match
) -> None:
    refused(*session, drift(tmp_path, **overrides), match)


def test_a_second_drift_flag_under_one_name_is_refused(session, tmp_path) -> None:
    recorder, store = session
    recorder.main(drift(tmp_path))
    refused(recorder, store, drift(tmp_path, text="Other."), "already exists")


def test_a_drift_flag_off_a_session_branch_is_refused(session, tmp_path) -> None:
    recorder, store = session
    git(store, "checkout", "--quiet", "-b", "claude/other")
    refused(recorder, store, drift(tmp_path), "claude/other")
