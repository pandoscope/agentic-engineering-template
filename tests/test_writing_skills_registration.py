"""Every stamped repository gets the `writing-skills` skill (#90).

Any repository can author a skill, a docs repository too, so the lock
entry stands outside the `agentic_project_kind` guards.
`tests/test_update_idempotence.py` runs the frozen install of the entry;
these tests check what the render carries.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tests.render_support import PROJECT_ROOT, render_answers

SKILL = "writing-skills"


def _locked_skills(lock_path: Path) -> dict[str, dict[str, str]]:
    """The lock's entries by skill name, in the order the file lists them.

    Args:
        lock_path: a `skills-lock.json`.

    Returns:
        The `skills` object of the lock.
    """
    return json.loads(lock_path.read_text())["skills"]


@pytest.mark.parametrize("kind", ["code", "docs"])
def test_every_project_kind_locks_writing_skills_at_a_commit(
    tmp_path: Path,
    base_answers: dict[str, str],
    kind: str,
) -> None:
    answers = {**base_answers, "agentic_project_kind": kind}
    dst_path = render_answers(tmp_path, answers, f"writing-skills-lock-{kind}")

    skills = _locked_skills(dst_path / "skills-lock.json")

    assert SKILL in skills
    entry = skills[SKILL]
    assert entry["source"] == "pandoscope/skills"
    assert entry["sourceType"] == "github"
    assert entry["skillPath"] == "derived/writing-skills/SKILL.md"
    assert re.fullmatch(r"[0-9a-f]{40}", entry["ref"])
    assert re.fullmatch(r"[0-9a-f]{64}", entry["computedHash"])
    assert list(skills) == sorted(skills), "the lock is not in alphabetical order"


def test_the_root_lock_carries_the_rendered_writing_skills_entry(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    dst_path = render_answers(tmp_path, base_answers, "writing-skills-root-lock")

    rendered = _locked_skills(dst_path / "skills-lock.json")
    root = _locked_skills(PROJECT_ROOT / "skills-lock.json")

    assert root.get(SKILL) is not None
    assert root[SKILL] == rendered[SKILL]


def _general_skill_rows(agents_md: Path) -> list[list[str]]:
    """The cells of each row of the skill table every repository gets.

    Args:
        agents_md: an `AGENTS.md`.

    Returns:
        One `[skill, trigger]` pair per row of the first skill table, in order.
    """
    skills_section = agents_md.read_text().split("## Skills")[1]
    table = next(
        block
        for block in skills_section.split("\n\n")
        if block.lstrip().startswith("| Skill")
    )
    return [
        [cell.strip() for cell in line.strip().strip("|").split("|")]
        for line in table.splitlines()
        if line.startswith("| `")
    ]


@pytest.mark.parametrize("kind", ["code", "docs"])
def test_the_general_skill_table_says_when_writing_skills_fires(
    tmp_path: Path,
    base_answers: dict[str, str],
    kind: str,
) -> None:
    answers = {**base_answers, "agentic_project_kind": kind}
    dst_path = render_answers(tmp_path, answers, f"writing-skills-row-{kind}")

    rows = _general_skill_rows(dst_path / "AGENTS.md")

    names = [name for name, _ in rows]
    assert "`writing-skills`" in names
    assert names == sorted(names), "the table is not in alphabetical order"
    assert dict(rows)["`writing-skills`"] == (
        "Writing or editing a skill, deriving a vendor skill, or reviewing a skill diff"
    )


AUTHORITY = (
    "**Writing skills:** the `writing-skills` skill is the authority on writing skills."
)


def _prose_naming_the_skill(agents_md: Path) -> list[str]:
    """The paragraphs outside the skill tables that name `writing-skills`.

    Args:
        agents_md: an `AGENTS.md`.

    Returns:
        The paragraphs, in the order the file has them.
    """
    return [
        paragraph.strip()
        for paragraph in agents_md.read_text().split("\n\n")
        if f"`{SKILL}`" in paragraph and not paragraph.lstrip().startswith("| Skill")
    ]


@pytest.mark.xfail(strict=True)
@pytest.mark.parametrize("kind", ["code", "docs"])
def test_agents_md_says_of_writing_skills_only_that_it_is_the_authority(
    tmp_path: Path,
    base_answers: dict[str, str],
    kind: str,
) -> None:
    """One sentence, so none of the skill's rules has a second home here (#85)."""
    answers = {**base_answers, "agentic_project_kind": kind}
    dst_path = render_answers(tmp_path, answers, f"writing-skills-authority-{kind}")

    assert _prose_naming_the_skill(dst_path / "AGENTS.md") == [AUTHORITY]


@pytest.mark.xfail(strict=True)
def test_the_root_agents_md_carries_the_authority_sentence() -> None:
    assert _prose_naming_the_skill(PROJECT_ROOT / "AGENTS.md") == [AUTHORITY]
