"""What CLAUDE.md and AGENTS.md tell a session about reaching the forge.

In Claude Code on the Web the one GitHub route is `gh api` against REST
paths: the platform refuses GraphQL, so `gh` porcelain fails there, and
the built-in GitHub MCP tools that the section once named as the example
were retired (agentic-engineering-template#345). Each check runs on the
rendered template and on this repository's own stamp.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from tests.render_support import PROJECT_ROOT, render_answers

# Words that turn a sentence into a ban.
FORBIDDING = re.compile(r"\b(never|do not|don't|must not|disabled)\b", re.IGNORECASE)


def _section(text: str, heading: str) -> str:
    """Return the body of the `## <heading>` section of a Markdown text.

    Args:
        text: the whole Markdown document.
        heading: the section title, without the `## ` prefix.

    Returns:
        The lines after the heading, up to the next `## ` heading.

    Raises:
        AssertionError: the document has no such heading.
    """
    match = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    assert match, f"no '## {heading}' section in:\n{text}"
    return match.group(1)


def _sentences(text: str) -> list[str]:
    """Split prose into sentences, joining wrapped lines first."""
    flat = " ".join(text.split())
    return [part for part in re.split(r"(?<=[.!?])\s+", flat) if part]


@pytest.fixture(params=["rendered", "repo"])
def claude_md(
    request: pytest.FixtureRequest, tmp_path: Path, base_answers: dict[str, str]
) -> str:
    """CLAUDE.md as the template renders it, and as this repo carries it."""
    if request.param == "repo":
        return (PROJECT_ROOT / "CLAUDE.md").read_text()
    return (
        render_answers(tmp_path, base_answers, "env-tooling") / "CLAUDE.md"
    ).read_text()


def test_environment_tooling_names_gh_api_over_rest(claude_md: str) -> None:
    """The section names the route that works and where its routes live."""
    section = " ".join(_section(claude_md, "Environment Tooling").split())

    assert "`gh api`" in section
    assert "REST" in section
    assert "repos/{owner}/{repo}/pulls/{n}/ccr/" in section


def test_environment_tooling_names_the_graphql_refusal(claude_md: str) -> None:
    """The section names the failure a session meets, as the platform words it."""
    section = " ".join(_section(claude_md, "Environment Tooling").split())

    assert "GraphQL is not available from Claude Code sessions" in section
    assert "`gh` porcelain" in section
    assert "`ghx`" in section


def test_environment_tooling_names_no_retired_tool(claude_md: str) -> None:
    """The retired GitHub MCP tools are not named as the example."""
    section = _section(claude_md, "Environment Tooling")

    assert "MCP" not in section


def test_no_sentence_forbids_gh_api(claude_md: str) -> None:
    """No sentence of CLAUDE.md bans `gh` or `gh api`."""
    bans = [
        sentence
        for sentence in _sentences(claude_md)
        if FORBIDDING.search(sentence)
        and ("`gh`" in sentence or "`gh api`" in sentence)
    ]

    assert bans == []


def _tracker_paragraph(agents_md: str) -> str:
    """Return the paragraph that names the tracker CLI for all repository interaction."""
    for paragraph in agents_md.split("\n\n"):
        if "for all repository interaction" in paragraph:
            return paragraph
    raise AssertionError(f"no tracker-CLI paragraph in:\n{agents_md}")


@pytest.mark.parametrize("tracker_cli", ["ghx", "gh", "tea"])
def test_tracker_paragraph_defers_to_claude_md_in_managed_environments(
    tmp_path: Path,
    base_answers: dict[str, str],
    tracker_cli: str,
) -> None:
    """The tracker-CLI rule holds outside managed environments only, so
    AGENTS.md and CLAUDE.md do not contradict each other."""
    answers = {**base_answers, "agentic_tracker_cli": tracker_cli}
    agents_md = (
        render_answers(tmp_path, answers, f"tracker-{tracker_cli}") / "AGENTS.md"
    ).read_text()
    paragraph = " ".join(_tracker_paragraph(agents_md).split())

    assert "outside managed environments" in paragraph
    assert "`CLAUDE.md` § Environment Tooling" in paragraph


def test_repo_tracker_paragraph_defers_to_claude_md() -> None:
    """This repo's own AGENTS.md carries the same deferral."""
    paragraph = " ".join(
        _tracker_paragraph((PROJECT_ROOT / "AGENTS.md").read_text()).split()
    )

    assert "outside managed environments" in paragraph
    assert "`CLAUDE.md` § Environment Tooling" in paragraph


@pytest.mark.parametrize("path", ["CLAUDE.md", "AGENTS.md"])
def test_template_update_overwrites_the_section(path: str) -> None:
    """A template update rewrites both files in a consuming repo.

    A path in `_skip_if_exists` is seeded once and never updated, so
    the reworded section would never reach a repo stamped before it.
    """
    config = yaml.safe_load((PROJECT_ROOT / "copier.yml").read_text())
    guarded = [
        re.sub(r"\{%.*?%\}", "", entry).strip() for entry in config["_skip_if_exists"]
    ]

    assert path not in guarded
    assert (PROJECT_ROOT / "template" / f"{path}.jinja").exists()
