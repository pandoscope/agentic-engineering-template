"""What README.md says the old version still controls in an update (#77).

`copier update` renders the version the answers file records before it
applies the new one. The rules concern the template's own readers, so
the tests read the root README and render nothing."""

from __future__ import annotations

import re

import pytest

from tests.render_support import PROJECT_ROOT

SECTION = "What the old version still controls"
NEIGHBOUR = "Automated template updates"


def _readme() -> str:
    return (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")


def _section() -> str:
    """Return the body of the section, as written.

    Returns:
        The lines under `## What the old version still controls`, up to the
        next `## ` heading.

    Raises:
        AssertionError: README.md has no such section.
    """
    match = re.search(rf"^## {SECTION}\n(.*?)(?=^## |\Z)", _readme(), re.M | re.S)
    assert match, f"no '## {SECTION}' section in README.md"
    return match.group(1)


def _cause() -> str:
    """Return the prose above the section's first list item, lines joined."""
    prose = re.split(r"^- ", _section(), maxsplit=1, flags=re.M)[0]
    return " ".join(prose.split())


@pytest.mark.xfail(strict=True)
def test_the_section_stands_beside_automated_template_updates() -> None:
    headings = re.findall(r"^## (.+)$", _readme(), re.M)

    assert SECTION in headings, f"no '## {SECTION}' in {headings}"
    assert abs(headings.index(SECTION) - headings.index(NEIGHBOUR)) == 1


@pytest.mark.xfail(strict=True)
def test_the_section_states_the_one_cause() -> None:
    cause = _cause()

    assert "`copier update` first renders the recorded old version again" in cause
    assert "that version's tasks and choices and the current answers" in cause
