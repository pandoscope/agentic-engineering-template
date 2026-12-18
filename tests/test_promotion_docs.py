"""The prose half of promotion from the chat (#359, #446): an agent writes
the `pref-promote:` commit, the principal's verdict in the session is the
promotion, and the extraction pass runs in a sub-agent of its own.

The store's conventions are the one place that says who promotes; every
other file links there and says nothing more about it."""

from __future__ import annotations

import re
import subprocess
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
PROMOTION = re.compile(r"promot", re.IGNORECASE)
ACTOR = re.compile(
    r"approving review|approved by|\bapproves\b|principal'?s? review"
    r"|\bagents? writes?\b|written by an agent|by hand"
    r"|\b(?:principal|human|decider)s? (?:ruled|rules|decided|decides"
    r"|adopts?|adopting|promotes?)\b",
    re.IGNORECASE,
)
HUMAN_ONLY = re.compile(
    r"human[- ]only|human `?pref-promote|promoting human|human promotion"
    r"|a human decided|promot\w* by hand",
    re.IGNORECASE,
)

# Every file of the store and of the template's subtemplate.
SWEPT_FILES = [
    PROJECT_ROOT / name
    for name in subprocess.run(
        ["git", "ls-files", "-z", "decision-memory", "template"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split("\0")
    if name and not (PROJECT_ROOT / name).is_symlink()
]
assert CONVENTIONS in SWEPT_FILES, "git ls-files lists no store files"

# Each surface that speaks of promotion, and how it links the one place.
LINK = re.compile(r"conventions\.md(?:#promotion\)|`? § Promotion)")
LINKING_SURFACES = [
    STORE / "AGENTS.md",
    STORE / "README.md",
    STORE / "preferences.json",
    STORE / "tools" / "record.py",
    STORE / "tools" / "record_promote.py",
    EXTRACTION_SKILL,
    STORE / ".agents" / "skills" / "compact-preferences" / "SKILL.md",
    GUARDS,
    GLOSSARY_SOURCE,
]


def _who_promotes(text: str) -> list[str]:
    """The sentences of `text` that say who promotes a rule."""
    sentences = re.split(r"(?:(?<=[.!?;:])|(?<=[.!?;:]\*\*))\s+", text)
    return [s for s in sentences if PROMOTION.search(s) and ACTOR.search(s)]


def _flat_comments(path: Path) -> str:
    """The file's text with line breaks and comment markers folded, so
    a phrase split across the lines of a code comment, a quote or a
    directory tree still matches."""
    text = path.read_text(encoding="utf-8", errors="replace")
    text = re.sub(r"\n[ \t]*(?:│\s+)?(?:#|//|>)[ \t]?", "\n", text)
    return " ".join(text.split())


def _flat(path: Path) -> str:
    """The file's text with line breaks folded, so a phrase split by
    semantic line breaks, or across the comment lines of a directory
    tree, still matches."""
    text = re.sub(r"\n│\s+# ", "\n", path.read_text(encoding="utf-8"))
    return " ".join(text.split())


@pytest.mark.xfail(strict=True, reason="red")
def test_the_conventions_make_the_verdict_in_the_session_the_promotion() -> None:
    """#446: the principal's verdict in the session is the promotion,
    and the session's pull request merges without an approving review."""
    text = _flat(CONVENTIONS)
    assert "An agent writes the `pref-promote` commit" in text
    assert "the principal's verdict in the session is the promotion" in text
    assert (
        "`pref-promote: <rule>` (written by an agent, ruled by the principal "
        "in the session)" in text
    )
    assert "approving review on its pull request is the promotion" not in text
    assert "approved by the principal" not in text


@pytest.mark.xfail(strict=True, reason="red")
def test_the_conventions_say_how_the_session_pr_merges() -> None:
    text = _flat(CONVENTIONS)
    assert "`record.py submit` opens the session's pull request as a draft" in text
    assert (
        "the session marks it ready for review when its Promote step is through" in text
    )
    assert "The merge bot then merges it once every check is green" in text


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


def test_the_conventions_name_the_override() -> None:
    """#452: when the verb takes it, what it never covers, where it is kept."""
    text = _flat(CONVENTIONS)
    assert '`--override "<sentence>"`' in text
    assert "The override does not cover a record that names another session" in text
    assert 'Override: "<sentence>"' in text


@pytest.mark.parametrize(
    "path", SWEPT_FILES, ids=lambda p: str(p.relative_to(PROJECT_ROOT))
)
def test_no_file_calls_promotion_human(path: Path) -> None:
    assert not HUMAN_ONLY.search(_flat_comments(path)), path


@pytest.mark.parametrize(
    "path",
    [p for p in SWEPT_FILES if p != CONVENTIONS],
    ids=lambda p: str(p.relative_to(PROJECT_ROOT)),
)
def test_no_file_but_the_one_place_says_who_promotes(path: Path) -> None:
    assert _who_promotes(_flat_comments(path)) == []


@pytest.mark.parametrize(
    "path", LINKING_SURFACES, ids=lambda p: str(p.relative_to(PROJECT_ROOT))
)
def test_the_surface_links_the_one_place(path: Path) -> None:
    assert LINK.search(_flat_comments(path)) or ONE_PLACE_URL in path.read_text(
        encoding="utf-8"
    )


def test_the_glossary_copy_names_its_source() -> None:
    """The template's own glossary entry is a declared copy: it says it
    is vendored from the template, and holds its source's text."""
    copy = PROJECT_ROOT / "docs" / "glossary" / "preference-set.md"
    text = copy.read_text(encoding="utf-8")
    assert "Copier-vendored from the agentic-engineering-template" in text
    assert text == GLOSSARY_SOURCE.read_text(encoding="utf-8")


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


def test_a_proposal_links_the_one_place(tmp_path: Path) -> None:
    """The file `record.py propose` writes says promotion by pointing at
    the conventions, and names no one who promotes."""
    store = make_store(tmp_path, [])
    recorder = load_module(
        f"propose_recorder_{tmp_path.name}", store / "tools" / "record.py"
    )
    assert recorder.main(["propose", "--rule", "Prefers small diffs."]) == 0
    (proposal,) = (store / "proposals").glob("*.md")
    text = " ".join(proposal.read_text(encoding="utf-8").split())
    assert LINK.search(text)
    assert _who_promotes(text) == []


def test_the_glossary_entry_links_the_one_place_for_who_promotes() -> None:
    """Review review_spec-fidelity_sonnet_aet388_3, finding 0: the entry
    says promotion in one line that links to the store's conventions,
    and says nothing more about who promotes."""
    text = _flat(GLOSSARY_SOURCE)
    assert f"]({ONE_PLACE_URL})" in text
    assert _who_promotes(text) == []
