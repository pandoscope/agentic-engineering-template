"""What the "Failures Become Rules" section of AGENTS.md tells a session.

The section names where the prevention of a failure goes, in the order
of the admission bar of agentic-engineering-template#63: machine
enforcement first, prose only for the residue. It also tells the
session to look for an open ticket on the same defect before it files
one (agentic-engineering-template#376). Each check runs on the rendered
template and on this repository's own stamp.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.render_support import PROJECT_ROOT, render_answers

HEADING = "Failures Become Rules"

# The section's body on main before agentic-engineering-template#376,
# measured in words and in characters of the Markdown source.
WORDS_BEFORE = 85
CHARACTERS_BEFORE = 550


def _section(text: str) -> str:
    """Return the body of the `## Failures Become Rules` section.

    Args:
        text: the whole AGENTS.md.

    Returns:
        The lines after the heading, up to the next `## ` heading.

    Raises:
        AssertionError: the document has no such heading.
    """
    match = re.search(rf"^## {HEADING}\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    assert match, f"no '## {HEADING}' section in:\n{text}"
    return match.group(1)


def _flat(text: str) -> str:
    """Join wrapped lines into one line of single-spaced prose."""
    return " ".join(text.split())


@pytest.fixture(params=["rendered", "repo"])
def section(
    request: pytest.FixtureRequest, tmp_path: Path, base_answers: dict[str, str]
) -> str:
    """The section as the template renders it, and as this repo carries it."""
    if request.param == "repo":
        agents_md = (PROJECT_ROOT / "AGENTS.md").read_text()
    else:
        rendered = render_answers(tmp_path, base_answers, "failures-rules")
        agents_md = (rendered / "AGENTS.md").read_text()
    return _section(agents_md)


def test_the_section_states_the_ruled_order(section: str) -> None:
    """A hook or CI check; else a doctor check; else a prose rule."""
    flat = _flat(section)

    hook = flat.find("a hook or CI check")
    doctor = flat.find("else a doctor check")
    prose = flat.find("else a prose rule")

    assert hook != -1, flat
    assert doctor != -1, flat
    assert prose != -1, flat
    assert hook < doctor < prose, flat


def test_a_prose_rule_goes_into_the_rules_artifact_or_its_skill(section: str) -> None:
    """The artifact of #123 with an ID and a tier, or the one skill it governs."""
    flat = _flat(section)

    assert "rules artifact of agentic-engineering-template#123" in flat
    assert "with an ID and a tier" in flat
    assert re.search(r"\bthe skill\b", flat), flat


def test_until_the_artifact_is_built_the_rule_waits_on_123(section: str) -> None:
    """Without the artifact, the rule is parked as a ticket on #123."""
    flat = _flat(section)

    assert re.search(
        r"Until #123 is built, the rule waits as a ticket on #123", flat
    ), flat


def test_the_session_searches_open_tickets_before_it_files(section: str) -> None:
    """Search the org's open tickets first; add to an existing one."""
    flat = _flat(section)

    search = flat.find("search the")
    assert search != -1, flat
    assert "open tickets" in flat[search:]
    assert "same defect" in flat[search:]
    assert "existing ticket" in flat[search:]


def test_preferred_no_longer_stands_with_the_agents_md_rule(section: str) -> None:
    assert "preferred" not in section.lower()


def test_the_section_is_no_longer_than_before(section: str) -> None:
    body = section.strip()

    assert len(body.split()) <= WORDS_BEFORE
    assert len(body) <= CHARACTERS_BEFORE
