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
