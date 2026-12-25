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


@pytest.mark.xfail(strict=True)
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


@pytest.mark.xfail(strict=True)
def test_the_root_lock_carries_the_rendered_writing_skills_entry(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    dst_path = render_answers(tmp_path, base_answers, "writing-skills-root-lock")

    rendered = _locked_skills(dst_path / "skills-lock.json")
    root = _locked_skills(PROJECT_ROOT / "skills-lock.json")

    assert root.get(SKILL) is not None
    assert root[SKILL] == rendered[SKILL]
