"""The commit subjects the current `decision-memory` tooling writes (#83)."""

from __future__ import annotations

import json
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

# DECISION:SCOPE — the tooling "writes" a subject in two ways:
# `record.py` commits it when it runs,
# or a skill or a workflow spells it out for an agent or a job to write.
# The current guard's types bound the list:
# a type without a subject here fails the suite.
# Subjects by the file below `decision-memory/` each is quoted from.
WRITTEN_FROM_TEXT: dict[str, tuple[str, ...]] = {
    ".agents/skills/compact-preferences/SKILL.md": (
        "pref-compact: compact active set — 7 rules -> 4 (~1.8k -> ~1.1k tokens)",
    ),
    ".agents/skills/extract-preferences/SKILL.md": (
        "pref-drift: infrastructure rule mispredicts solution shape (3 records)",
        "pref-extract: 4 records — 1 proposal, 1 unexplained",
    ),
    ".agents/skills/recalibrate-thresholds/SKILL.md": ("chore(calibration): ...",),
    ".github/workflows/template-update.yml.jinja": (
        "chore: update agentic template $OLD_REF -> $NEW_REF",
    ),
}

CITED_RULE = "Takes the simplest shape that solves the problem."
# A clean hit on a cited rule, so `submit` bumps the rule's counter.
DRAFT = {
    "project": "aet",
    "question": "Which subjects does the recorder write?",
    "context": "a scratch store",
    "options": [
        {
            "slot": 1,
            "label": "all of them",
            "role": "prediction+recommendation",
            "rules_cited": [CITED_RULE],
            "reasoning": "the guard reads every one",
        },
        {"slot": 2, "label": "some", "if_clause": "if a verb writes none"},
    ],
    "prediction_stream": "preference-driven",
    "artifact_ref": None,
    "chosen_slot": 1,
    "chosen": "all of them",
    "correction": False,
    "rejections": [],
    "outcome": "hit",
}


def tooling_subjects(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """One subject or more of every kind the current tooling writes.

    Args:
        tmp_path: directory the scratch store is made in.
        monkeypatch: sets the store URL and the scripted `gh` for the recorder.

    Returns:
        The subjects `record.py` committed in a scratch store, followed by
        those of `WRITTEN_FROM_TEXT`.

    Raises:
        SystemExit: a verb of the recorder refused.
        subprocess.CalledProcessError: a git command failed.
    """
    quoted = [s for subjects in WRITTEN_FROM_TEXT.values() for s in subjects]
    return _recorder_subjects(tmp_path, monkeypatch) + quoted


def _recorder_subjects(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Run each verb of the current `record.py` that commits, once."""
    store = make_store(tmp_path, [rule("simplest-shape", CITED_RULE)])
    monkeypatch.setenv("DECISION_MEMORY_URL", STORE_URL)
    install_fake_gh(tmp_path, monkeypatch, FAKE_GH_PR_CREATE="ok")
    recorder = load_module(
        f"subjects_recorder_{tmp_path.name}", store / "tools" / "record.py"
    )
    recorder.main(["open"])
    for slug, predict in (("a-decision", []), ("a-prediction", ["--predict"])):
        draft = tmp_path / f"{slug}.json"
        draft.write_text(json.dumps([{**DRAFT, "slug": slug}]))
        recorder.main(["record", *predict, "--from", str(draft)])
    recorder.main(["propose", "--rule", "Prefers the step that can be undone."])
    recorder.main(
        [
            "promote",
            "--rule",
            "Keeps one home for each fact.",
            "--id",
            "one-home",
            "--verdict",
            "Promote.",
            "--session-link",
            "https://claude.ai/code/session_promotion",
        ]
    )
    recorder.main(["submit"])
    return git(store, "log", "--format=%s", "origin/main..HEAD").splitlines()
