"""The prose half of promotion from the chat (#359): an agent writes the
`pref-promote:` commit, the principal's approving review is the promotion,
and the extraction pass runs in a sub-agent of its own."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).parent.parent
STORE = PROJECT_ROOT / "decision-memory"
CONVENTIONS = STORE / "docs" / "conventions.md"
EXTRACTION_SKILL = STORE / ".agents" / "skills" / "extract-preferences" / "SKILL.md"

RED = pytest.mark.xfail(strict=True, reason="docs not yet changed (#359)")

# Every surface that states who promotes a rule.
PROMOTION_SURFACES = [
    CONVENTIONS,
    STORE / "AGENTS.md",
    STORE / "README.md",
    STORE / "preferences.json",
    STORE / "tools" / "record.py",
    EXTRACTION_SKILL,
    STORE / ".agents" / "skills" / "compact-preferences" / "SKILL.md",
    PROJECT_ROOT / "template" / "docs" / "glossary" / "preference-set.md",
]
HUMAN_ONLY = re.compile(r"human[- ]only|human `?pref-promote|promoting human", re.I)


def _flat(path: Path) -> str:
    """The file's text with line breaks folded, so a phrase split by
    semantic line breaks still matches."""
    return " ".join(path.read_text(encoding="utf-8").split())


@RED
def test_the_conventions_make_the_approving_review_the_promotion() -> None:
    text = _flat(CONVENTIONS)
    assert "An agent writes the `pref-promote` commit" in text
    assert (
        "the principal's approving review on its pull request is the promotion" in text
    )
    assert (
        "`pref-promote: <rule>` (written by an agent, approved by the principal)"
        in text
    )


@RED
def test_the_conventions_say_what_a_promotion_commit_holds() -> None:
    text = _flat(CONVENTIONS)
    assert (
        "A `pref-promote` commit holds the principal's verdict, quoted, "
        "and the link to the session that ruled" in text
    )


@RED
def test_the_conventions_date_an_unconfirmed_rule_by_its_promotion() -> None:
    text = _flat(CONVENTIONS)
    assert (
        "| `last` | Date of the most recent confirmation; "
        "for a rule never confirmed, the date of its promotion |" in text
    )


@RED
def test_the_conventions_name_the_promote_verb() -> None:
    assert "record.py promote" in _flat(CONVENTIONS)


@RED
@pytest.mark.parametrize(
    "path", PROMOTION_SURFACES, ids=lambda p: str(p.relative_to(PROJECT_ROOT))
)
def test_no_surface_calls_promotion_human_only(path: Path) -> None:
    assert not HUMAN_ONLY.search(_flat(path)), path


@RED
def test_the_extraction_pass_runs_in_a_sub_agent() -> None:
    text = _flat(EXTRACTION_SKILL)
    assert "runs in a sub-agent of its own" in text
    assert "sees the records, not the conversation" in text
