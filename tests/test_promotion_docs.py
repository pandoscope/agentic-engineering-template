"""The prose half of promotion from the chat (#359): an agent writes the
`pref-promote:` commit, the principal's approving review is the promotion,
and the extraction pass runs in a sub-agent of its own."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tests.conftest import load_module
from tests.recorder_support import make_store

PROJECT_ROOT = Path(__file__).parent.parent
STORE = PROJECT_ROOT / "decision-memory"
CONVENTIONS = STORE / "docs" / "conventions.md"
EXTRACTION_SKILL = STORE / ".agents" / "skills" / "extract-preferences" / "SKILL.md"
GUARDS = STORE / ".github" / "guards" / "guards.py"
GLOSSARY_SOURCE = PROJECT_ROOT / "template" / "docs" / "glossary" / "preference-set.md"

# The one place that says who promotes a rule, as a repository that has
# no store of its own reaches it.
ONE_PLACE_URL = (
    "https://github.com/pandoscope/agentic-engineering-template/blob/main/"
    "decision-memory/docs/conventions.md#promotion"
)

# A sentence that speaks of promotion and names who does it.
PROMOTION = re.compile(r"promot", re.I)
ACTOR = re.compile(
    r"principal|human|by hand|decider|approv|\bagents? writes?\b|written by an agent",
    re.I,
)


# Every surface that states who promotes a rule.
PROMOTION_SURFACES = [
    CONVENTIONS,
    STORE / "AGENTS.md",
    STORE / "README.md",
    STORE / "preferences.json",
    STORE / "tools" / "record.py",
    EXTRACTION_SKILL,
    STORE / ".agents" / "skills" / "compact-preferences" / "SKILL.md",
    PROJECT_ROOT / "template" / "docs" / "glossary" / "preference-set.md",
    GUARDS,
]
HUMAN_ONLY = re.compile(
    r"human[- ]only|human `?pref-promote|promoting human|human promotion"
    r"|a human decided",
    re.I,
)


# Both halves of a promotion, as every surface that names one says them.
AGENT_WRITES = re.compile(r"an agent writes the `pref-promote:?` commit", re.I)
REVIEW_PROMOTES = re.compile(r"the principal's approving review promotes it", re.I)
BOTH_HALVES_SURFACES = [
    STORE / "AGENTS.md",
    EXTRACTION_SKILL,
    STORE / ".agents" / "skills" / "compact-preferences" / "SKILL.md",
]


def _says_both_halves(text: str) -> None:
    assert AGENT_WRITES.search(text), "names no agent writing the commit"
    assert REVIEW_PROMOTES.search(text), "names no approving review promoting"


def _who_promotes(text: str) -> list[str]:
    """The sentences of `text` that say who promotes a rule."""
    sentences = re.split(r"(?:(?<=[.!?;:])|(?<=[.!?;:]\*\*))\s+", text)
    return [s for s in sentences if PROMOTION.search(s) and ACTOR.search(s)]


def _flat(path: Path) -> str:
    """The file's text with line breaks folded, so a phrase split by
    semantic line breaks, or across the comment lines of a directory
    tree, still matches."""
    text = re.sub(r"\n│\s+# ", "\n", path.read_text(encoding="utf-8"))
    return " ".join(text.split())


def test_the_conventions_make_the_approving_review_the_promotion() -> None:
    text = _flat(CONVENTIONS)
    assert "An agent writes the `pref-promote` commit" in text
    assert (
        "the principal's approving review on its pull request is the promotion" in text
    )
    assert (
        "`pref-promote: <rule>` (written by an agent, approved by the principal)"
        in text
    )


def test_the_conventions_say_what_a_promotion_commit_holds() -> None:
    text = _flat(CONVENTIONS)
    assert (
        "A `pref-promote` commit holds the principal's verdict, quoted, "
        "and the link to the session that ruled" in text
    )


def test_the_conventions_date_an_unconfirmed_rule_by_its_promotion() -> None:
    text = _flat(CONVENTIONS)
    assert (
        "| `last` | Date of the most recent confirmation; "
        "for a rule never confirmed, the date of its promotion |" in text
    )


def test_the_conventions_name_the_promote_verb() -> None:
    assert "record.py promote" in _flat(CONVENTIONS)


@pytest.mark.parametrize(
    "path", PROMOTION_SURFACES, ids=lambda p: str(p.relative_to(PROJECT_ROOT))
)
def test_no_surface_calls_promotion_human_only(path: Path) -> None:
    assert not HUMAN_ONLY.search(_flat(path)), path


def test_the_guards_do_not_call_the_merge_the_human_gate() -> None:
    """The comment above `PREF_EDIT_TYPES` names the principal's approving
    review as the gate, not a human's merge."""
    assert "human gate" not in _flat(GUARDS)


def test_the_readme_links_the_one_place_for_who_promotes() -> None:
    """Review review_spec-fidelity_sonnet_aet388_3, finding 1: the
    "Proposals:" line and the tree's line for `proposals/` say promotion
    by pointing at the store's conventions, and say nothing more about
    who promotes."""
    text = _flat(STORE / "README.md")
    assert "](docs/conventions.md#promotion)" in text
    assert (
        "`proposals/` (one rule per file); a rule enters the active set only by [promotion]"
        in text
    )
    assert "awaiting promotion (docs/conventions.md § Promotion" in text
    assert _who_promotes(text) == []


def test_the_extraction_pass_runs_in_a_sub_agent() -> None:
    text = _flat(EXTRACTION_SKILL)
    assert "runs in a sub-agent of its own" in text
    assert "sees the records, not the conversation" in text


@pytest.mark.parametrize(
    "path", BOTH_HALVES_SURFACES, ids=lambda p: str(p.relative_to(PROJECT_ROOT))
)
def test_the_surface_says_an_agent_writes_and_the_review_promotes(
    path: Path,
) -> None:
    _says_both_halves(_flat(path))


def test_the_preferences_comment_says_an_agent_writes_and_the_review_promotes() -> None:
    comment = json.loads((STORE / "preferences.json").read_text(encoding="utf-8"))[
        "_comment"
    ]
    _says_both_halves(comment)


def test_a_proposal_says_an_agent_writes_and_the_review_promotes(
    tmp_path: Path,
) -> None:
    """The file `record.py propose` writes names both halves."""
    store = make_store(tmp_path, [])
    recorder = load_module(
        f"propose_recorder_{tmp_path.name}", store / "tools" / "record.py"
    )
    assert recorder.main(["propose", "--rule", "Prefers small diffs."]) == 0
    (proposal,) = (store / "proposals").glob("*.md")
    _says_both_halves(" ".join(proposal.read_text(encoding="utf-8").split()))


def test_the_glossary_entry_links_the_one_place_for_who_promotes() -> None:
    """Review review_spec-fidelity_sonnet_aet388_3, finding 0: the entry
    says promotion in one line that links to the store's conventions,
    and says nothing more about who promotes."""
    text = _flat(GLOSSARY_SOURCE)
    assert f"]({ONE_PLACE_URL})" in text
    assert _who_promotes(text) == []
