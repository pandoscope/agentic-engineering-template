"""The learning on the platform Stop hook's Unverified warning (skills#425).

In cloud sessions with a signing key, the platform's own Stop hook flags
every commit whose committer is not `noreply@anthropic.com` as Unverified
and advises a local identity and a reset author. Commits signed with the
environment's key verify only under the environment's own identity, so
that advice does not apply to them. Each check runs on the rendered
template and on this repository's own stamp.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.render_support import PROJECT_ROOT, render_answers


def _learnings(text: str) -> list[str]:
    """Return the bullets of the `## Learnings` section, one string each.

    Args:
        text: the whole CLAUDE.md.

    Returns:
        Each bullet with its continuation lines, newlines kept.

    Raises:
        AssertionError: the document has no Learnings section.
    """
    match = re.search(r"^## Learnings\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    assert match, f"no '## Learnings' section in:\n{text}"
    return [
        "- " + bullet.rstrip()
        for bullet in re.split(r"^- ", match.group(1), flags=re.M)[1:]
    ]


def _stop_hook_learning(bullets: list[str]) -> str:
    """Return the one learning that names the platform Stop hook."""
    found = [bullet for bullet in bullets if "Stop hook" in bullet]
    assert len(found) == 1, f"expected one Stop hook learning, got {found}"
    return found[0]


@pytest.fixture(params=["rendered", "repo"])
def claude_md(
    request: pytest.FixtureRequest, tmp_path: Path, base_answers: dict[str, str]
) -> str:
    """CLAUDE.md as the template renders it, and as this repo carries it."""
    if request.param == "repo":
        return (PROJECT_ROOT / "CLAUDE.md").read_text()
    return (
        render_answers(tmp_path, base_answers, "learnings") / "CLAUDE.md"
    ).read_text()


def test_learning_names_the_unverified_warning_and_the_signed_commits(
    claude_md: str,
) -> None:
    """The learning names the warning and the commits it does not apply to."""
    learning = " ".join(_stop_hook_learning(_learnings(claude_md)).split())

    assert "Cloud sessions" in learning
    assert "platform Stop hook" in learning
    assert "Unverified" in learning
    assert "identity advice" in learning
    assert "signed with the environment's key" in learning


def test_learning_keeps_the_identity_and_never_resets_the_author(
    claude_md: str,
) -> None:
    """The learning tells the session what to do instead of the hook's advice."""
    learning = " ".join(_stop_hook_learning(_learnings(claude_md)).split())

    assert "keep" in learning
    assert "identity" in learning
    assert "never reset the author" in learning


def test_learning_is_as_terse_as_the_others(claude_md: str) -> None:
    """The learning spans no more lines than the longest other learning."""
    bullets = _learnings(claude_md)
    learning = _stop_hook_learning(bullets)
    others = [bullet for bullet in bullets if bullet != learning]

    assert others, "the Learnings section holds no other learning"
    longest = max(len(bullet.splitlines()) for bullet in others)
    assert len(learning.splitlines()) <= longest
