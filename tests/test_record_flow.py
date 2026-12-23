"""The recorder writes the commits of the session-end flow from the
store's flow file, the file the merge approval check reads (#449).

Exercised against a real store checkout. The commits the recorder
leaves are judged by the check itself, so a kind that one side writes
and the other refuses fails here.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.conftest import load_module
from tests.gate_support import gate_session
from tests.recorder_support import (
    FLOW_PATH,
    STORE_URL,
    git,
    install_fake_gh,
    make_store,
    rule,
)

RULE = "Prefers machine checks over model checks."
DRAFT = {
    "slug": "flow-file",
    "project": "aet",
    "question": "Does the recorder write from the flow file?",
    "context": "the store's session-end flow",
    "options": [
        {
            "slot": 1,
            "label": "yes",
            "role": "prediction+recommendation",
            "rules_cited": [RULE],
            "reasoning": "one file for both sides",
        },
        {"slot": 2, "label": "no", "if_clause": "if the sides may differ"},
    ],
    "prediction_stream": "preference-driven",
    "artifact_ref": None,
    "chosen_slot": 1,
    "chosen": "yes",
    "correction": False,
    "rejections": [],
    "outcome": "hit",
}
PROMOTE = [
    "promote",
    "--rule",
    "Takes the simplest shape.",
    "--id",
    "simplest-shape",
    "--verdict",
    "Yes.",
    "--session-link",
    "https://claude.ai/code/session_x",
]


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A recorder whose store has a recording session open, and a drafts
    file with one record. Returns ``(recorder, store, drafts)``."""
    store = make_store(tmp_path, [rule("machine-checks", RULE)])
    monkeypatch.setenv("DECISION_MEMORY_URL", STORE_URL)
    install_fake_gh(tmp_path, monkeypatch)
    recorder = load_module(
        f"flow_recorder_{tmp_path.name}", store / "tools" / "record.py"
    )
    recorder.main(["open"])
    drafts = tmp_path / "drafts.json"
    drafts.write_text(json.dumps([DRAFT]))
    return recorder, store, drafts


def edit_flow(store: Path, kind: str, **fields) -> None:
    """Change one kind in the store's flow file."""
    path = store / FLOW_PATH
    flow = json.loads(path.read_text(encoding="utf-8"))
    flow["kinds"][kind].update(fields)
    path.write_text(json.dumps(flow), encoding="utf-8")


def session_commits(store: Path) -> list[dict]:
    """The session branch's commits as the check takes them, oldest first."""
    actions = {"A": "added", "M": "modified", "D": "removed"}
    commits = []
    for sha in git(store, "rev-list", "--reverse", "origin/main..HEAD").split():
        lines = git(
            store, "show", "--no-renames", "--name-status", "--format=", sha
        ).splitlines()
        files = [line.split("\t") for line in lines if line]
        commits.append(
            {
                "sha": sha,
                "message": git(store, "show", "-s", "--format=%B", sha),
                "files": [
                    {"status": actions[status], "filename": path}
                    for status, path in files
                ],
            }
        )
    return commits


def last_subject(store: Path) -> str:
    return git(store, "log", "-1", "--format=%s").strip()


def violation(store: Path) -> str | None:
    flow = json.loads((store / FLOW_PATH).read_text(encoding="utf-8"))
    return gate_session.flow_violation(session_commits(store), flow)


def test_the_check_accepts_every_commit_the_recorder_writes(session) -> None:
    recorder, store, drafts = session
    assert recorder.main(["record", "--from", str(drafts)]) == 0
    assert recorder.main(["propose", "--rule", "Prefers small diffs."]) == 0
    assert recorder.main(PROMOTE) == 0
    assert recorder.main(["submit"]) == 0
    kinds = [
        commit["message"].split(":")[0].split("(")[0]
        for commit in session_commits(store)
    ]
    assert kinds == ["decision", "pref-proposal", "pref-promote", "pref-confirm"]
    assert violation(store) is None


@pytest.mark.xfail(strict=True, reason="red")
@pytest.mark.parametrize(
    "kind, verb",
    [
        ("decision", ["record", "--from"]),
        ("prediction", ["record", "--predict", "--from"]),
    ],
)
def test_a_record_takes_its_subject_and_path_from_the_flow_file(
    session, kind, verb
) -> None:
    recorder, store, drafts = session
    edit_flow(
        store,
        kind,
        subject=kind + "({project}): {chosen} / {slug}",
        changes=[{"path": "moved/{id}.json", "may": ["add"]}],
    )
    recorder.main([*verb, str(drafts)])
    assert last_subject(store) == f"{kind}(aet): yes / flow-file"
    [commit] = session_commits(store)
    [file] = commit["files"]
    assert file["filename"].startswith("moved/")


@pytest.mark.xfail(strict=True, reason="red")
def test_a_proposal_takes_its_subject_and_path_from_the_flow_file(session) -> None:
    recorder, store, _ = session
    edit_flow(
        store,
        "pref-proposal",
        subject="pref-proposal: new {rule}",
        changes=[{"path": "moved/{name}.md", "may": ["add"]}],
    )
    recorder.main(["propose", "--rule", "Prefers small diffs."])
    assert last_subject(store) == "pref-proposal: new Prefers small diffs."
    [commit] = session_commits(store)
    [file] = commit["files"]
    assert file["filename"].startswith("moved/")


@pytest.mark.xfail(strict=True, reason="red")
def test_a_promotion_takes_its_subject_from_the_flow_file(session) -> None:
    recorder, store, _ = session
    edit_flow(store, "pref-promote", subject="pref-promote: new {rule}")
    recorder.main(PROMOTE)
    assert last_subject(store) == "pref-promote: new Takes the simplest shape."


@pytest.mark.xfail(strict=True, reason="red")
def test_a_counter_bump_takes_its_subject_from_the_flow_file(session) -> None:
    recorder, store, drafts = session
    edit_flow(store, "pref-confirm", subject="pref-confirm: {count} for {rule}")
    recorder.main(["record", "--from", str(drafts)])
    recorder.main(["submit"])
    assert last_subject(store) == f"pref-confirm: 3 for {RULE}"


@pytest.mark.xfail(strict=True, reason="red")
def test_a_commit_leaves_out_what_another_step_staged(session) -> None:
    """A file staged by hand would ride along in a commit of the flow,
    and the check would block the pull request on it."""
    recorder, store, drafts = session
    (store / "notes.txt").write_text("by hand")
    git(store, "add", "notes.txt")
    with pytest.raises(SystemExit, match=r"notes\.txt"):
        recorder.main(["record", "--from", str(drafts)])
    assert session_commits(store) == []


@pytest.mark.xfail(strict=True, reason="red")
def test_a_bump_on_a_stale_render_is_refused(session) -> None:
    """A `pref-confirm` commit may change preferences.json only, so it
    cannot repair a render that was stale before it."""
    recorder, store, drafts = session
    recorder.main(["record", "--from", str(drafts)])
    (store / "preferences.txt").write_text("stale\n")
    git(store, "commit", "--quiet", "-am", "chore: stale render")
    with pytest.raises(SystemExit, match="preferences.txt"):
        recorder.main(["submit"])
    assert last_subject(store) == "chore: stale render"


@pytest.mark.xfail(strict=True, reason="red")
def test_a_store_without_a_flow_file_fails(session) -> None:
    recorder, store, drafts = session
    (store / FLOW_PATH).unlink()
    with pytest.raises(SystemExit, match=r"session-flow\.json"):
        recorder.main(["record", "--from", str(drafts)])
    assert session_commits(store) == []
