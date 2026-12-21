"""The order of the session-end flow (#445): the promotion session's
records follow the `pref-extract:` commit of their own pull request,
carry the promotion mark, and need no second extraction pass.

The store's conventions and its extraction skill say the same."""

from __future__ import annotations

from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).parent.parent
STORE = PROJECT_ROOT / "decision-memory"
CONVENTIONS = STORE / "docs" / "conventions.md"
EXTRACTION_SKILL = STORE / ".agents" / "skills" / "extract-preferences" / "SKILL.md"

MARK = '"promotion_session": true'


@pytest.mark.parametrize("path", [CONVENTIONS, EXTRACTION_SKILL], ids=lambda p: p.name)
def test_the_store_names_the_promotion_mark(path):
    assert MARK in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("path", [CONVENTIONS, EXTRACTION_SKILL], ids=lambda p: p.name)
def test_the_store_says_the_promotion_session_needs_no_second_pass(path):
    text = " ".join(path.read_text(encoding="utf-8").split())
    assert "no second extraction pass" in text


def _close_the_pass_section() -> str:
    text = EXTRACTION_SKILL.read_text(encoding="utf-8")
    section = text.split("### 4. Close the pass", 1)[1].split("\n### ", 1)[0]
    return " ".join(section.split())


def test_the_skill_does_not_call_the_pass_commit_the_last_commit_of_the_pr():
    """review_spec-fidelity_sonnet_aet450_1 finding 1: § 4 must agree with the invariant."""
    assert "last commit of the PR" not in _close_the_pass_section()


def test_close_the_pass_says_what_follows_and_what_precedes_the_pass_commit():
    section = _close_the_pass_section()
    assert (
        "follows every record of the session and every proposal, drift flag and counter bump"
        in section
    )
    assert (
        "marked records and its `pref-promote:` commits follow the pass commit"
        in section
    )


def test_the_invariant_is_headed_by_what_the_pass_commit_follows():
    """review_spec-fidelity_sonnet_aet450_2 finding 1: the pass commit no longer comes last."""
    text = EXTRACTION_SKILL.read_text(encoding="utf-8")
    assert "**The pass commit comes last.**" not in text
    assert "**The pass commit follows the session's records.**" in text


def test_close_the_pass_ends_on_every_record_of_the_session():
    """review_spec-fidelity_sonnet_aet450_2 finding 1: § 4's last paragraph."""
    section = _close_the_pass_section()
    assert "after every record in the PR" not in section
    last_paragraph = section.rsplit("``` ", 1)[1].split("reads the log. ", 1)[1]
    assert "must come **after** every record of the session" in last_paragraph
    assert "CI fails any other record added after it" in last_paragraph
