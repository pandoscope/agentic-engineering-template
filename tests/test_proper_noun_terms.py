"""Pando and Pandoscope declare themselves proper nouns (#363).

Both headings carry one leading capital, which the drift check reads as
heading style, so mid-sentence "Pando" and "Pandoscope" read as wrong
casing. disambiguate 0.5.0 lets a term declare its casing with
`<!-- d10e: proper-noun -->` (pandoscope/disambiguate#41), so the
shared entries declare it and need no term-case suppression.
"""

from __future__ import annotations

from pathlib import Path
import shlex
import shutil
import subprocess

import pytest
import yaml

from tests.render_support import PROJECT_ROOT, render_answers
from tests.test_shared_glossary import SHARED_TERMS

PIN = "0.5.0"
PROPER_NOUN = "<!-- d10e: proper-noun -->"
PROPER_NOUNS = {"pando": "Pando", "pandoscope": "Pandoscope"}
GLOSSARIES = (
    PROJECT_ROOT / "template" / "docs" / "glossary",
    PROJECT_ROOT / "docs" / "glossary",
)


def _hook_entries(repo: Path) -> dict[str, str]:
    """Map each disambiguate hook id of `repo` to its entry."""
    config = yaml.safe_load((repo / ".pre-commit-config.yaml").read_text())
    return {
        hook["id"]: hook["entry"]
        for hook_repo in config["repos"]
        for hook in hook_repo.get("hooks", [])
        if hook["id"] in {"disambiguate-lint", "disambiguate-drift"}
    }


def _term_case_slugs(output: str) -> set[str]:
    """Return the slugs the drift check reports a term-case finding for."""
    slugs = set()
    for line in output.splitlines():
        if ": term-case: " not in line:
            continue
        slug = line.rsplit("ignore[term-case] ", 1)[1].removesuffix(" -->")
        slugs.add(slug)
    return slugs


def test_a_fresh_stamp_pins_disambiguate_0_5_0(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """The hook, the docs commands and the scripts all run the one pin."""
    dst = render_answers(tmp_path, base_answers, "pin")

    script_pin = (dst / "scripts" / "ci" / "disambiguate-version").read_text()
    assert script_pin.strip() == PIN

    entries = _hook_entries(dst)
    assert set(entries) == {"disambiguate-lint", "disambiguate-drift"}
    for hook_id, entry in sorted(entries.items()):
        assert f"uvx disambiguate=={PIN} " in entry, f"{hook_id}: {entry}"

    agents = (dst / "AGENTS.md").read_text()
    commands = [line for line in agents.splitlines() if "uvx disambiguate" in line]
    assert commands, "AGENTS.md names no disambiguate command"
    for line in commands:
        assert f"uvx disambiguate=={PIN} " in line, line


def test_a_fresh_stamps_drift_check_takes_pando_and_pandoscope_as_proper_nouns(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """Capitalized mid-sentence passes; lowercase mid-sentence is reported."""
    if shutil.which("uvx") is None:
        pytest.skip("the drift hook runs disambiguate through uvx")
    dst = tmp_path / "fresh"
    dst.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=dst, check=True)
    render_answers(tmp_path, base_answers, "fresh")
    drift = shlex.split(_hook_entries(dst)["disambiguate-drift"])
    readme = dst / "README.md"
    seeded = readme.read_text()

    def term_case_after(sentence: str) -> set[str]:
        readme.write_text(f"{seeded}\n{sentence}\n", encoding="utf-8")
        result = subprocess.run(drift, cwd=dst, capture_output=True, text=True)
        return _term_case_slugs(result.stdout + result.stderr) & set(PROPER_NOUNS)

    capitalized = "The principal asks Pando, and the work runs on Pandoscope today."
    assert term_case_after(capitalized) == set()

    lowercase = "The principal asks pando, and the work runs on pandoscope today."
    assert term_case_after(lowercase) == set(PROPER_NOUNS)


@pytest.mark.parametrize("glossary", GLOSSARIES, ids=["template", "rendered"])
@pytest.mark.parametrize("slug", sorted(PROPER_NOUNS))
def test_pando_and_pandoscope_declare_themselves_proper_nouns(
    glossary: Path,
    slug: str,
) -> None:
    body = (glossary / f"{slug}.md").read_text()
    assert body.startswith(f"## {PROPER_NOUNS[slug]}\n")
    assert PROPER_NOUN in body, f"{glossary}/{slug}.md must declare its casing"


@pytest.mark.parametrize("glossary", GLOSSARIES, ids=["template", "rendered"])
def test_no_shared_entry_suppresses_term_case_for_pando_or_pandoscope(
    glossary: Path,
) -> None:
    for term in sorted(SHARED_TERMS):
        body = (glossary / f"{term}.md").read_text()
        for slug in PROPER_NOUNS:
            suppression = f"ignore[term-case] {slug} -->"
            assert suppression not in body, f"{glossary}/{term}.md: {suppression}"


def test_the_templates_own_drift_check_passes() -> None:
    if shutil.which("uvx") is None:
        pytest.skip("the drift check runs disambiguate through uvx")
    pin = (PROJECT_ROOT / "scripts" / "ci" / "disambiguate-version").read_text()
    result = subprocess.run(
        ["uvx", f"disambiguate=={pin.strip()}", "--drift"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"pin={pin.strip()}\n{result.stdout}{result.stderr}"
