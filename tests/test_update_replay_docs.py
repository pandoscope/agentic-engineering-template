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


def _consequences() -> list[str]:
    """Return the section's list items, each with its wrapped lines joined."""
    items = re.findall(r"^- (.*?)(?=^- |\n\n|\Z)", _section(), re.M | re.S)
    return [" ".join(item.split()) for item in items]


def _consequence(marker: str) -> str:
    """Return the one list item that holds a marker.

    Args:
        marker: a string that only the wanted item holds.

    Returns:
        The item, as single-spaced prose.

    Raises:
        AssertionError: no item holds the marker, or more than one does.
    """
    found = [item for item in _consequences() if marker in item]
    assert len(found) == 1, f"{len(found)} items hold {marker!r}: {_consequences()}"
    return found[0]


def test_the_section_stands_beside_automated_template_updates() -> None:
    headings = re.findall(r"^## (.+)$", _readme(), re.M)

    assert SECTION in headings, f"no '## {SECTION}' in {headings}"
    assert abs(headings.index(SECTION) - headings.index(NEIGHBOUR)) == 1


def test_the_section_states_the_one_cause() -> None:
    cause = _cause()

    assert "`copier update` first renders the recorded old version again" in cause
    assert "that version's tasks and choices and the current answers" in cause


def test_a_fix_to_tasks_needs_one_update_without_them() -> None:
    tasks = _consequence("`_tasks`")

    assert "one update with `--skip-tasks`" in tasks
    assert "by hand" in tasks


def test_the_tasks_consequence_concerns_an_update_that_a_person_runs() -> None:
    tasks = _consequence("`_tasks`")

    assert "an update that a person runs" in tasks
    assert "the update workflow always passes `--skip-tasks`" in tasks


def test_a_renamed_choice_value_needs_data_on_that_update() -> None:
    choices = _consequence("`choices`")

    assert "a renamed value needs `--data <key>=<new-value>`" in choices


@pytest.mark.xfail(strict=True)
def test_a_changed_default_does_not_reach_a_stored_answer() -> None:
    default = _consequence("changed default")

    assert "does not reach a stored answer" in default
    assert "`--data <key>=<value>`" in default


@pytest.mark.xfail(strict=True)
def test_the_section_names_three_consequences() -> None:
    assert len(_consequences()) == 3


@pytest.mark.xfail(strict=True)
def test_the_stored_answer_example_is_not_the_disambiguate_pin() -> None:
    """The pin is `when: false`, so every update recomputes it."""
    _consequence("changed default")

    assert "agentic_disambiguate_version" not in _section()
