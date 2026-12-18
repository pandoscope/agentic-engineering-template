"""`record.py submit` opens the session's PR through REST when `gh pr create`
is refused (#359).

A cloud session refuses `gh pr create`, which goes through GraphQL, and
serves `gh api` against REST paths. Exercised end to end against a real
store checkout and a scripted `gh`.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.conftest import load_module
from tests.recorder_support import (
    STORE_SLUG,
    STORE_URL,
    gh_calls,
    git,
    install_fake_gh,
    make_store,
)


DRAFT = {
    "slug": "rest-fallback",
    "project": "aet",
    "question": "Does submit reach the forge when gh pr create is refused?",
    "context": "a cloud session",
    "options": [
        {
            "slot": 1,
            "label": "yes",
            "role": "prediction+recommendation",
            "rules_cited": [],
            "reasoning": "the PR is the review gate",
        },
        {"slot": 2, "label": "no", "if_clause": "if REST is refused too"},
    ],
    "prediction_stream": "cold",
    "artifact_ref": None,
    "chosen_slot": 1,
    "chosen": "yes",
    "correction": False,
    "rejections": [],
    "outcome": "hit",
}


def submit_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **gh) -> tuple:
    """Open a session, record one draft, submit.

    Returns ``(store, session branch, gh calls)``.
    """
    store = make_store(tmp_path, [])
    monkeypatch.setenv("DECISION_MEMORY_URL", STORE_URL)
    log = install_fake_gh(tmp_path, monkeypatch, **gh)
    recorder = load_module(
        f"submit_recorder_{tmp_path.name}", store / "tools" / "record.py"
    )
    recorder.main(["open"])
    branch = git(store, "rev-parse", "--abbrev-ref", "HEAD").strip()
    drafts = tmp_path / "drafts.json"
    drafts.write_text(json.dumps([DRAFT]))
    recorder.main(["record", "--from", str(drafts)])
    recorder.main(["submit"])
    return store, branch, gh_calls(log)


def rest_calls(calls: list[list[str]]) -> list[list[str]]:
    return [call for call in calls if call[:1] == ["api"]]


def fields(call: list[str]) -> dict[str, str]:
    """The `-f key=value` fields of one `gh api` call."""
    pairs = [call[i + 1] for i, arg in enumerate(call) if arg in ("-f", "--raw-field")]
    return dict(pair.split("=", 1) for pair in pairs)


def test_submit_opens_the_pr_through_rest_when_gh_pr_create_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    store, branch, calls = submit_session(tmp_path, monkeypatch, FAKE_GH_API="ok")
    out = capsys.readouterr().out

    [call] = rest_calls(calls)
    assert f"repos/{STORE_SLUG}/pulls" in call
    assert call[call.index("--method") + 1] == "POST"
    sent = fields(call)
    assert sent["head"] == branch
    assert sent["base"] == "main"
    assert sent["title"].startswith(f"decision session {branch.split('/', 1)[1]}")
    assert sent["body"].startswith("Decision session PR: 1 record(s).")
    assert "https://github.com/acme/decision-memory/pull/7" in out
    assert "PR handoff" not in out


def test_submit_hands_off_when_rest_is_refused_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """The branch is pushed either way; the handoff says what to open, and
    the session is told why neither call opened it."""
    store, branch, calls = submit_session(tmp_path, monkeypatch)
    captured = capsys.readouterr()

    assert len(rest_calls(calls)) == 1
    assert "PR handoff" in captured.out
    assert "gh pr create failed" in captured.err
    assert "gh api" in captured.err
    assert "refused by the fake" in captured.err


def test_submit_uses_gh_pr_create_where_it_works(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    store, branch, calls = submit_session(
        tmp_path, monkeypatch, FAKE_GH_PR_CREATE="ok", FAKE_GH_API="ok"
    )
    assert rest_calls(calls) == []
    assert "https://github.com/acme/decision-memory/pull/6" in capsys.readouterr().out


# The session's PR is a draft from its opening on (#446): in a decision
# store the merge bot merges a ready, green session PR without a review,
# so a PR opened ready would merge before its Extract, Ask and Promote
# steps ran.


def typed_fields(call: list[str]) -> dict[str, str]:
    """The `-F key=value` fields of one `gh api` call, which `gh` sends
    as JSON booleans, numbers or null rather than strings."""
    pairs = [call[i + 1] for i, arg in enumerate(call) if arg in ("-F", "--field")]
    return dict(pair.split("=", 1) for pair in pairs)


@pytest.mark.xfail(strict=True, reason="red")
def test_submit_opens_the_pr_as_a_draft_through_gh_pr_create(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, branch, calls = submit_session(
        tmp_path, monkeypatch, FAKE_GH_PR_CREATE="ok", FAKE_GH_API="ok"
    )
    [create] = [call for call in calls if call[:2] == ["pr", "create"]]
    assert "--draft" in create


@pytest.mark.xfail(strict=True, reason="red")
def test_submit_opens_the_pr_as_a_draft_through_rest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, branch, calls = submit_session(tmp_path, monkeypatch, FAKE_GH_API="ok")
    [call] = rest_calls(calls)
    assert typed_fields(call)["draft"] == "true"
    assert "draft" not in fields(call)


@pytest.mark.xfail(strict=True, reason="red")
def test_the_handoff_asks_for_a_draft(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """A PR opened by hand from the handoff is a draft too."""
    submit_session(tmp_path, monkeypatch)
    out = capsys.readouterr().out
    assert "PR handoff" in out
    assert "as a draft" in out
