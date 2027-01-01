"""What README.md says about an update that surprises (#77).

`copier update` renders the version the answers file records before it
applies the new one. The text concerns the template's own readers, so
the tests read the root README and render nothing."""

from __future__ import annotations

import re

from tests.render_support import PROJECT_ROOT

SECTION = "Automated template updates"
BEFORE = "Required setup in consuming repos"
SUBSECTION = "When a template update does not do what you expect"

# The principal's wording. The authoritative copy is the body of #77, under
# "Ruling of 2027-01-01". README.md and this constant change with it.
RULED_TEXT = """\
### When a template update does not do what you expect

`copier update` renders the old template version again before it applies the new one.
It needs this to tell your own edits from the template's.
The old version can therefore still affect the update.

| What you see | Why | What to do |
| --- | --- | --- |
| The update aborts in a task that the new version has already fixed. | The old version's tasks run first. | Add `--skip-tasks` to this one update, then run the new version's tasks by hand. They are listed under `_tasks` in `copier.yml`. |
| An option you had chosen was renamed, and your repository now has the default instead. | With `--defaults`, copier replaces a value the new version does not know with the new default, without an error. | Add `--data <key>=<new-value>` to this update. Do not edit the answers file first, because the old version rejects the new value. |
| The template has a new default, but your repository keeps the old value. | Your stored answer wins over a default. | Add `--data <key>=<value>`. |

The first case only happens when you run the update yourself,
because the update workflow always skips tasks.
"""


def _readme() -> str:
    return (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")


def _section() -> str:
    """Return the body of `## Automated template updates`, as written.

    Returns:
        The lines under the heading, up to the next `## ` heading.

    Raises:
        AssertionError: README.md has no such section.
    """
    match = re.search(rf"^## {SECTION}\n(.*?)(?=^## |\Z)", _readme(), re.M | re.S)
    assert match, f"no '## {SECTION}' section in README.md"
    return match.group(1)


def _subsection() -> str:
    """Return the subsection, its heading included, as written.

    Returns:
        The lines from `### When a template update does not do what you
        expect`, up to the next heading of the same or a higher level.

    Raises:
        AssertionError: the section has no such subsection.
    """
    match = re.search(rf"^### {SUBSECTION}\n.*?(?=^###? |\Z)", _section(), re.M | re.S)
    assert match, f"no '### {SUBSECTION}' in '## {SECTION}'"
    return match.group(0)


def _blocks(markdown: str) -> list[str]:
    """Split Markdown at its blank lines, into what a reader sees.

    Args:
        markdown: Markdown without fenced code.

    Returns:
        One string per block. A table keeps its rows, and the wrapped
        lines of any other block are joined with single spaces.
    """
    return [
        block if block.startswith("|") else " ".join(block.split())
        for block in markdown.strip().split("\n\n")
    ]


def _table_rows() -> list[list[str]]:
    """Return the subsection's table, header and delimiter rows included.

    Returns:
        One list of stripped cells per row.
    """
    return [
        [cell.strip() for cell in line.strip("|").split("|")]
        for line in _subsection().splitlines()
        if line.startswith("|")
    ]


def test_the_subsection_ends_automated_template_updates() -> None:
    subsections = re.findall(r"^### (.+)$", _section(), re.M)

    assert subsections[-2:] == [BEFORE, SUBSECTION]


def test_the_old_section_is_gone() -> None:
    assert "What the old version still controls" not in _readme()


def test_the_subsection_holds_the_ruled_text_word_for_word() -> None:
    assert _blocks(_subsection()) == _blocks(RULED_TEXT)


def test_the_text_states_the_one_cause() -> None:
    cause = _blocks(_subsection())[1]

    assert "renders the old template version again" in cause


def test_the_table_names_three_cases_each_with_reason_and_way_out() -> None:
    header, _delimiter, *cases = _table_rows()

    assert header == ["What you see", "Why", "What to do"]
    assert len(cases) == 3
    assert all(len(case) == 3 and all(case) for case in cases), cases


def test_the_first_case_concerns_an_update_that_a_person_runs() -> None:
    closing = _blocks(_subsection())[-1]

    assert "only happens when you run the update yourself" in closing
    assert "the update workflow always skips tasks" in closing


def test_the_stored_answer_example_is_not_the_disambiguate_pin() -> None:
    """The pin is `when: false`, so every update recomputes it."""
    assert "agentic_disambiguate_version" not in _subsection()
