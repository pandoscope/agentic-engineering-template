"""The prose half of rule ids (#372, #378): the store's conventions describe
them, and the skills that write about rules cite rules by id."""

from __future__ import annotations

from pathlib import Path

STORE = Path(__file__).parent.parent / "decision-memory"
SKILLS = STORE / ".agents" / "skills"


def _conventions_section() -> str:
    text = (STORE / "docs" / "conventions.md").read_text(encoding="utf-8")
    start = text.index("### Rule ids")
    end = text.index("\n#", start + 1)
    return text[start:end]


def test_the_conventions_describe_the_id() -> None:
    section = _conventions_section()
    assert "one word or several words joined by hyphens" in section
    assert "two or three" not in section
    assert "lowercase letters and digits, with at least one letter" in section
    assert "at most 24 characters" in section


def test_the_extraction_skill_states_the_grammar() -> None:
    text = (SKILLS / "extract-preferences" / "SKILL.md").read_text(encoding="utf-8")
    assert "one lowercase word or several joined by hyphens" in text
    assert "two or three" not in text


def test_no_skill_states_the_old_grammar() -> None:
    for skill in sorted(SKILLS.glob("*/SKILL.md")):
        assert "two or three" not in skill.read_text(encoding="utf-8"), skill


def test_the_conventions_describe_the_reference_syntax() -> None:
    section = _conventions_section()
    assert "[[" in section and "]]" in section
    assert "bare id" in section


def test_the_conventions_describe_the_retired_list() -> None:
    section = _conventions_section()
    assert '"retired"' in section
    assert "successors" in section
    assert "never given to another rule" in section


def test_the_extraction_skill_cites_rules_by_id() -> None:
    text = (SKILLS / "extract-preferences" / "SKILL.md").read_text(encoding="utf-8")
    assert "Cite a rule by its id" in text


def test_the_compaction_skill_cites_rules_by_id() -> None:
    text = (SKILLS / "compact-preferences" / "SKILL.md").read_text(encoding="utf-8")
    assert "Cite a rule by its id" in text
    assert "<verbatim rule>" not in text
