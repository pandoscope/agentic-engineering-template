"""Every skills lock entry names the commit its hash holds at (#57).

The copy task installs with a frozen lockfile, so a skill comes from the
commit its entry names, and a hash that does not match that commit fails
the render. `tests/test_update_idempotence.py` runs that install; these
tests check that no entry is left without a commit.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tests.render_support import PROJECT_ROOT, render_answers

COMMIT_SHA = re.compile(r"[0-9a-f]{40}")


def _entries_without_a_commit(lock_path: Path) -> list[str]:
    """Names of the lock's skills whose `ref` is not a full commit SHA.

    Args:
        lock_path: a `skills-lock.json`.

    Returns:
        The skill names, sorted; empty when every entry names a commit.
    """
    skills = json.loads(lock_path.read_text())["skills"]
    return sorted(
        name
        for name, entry in skills.items()
        if not COMMIT_SHA.fullmatch(entry.get("ref", ""))
    )


@pytest.mark.xfail(strict=True, reason="red: #57 pin the lock by commit")
def test_every_entry_of_the_root_lock_names_a_commit() -> None:
    lock_path = PROJECT_ROOT / "skills-lock.json"
    assert _entries_without_a_commit(lock_path) == []


@pytest.mark.xfail(strict=True, reason="red: #57 pin the lock by commit")
@pytest.mark.parametrize("kind", ["code", "docs"])
def test_every_entry_of_the_rendered_lock_names_a_commit(
    tmp_path: Path,
    base_answers: dict[str, str],
    kind: str,
) -> None:
    answers = {**base_answers, "agentic_project_kind": kind}
    dst_path = render_answers(tmp_path, answers, f"lock-{kind}")
    assert _entries_without_a_commit(dst_path / "skills-lock.json") == []
