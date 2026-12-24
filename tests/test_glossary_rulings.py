"""The principal's rulings of 2026-12-07 on the shared glossary entries.

Each test holds one ruling as the template source carries it; the
stamped copy under `docs/glossary/` follows from the self-application
test. The rulings are entries of the disposition file
`dispositions/review-principal-aet274-1.yml` in pandoscope/waybill.
"""

from __future__ import annotations

from pathlib import Path
import re

PROJECT_ROOT = Path(__file__).parent.parent
SOURCE_DIR = PROJECT_ROOT / "template" / "docs" / "glossary"


def _avoid_list(term: str) -> list[str]:
    """The comma-separated names on the entry's `_Avoid_:` line.

    Raises AssertionError when the entry has no avoid line.
    """
    for line in (SOURCE_DIR / f"{term}.md").read_text().splitlines():
        if line.startswith("_Avoid_:"):
            names = line.removeprefix("_Avoid_:").split(",")
            return [name.strip() for name in names]
    raise AssertionError(f"{term}: no _Avoid_ line")


def test_the_worker_avoids_cell_and_pando_cell_beside_subagent() -> None:
    # Ruling 0, as aet#296 specifies: the old names of the entry.
    assert _avoid_list("pando-worker") == ["subagent", "cell", "Pando cell"]


def test_the_tool_entry_creates_a_forge_org_not_a_github_organization() -> None:
    # Ruling 1: the rest of the entry keeps the principal's wording.
    body = (SOURCE_DIR / "pandoscope-tool.md").read_text()
    prose = " ".join(body.split())
    assert "This tool can create a forge [org](org.md) and" in prose
    assert "GitHub" not in body


def _template_files_linking(slug: str) -> list[str]:
    """Template sources that link the glossary file `<slug>.md`.

    A longer slug ending in the same words, such as `llm-harness` for
    `harness`, is not a link to it.
    """
    link = re.compile(rf"(?<![\w-]){re.escape(slug)}\.md\b")
    hits: list[str] = []
    for path in sorted((PROJECT_ROOT / "template").rglob("*")):
        if path.is_file() and link.search(path.read_text(errors="replace")):
            hits.append(str(path.relative_to(PROJECT_ROOT)))
    return hits


def test_the_harness_is_renamed_llm_harness_with_the_principals_definition() -> None:
    # Ruling 2: a glossary term pairs with at least one other word
    # (skills#284); only the term changes, the definition stays.
    assert not (SOURCE_DIR / "harness.md").exists()
    body = (SOURCE_DIR / "llm-harness.md").read_text()
    prose = " ".join(body.split())
    assert body.startswith("## LLM harness\n")
    assert (
        "An environment that harnesses the _energy_ of an "
        "[LLM](large-language-model.md). An **LLM harness** such as "
        "Claude Code, Hermes or Codex gives the model tools, files and a "
        "working environment."
    ) in prose
    assert "start the model through a webhook" in prose
    assert _avoid_list("llm-harness") == ["wrapper"]
    assert _template_files_linking("harness") == []


def test_the_agent_is_renamed_llm_agent_and_names_its_two_parts() -> None:
    # Ruling 3, for the reason of ruling 2; agent session keeps its name.
    assert not (SOURCE_DIR / "agent.md").exists()
    body = (SOURCE_DIR / "llm-agent.md").read_text()
    prose = " ".join(body.split())
    assert body.startswith("## LLM agent\n")
    assert (
        "An **LLM agent** is the combination of an "
        "[LLM](large-language-model.md) and an [LLM harness](llm-harness.md)."
    ) in prose
    assert _avoid_list("llm-agent") == ["assistant"]
    assert _template_files_linking("agent") == []
    session = (SOURCE_DIR / "agent-session.md").read_text()
    assert "[LLM agent](llm-agent.md)" in session


def test_the_driver_links_pando_in_its_text_not_as_its_namesake() -> None:
    # Ruling 5, on the fix of entry 4: the driver links Pando the way the
    # worker does, in the sentence on who starts the session.
    body = (SOURCE_DIR / "pando-driver.md").read_text()
    prose = " ".join(body.split())
    assert "named after" not in prose
    assert body.count("](pando.md)") == 1
    assert (
        "The **Pando driver** is the set of hooks installed into the "
        "[LLM agent](llm-agent.md)'s [LLM harness](llm-harness.md) that "
        "steers one [agent session](agent-session.md): the hooks keep the "
        "session's conversation going."
    ) in prose
    assert (
        "When [Pando](pando.md) creates a waybill order, a Routine starts a "
        "session that installs them, and the session works until the "
        "driver's checks pass."
    ) in prose


def test_the_pandoscope_entry_keeps_what_the_pandoscope_repository_said() -> None:
    # Ruling of 2026-12-17 (#427): one merged text that keeps what each says.
    # pandoscope/pandoscope carried its own entry; each phrase is one of
    # its claims that this entry lacked.
    body = (SOURCE_DIR / "pandoscope.md").read_text()
    prose = " ".join(body.split())
    for claim in (
        "Pandoscope is an instrument for agentic engineering",
        "high-level commands",
        "any [LLM agent](llm-agent.md)",
        "self-improving software factory",
        "stamps its templates",
        "installs its skills",
        "build, review and keep its memory",
        "turns every failure into a regression test",
    ):
        assert claim in prose, f"the merged entry lost: {claim}"


def test_the_pandoscope_entry_keeps_the_principals_definition() -> None:
    # The merge of #427 adds to the entry and leaves its definition alone.
    body = (SOURCE_DIR / "pandoscope.md").read_text()
    prose = " ".join(body.split())
    assert (
        "**Pandoscope** is a software factory. It learns how the process of "
        "implementing the software product it helps build works. It builds its "
        "own tool (available as `pandoscope`) with its own process, so by "
        "nature it also improves itself."
    ) in prose
