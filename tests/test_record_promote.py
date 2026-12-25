"""`record.py promote`: an agent writes the promotion the principal rules (#359).

The verb writes one rule into the active set at a given position, with
its id, renders `preferences.txt`, and commits `pref-promote:` quoting
the verdict and naming the session link. Exercised against a real
store checkout, guards included, because what the commit holds is what
the guards and the principal's review read.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from tests.conftest import load_module
from tests.recorder_support import (
    STORE_URL,
    VALIDATOR,
    git,
    install_fake_gh,
    make_store,
    rule,
)

pytestmark = pytest.mark.usefixtures("no_host_session")


RULE = "Reuses a mechanism the project already runs before designing a new one."
VERDICT = "Promote as recommended."
SESSION_LINK = "https://claude.ai/code/session_promotion"
DOC = "https://github.com/acme/decision-memory/blob/main/proposals/2026-12-11-reuse.md"
ACTIVE = [
    rule("machine-checks", "Prefers machine checks over model checks."),
    rule("simplest-shape", "Takes the simplest shape that solves the problem."),
]


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A recorder whose store has a recording session open.

    Returns ``(recorder, store)``.
    """
    store = make_store(tmp_path, ACTIVE)
    monkeypatch.setenv("DECISION_MEMORY_URL", STORE_URL)
    install_fake_gh(tmp_path, monkeypatch)
    recorder = load_module(
        f"promote_recorder_{tmp_path.name}", store / "tools" / "record.py"
    )
    recorder.main(["open"])
    return recorder, store


def promote(recorder, *extra: str) -> int:
    """Run the verb with the standard rule, verdict and session link."""
    return recorder.main(
        [
            "promote",
            "--rule",
            RULE,
            "--id",
            "reuse-mechanism",
            "--verdict",
            VERDICT,
            "--session-link",
            SESSION_LINK,
            *extra,
        ]
    )


def active_set(store: Path) -> dict:
    return json.loads((store / "preferences.json").read_text(encoding="utf-8"))


def ids(store: Path) -> list[str]:
    return [entry["id"] for entry in active_set(store)["rules"]]


def test_promote_places_the_rule_at_the_given_position(session) -> None:
    """The order is priority, so where the rule lands is part of the ruling."""
    recorder, store = session
    promote(recorder, "--position", "2")
    assert ids(store) == ["machine-checks", "reuse-mechanism", "simplest-shape"]


def test_promote_without_a_position_appends_the_rule(session) -> None:
    """A rule nobody placed takes the lowest priority."""
    recorder, store = session
    promote(recorder)
    assert ids(store) == ["machine-checks", "simplest-shape", "reuse-mechanism"]


def test_the_promoted_rule_starts_unconfirmed_and_dated_by_its_promotion(
    session,
) -> None:
    """`last` holds the promotion date until a confirmation replaces it."""
    recorder, store = session
    recorder.main(
        [
            "promote",
            "--rule",
            f"  {RULE.replace(' a ', '   a ')} ",
            "--id",
            "reuse-mechanism",
            "--doc",
            DOC,
            "--verdict",
            VERDICT,
            "--session-link",
            SESSION_LINK,
        ]
    )
    today = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    assert active_set(store)["rules"][-1] == {
        "id": "reuse-mechanism",
        "rule": RULE,
        "confirmed": 0,
        "independent": 0,
        "last": today,
        "doc": DOC,
    }


def test_promote_without_a_doc_declares_none(session) -> None:
    recorder, store = session
    promote(recorder)
    assert active_set(store)["rules"][-1]["doc"] is None


def test_promote_renders_preferences_txt(session) -> None:
    """The render is the only file a session reads; it moves with the source."""
    recorder, store = session
    promote(recorder, "--position", "1")
    rendered = (store / "preferences.txt").read_text(encoding="utf-8")
    assert rendered == VALIDATOR.render_preferences(active_set(store))
    assert rendered.splitlines()[0] == f"reuse-mechanism: {RULE}"


def test_the_promotion_commit_quotes_the_verdict_and_names_the_session(
    session,
) -> None:
    recorder, store = session
    promote(recorder)
    subject = git(store, "log", "-1", "--format=%s").strip()
    body = git(store, "log", "-1", "--format=%b")
    changed = git(store, "show", "--name-only", "--format=", "HEAD").split()
    assert subject == f"pref-promote: {RULE}"
    assert f'"{VERDICT}"' in body
    assert SESSION_LINK in body
    assert sorted(changed) == ["preferences.json", "preferences.txt"]


def test_the_promotion_reaches_the_remote(session) -> None:
    """The commit lands on the session's PR, so the clone holds nothing the
    remote does not."""
    recorder, store = session
    promote(recorder)
    branch = git(store, "rev-parse", "--abbrev-ref", "HEAD").strip()
    advertised = git(store, "ls-remote", "origin", branch).split()
    assert advertised[0] == git(store, "rev-parse", "HEAD").strip()


def test_the_promotion_commit_passes_the_store_guards(
    session, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder, store = session
    promote(recorder, "--position", "1")
    guards = load_module(
        f"promote_guards_{store.parent.name}",
        store / ".github" / "guards" / "guards.py",
    )
    monkeypatch.chdir(store)
    assert guards.check_commits("origin/main") == []


@pytest.mark.parametrize(
    ("rule_id", "text"),
    [
        ("machine-checks", RULE),
        ("Reuse_Mechanism", RULE),
        ("reuse-mechanism", "Takes the simplest shape that solves the problem."),
        ("reuse-mechanism", "Reuses what runs, see [[no-such-rule]]."),
    ],
    ids=["duplicate-id", "bad-id", "duplicate-text", "dangling-reference"],
)
def test_promote_refuses_a_rule_the_set_cannot_hold(
    session, rule_id: str, text: str
) -> None:
    """Nothing is written: a refused promotion leaves the set and the branch
    as they were."""
    recorder, store = session
    before = (store / "preferences.json").read_text(encoding="utf-8")
    head = git(store, "rev-parse", "HEAD")
    with pytest.raises(SystemExit) as refusal:
        recorder.main(
            [
                "promote",
                "--rule",
                text,
                "--id",
                rule_id,
                "--verdict",
                VERDICT,
                "--session-link",
                SESSION_LINK,
            ]
        )
    assert rule_id in str(refusal.value) or "duplicates" in str(refusal.value)
    assert (store / "preferences.json").read_text(encoding="utf-8") == before
    assert git(store, "rev-parse", "HEAD") == head


@pytest.mark.parametrize("position", ["0", "4"])
def test_promote_refuses_a_position_outside_the_set(session, position: str) -> None:
    recorder, store = session
    before = (store / "preferences.json").read_text(encoding="utf-8")
    with pytest.raises(SystemExit) as refusal:
        promote(recorder, "--position", position)
    assert f"position {position}" in str(refusal.value)
    assert (store / "preferences.json").read_text(encoding="utf-8") == before


def test_promote_refuses_outside_a_recording_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A promotion lands on a session's PR; with no session open there is
    no PR for it to land on."""
    store = make_store(tmp_path, ACTIVE)
    monkeypatch.setenv("DECISION_MEMORY_URL", STORE_URL)
    recorder = load_module(
        f"unopened_recorder_{tmp_path.name}", store / "tools" / "record.py"
    )
    with pytest.raises(SystemExit) as refusal:
        promote(recorder)
    assert "record.py open" in str(refusal.value)


def test_promote_refuses_a_rule_that_overflows_the_token_budget(session) -> None:
    """The budget is the store's (`store.config.json`), as the guards read it:
    a promotion the guards would refuse is never written, committed or pushed.
    """
    recorder, store = session
    rendered = (store / "preferences.txt").read_text(encoding="utf-8")
    budget = VALIDATOR.estimate_tokens(rendered)
    config_path = store / "store.config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["budget_tokens"] = budget
    config_path.write_text(json.dumps(config), encoding="utf-8")
    before = (store / "preferences.json").read_text(encoding="utf-8")
    head = git(store, "rev-parse", "HEAD")
    branch = git(store, "rev-parse", "--abbrev-ref", "HEAD").strip()
    remote_before = git(store, "ls-remote", "origin", branch)

    with pytest.raises(SystemExit) as refusal:
        promote(recorder)

    data = active_set(store)
    data["rules"].append(rule("reuse-mechanism", RULE))
    size = VALIDATOR.estimate_tokens(VALIDATOR.render_preferences(data))
    message = str(refusal.value)
    assert f"{budget} budget" in message
    assert f"~{size} tokens" in message
    assert (store / "preferences.json").read_text(encoding="utf-8") == before
    assert (store / "preferences.txt").read_text(encoding="utf-8") == rendered
    assert git(store, "rev-parse", "HEAD") == head
    assert git(store, "ls-remote", "origin", branch) == remote_before
