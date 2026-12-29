"""What README.md says about the Actions variable AGENTIC_RUNNER (#411).

The section concerns the template's users, so the tests read the root file
and render nothing."""

from __future__ import annotations

import json
import re

import pytest

from tests.render_support import PROJECT_ROOT

HEADING = "The runner of the rendered workflows"


def _section() -> str:
    """Return the body of the runner section, wrapped lines joined.

    Returns:
        The section as single-spaced prose.

    Raises:
        AssertionError: README.md has no such section.
    """
    text = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
    section = re.search(rf"^## {HEADING}\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    assert section, f"no '## {HEADING}' section in README.md"
    return " ".join(section.group(1).split())


@pytest.mark.xfail(strict=True)
def test_the_readme_names_the_variable_and_its_json_form() -> None:
    section = _section()
    assert "`AGENTIC_RUNNER`" in section
    assert "JSON" in section
    examples = re.findall(r"`(\"[^`]+\"|\[[^`]+\])`", section)
    values = [json.loads(example) for example in examples]
    assert any(isinstance(value, str) for value in values), examples
    assert any(isinstance(value, list) for value in values), examples


@pytest.mark.xfail(strict=True)
def test_the_readme_says_where_the_variable_is_set_on_each_plan() -> None:
    section = _section()
    assert "On a paid plan, set one organisation variable" in section
    assert "On GitHub Free, set a variable in each private repository" in section


@pytest.mark.xfail(strict=True)
def test_the_readme_limits_the_declaration_to_the_private_repositories() -> None:
    section = _section()
    assert "names the private repositories, never `all`" in section
