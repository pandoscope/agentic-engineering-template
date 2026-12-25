"""What a decision store's session pull request may change without an
approving review (#449): its commits are judged against the flow file
that the store carries and that the recorder writes from.
"""

import json

import pytest

from tests.gate_support import ROOT, gate_session

FLOW_FILE = ROOT / "decision-memory" / ".github" / "session-flow.json"


def flow():
    return json.loads(FLOW_FILE.read_text(encoding="utf-8"))


def commit(message, *files, sha="c0ffee1234567", parents=1):
    """One commit; `files` are `(status, path)` pairs."""
    return {
        "sha": sha,
        "message": message,
        "parents": [{"sha": f"parent{index}"} for index in range(parents)],
        "files": [{"status": status, "filename": path} for status, path in files],
    }


DECISION = commit("decision(skills): x — y", ("added", "decisions/x.json"))
CONFIRMED = "pred-confirm: a\n\nAsked: Is it so?\nAnswer: yes\nSession: https://s"


def judge(*commits):
    return gate_session.flow_violation(list(commits), flow())


@pytest.mark.parametrize(
    "message, files",
    [
        ("decision(skills): x — y", [("added", "decisions/x.json")]),
        ("pref-proposal: r", [("added", "proposals/2026-12-23-r.md")]),
        (
            "pref-proposal: r",
            [("added", "proposals/a.md"), ("modified", "proposals/b.md")],
        ),
        (
            "pref-promote: r",
            [("modified", "preferences.json"), ("modified", "preferences.txt")],
        ),
        (
            "pref-promote: r",
            [("modified", "preferences.json"), ("removed", "proposals/a.md")],
        ),
        ("pref-promote: r", [("modified", "proposals/a.md")]),
        ("pref-confirm: r (n=3)", [("modified", "preferences.json")]),
        (
            "pref-drift: r",
            [("added", "proposals/a.md"), ("modified", "proposals/b.md")],
        ),
        ("pref-extract: 4 records", []),
        ("pred-confirm: a", []),
    ],
)
def test_a_flow_commit_within_its_kind_passes(message, files):
    assert judge(commit(message, *files)) is None


@pytest.mark.parametrize(
    "message",
    [
        "chore: tidy",
        "pref-compact: 7 rules -> 4",
        "Merge branch 'main' into session/x",
        'Revert "decision(skills): x — y"',
        "decisions(skills): x — y",
        "decision: x",
        "pref-extract(x): y",
        "comment: x",
        "",
    ],
)
def test_a_commit_of_another_kind_is_named(message):
    problem = judge(DECISION, commit(message, sha="badc0de999999"))
    assert "badc0de" in problem
    assert "no kind of the session flow" in problem


def test_a_commit_of_another_kind_names_every_path_it_changed():
    """Review of #455, finding 1: a workflow changed under a `chore`
    commit was never named."""
    moved = commit(
        "chore: update CI",
        ("modified", ".github/workflows/guards.yml"),
        ("renamed", "tools/new.py"),
    )
    moved["files"][1]["previous_filename"] = "tools/old.py"
    problem = judge(moved)
    assert "it changes .github/workflows/guards.yml, tools/old.py, tools/new.py" in (
        problem
    )


def test_an_empty_commit_of_another_kind_is_said_to_change_no_file():
    assert "it changes no file" in judge(commit("chore: tidy"))


@pytest.mark.parametrize("message", ["pref-extract: sync", CONFIRMED])
def test_a_merge_commit_is_of_no_kind_whatever_its_subject(message):
    """Review 3 of #455, finding 0: the API lists a merge commit's files
    against its first parent only, so a merge can hide what it changes."""
    problem = judge(DECISION, commit(message, sha="badc0de999999", parents=2))
    assert "badc0de" in problem
    assert "merge commit" in problem and "no kind of the session flow" in problem


def test_a_merge_commit_is_answered_with_the_remedy_and_no_path():
    """Review 4 of #455, finding 0, as ruled in #449: the listed files of
    a plain merge are all that `main` gained, so the message names none."""
    synced = commit(
        "pref-extract: sync",
        ("modified", ".github/workflows/guards.yml"),
        sha="badc0de999999",
        parents=2,
    )
    problem = judge(DECISION, synced)
    assert "badc0de" in problem
    assert "rebase the branch onto `main` instead of merging" in problem
    assert "guards.yml" not in problem


def judge_diff(*files):
    return gate_session.diff_violation(commit("", *files)["files"], flow())


def test_a_diff_of_paths_the_flow_may_change_passes():
    assert (
        judge_diff(
            ("added", "decisions/x.json"),
            ("added", "predictions/a.json"),
            ("modified", "preferences.json"),
            ("modified", "preferences.txt"),
            ("removed", "proposals/a.md"),
        )
        is None
    )
    assert judge_diff() is None


def test_a_diff_names_every_path_no_kind_may_change():
    problem = judge_diff(
        ("modified", ".github/workflows/guards.yml"),
        ("added", "decisions/x.json"),
        ("removed", "tools/record.py"),
    )
    assert ".github/workflows/guards.yml, tools/record.py" in problem
    assert "decisions/x.json" not in problem


def test_a_diff_names_the_old_path_of_a_rename():
    moved = commit("", ("renamed", "proposals/a.md"))["files"]
    moved[0]["previous_filename"] = "docs/a.md"
    problem = gate_session.diff_violation(moved, flow())
    assert "docs/a.md" in problem and "proposals/a.md" not in problem


@pytest.mark.parametrize(
    "message, status, path",
    [
        ("decision(skills): x", "modified", "preferences.json"),
        ("decision(skills): x", "modified", "decisions/x.json"),
        ("decision(skills): x", "removed", "decisions/x.json"),
        ("decision(skills): x", "added", "decisions/deep/x.json"),
        ("decision(skills): x", "added", "decisions/x.jsonx"),
        ("decision(skills): x", "added", "other/decisions/x.json"),
        ("decision(skills): x", "added", ".github/workflows/x.yml"),
        ("pref-proposal: r", "removed", "proposals/a.md"),
        ("pref-proposal: r", "added", "tools/record.py"),
        ("pref-drift: r", "removed", "proposals/a.md"),
        ("pref-drift: r", "modified", "preferences.json"),
        ("pref-promote: r", "added", "proposals/a.md"),
        ("pref-promote: r", "removed", "preferences.txt"),
        ("pref-confirm: r (n=3)", "modified", "preferences.txt"),
        ("pref-extract: none", "added", "decisions/x.json"),
        ("pred-confirm: a", "added", "predictions/a.json"),
        ("decision(skills): x", "unheard-of", "decisions/x.json"),
    ],
)
def test_a_change_outside_the_kind_names_commit_and_path(message, status, path):
    problem = judge(commit(message, (status, path)))
    assert "c0ffee1" in problem
    assert path in problem
    assert message.split(":")[0].split("(")[0] in problem


def test_a_decision_commit_that_also_edits_the_active_set_is_named():
    """The ticket's example: the record is allowed, the rule beside it is not."""
    problem = judge(
        commit(
            "decision(skills): x",
            ("added", "decisions/x.json"),
            ("modified", "preferences.json"),
        )
    )
    assert "a `decision` commit may not change preferences.json" in problem


def test_a_second_record_in_one_decision_commit_is_named():
    problem = judge(
        commit(
            "decision(skills): x",
            ("added", "decisions/x.json"),
            ("added", "decisions/y.json"),
        )
    )
    assert "decisions/y.json" in problem and "at most 1" in problem


def test_a_promotion_touches_one_proposal_only():
    problem = judge(
        commit(
            "pref-promote: r",
            ("removed", "proposals/a.md"),
            ("modified", "proposals/b.md"),
        )
    )
    assert "proposals/b.md" in problem and "at most 1" in problem


def test_a_rename_is_a_deletion_and_an_addition():
    """A file moved into an allowed place still left a place the kind may
    not delete from."""
    moved = commit("decision(skills): x", ("renamed", "decisions/x.json"))
    moved["files"][0]["previous_filename"] = "tools/record.py"
    problem = judge(moved)
    assert "may not delete tools/record.py" in problem


def test_the_first_broken_commit_is_the_one_named():
    problem = judge(
        DECISION, commit("chore: one", sha="1111111"), commit("feat: two", sha="222222")
    )
    assert "1111111" in problem and "222222" not in problem


def prediction(name, sha="feed123456789"):
    return commit(
        f"prediction(skills): {name} — y",
        ("added", f"predictions/{name}.json"),
        sha=sha,
    )


def test_a_prediction_without_its_confirming_commit_is_named():
    problem = judge(prediction("a"))
    assert "feed123" in problem and "predictions/a.json" in problem
    assert "pred-confirm: a" in problem


def test_a_confirmed_prediction_passes():
    assert judge(prediction("a"), commit(CONFIRMED)) is None


def test_one_commit_confirms_one_prediction():
    """The ticket's example: `pred-confirm: a` leaves b unconfirmed."""
    problem = judge(prediction("a"), prediction("b"), commit(CONFIRMED))
    assert "predictions/b.json" in problem and "predictions/a.json" not in problem


@pytest.mark.parametrize(
    "body",
    [
        "",
        "Asked: Is it so?",
        "Answer: yes",
        "Asked:\nAnswer: yes",
        "Asked: Is it so?\nAnswer:   ",
        'Asked: Is it so?\nAnswer: ""',
        "Asked: Is it so?\nNo Answer: yes",
        "Asked:\nAnswer: yes\nAsked: Is it so?",
    ],
)
def test_a_confirmation_with_an_empty_line_does_not_count(body):
    problem = judge(prediction("a"), commit(f"pred-confirm: a\n\n{body}"))
    assert "predictions/a.json" in problem
    assert "Asked:" in problem and "Answer:" in problem
