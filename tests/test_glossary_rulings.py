"""The principal's rulings of 2026-12-07 on the shared glossary entries.

Each test holds one ruling as the template source carries it; the
stamped copy under `docs/glossary/` follows from the self-application
test. The rulings are entries of the disposition file
`dispositions/review-principal-aet274-1.yml` in pandoscope/waybill.
"""

from __future__ import annotations

from pathlib import Path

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
