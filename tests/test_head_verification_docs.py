"""What docs/conventions.md says about where self-application is verified (#114).

`tests/test_self_application.py` is red on every commit between a template
change and its stamp. The conventions state that this repository verifies
the invariant at HEAD. The rule concerns this repository alone, so the
tests read the root file and render nothing."""

from __future__ import annotations

import re

import pytest

from tests.render_support import PROJECT_ROOT

SECTION = "Template-First Changes"
HEADING = "Self-application is verified at HEAD"


def _exemption() -> str:
    """Return the body of the HEAD-verification subsection, wrapped lines joined.

    Returns:
        The subsection under § Template-First Changes, as single-spaced prose.

    Raises:
        AssertionError: the section or its subsection is missing.
    """
    path = PROJECT_ROOT / "docs" / "conventions.md"
    text = path.read_text(encoding="utf-8")
    section = re.search(rf"^## {SECTION}[^\n]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    assert section, f"no '## {SECTION}' section in {path}"
    subsection = re.search(
        rf"^### {HEADING}\n(.*?)(?=^### |\Z)", section.group(1), re.M | re.S
    )
    assert subsection, f"no '### {HEADING}' under '## {SECTION}' in {path}"
    return " ".join(subsection.group(1).split())


def test_the_conventions_state_that_self_application_is_verified_at_head() -> None:
    exemption = _exemption()
    assert "verified at HEAD" in exemption
    assert "per-commit walk" in exemption
    assert "`test_self_application`" in exemption


def test_the_exemption_is_not_worded_as_a_skip() -> None:
    """The invariant holds and is checked once."""
    assert "skip" not in _exemption().lower()


@pytest.mark.xfail(strict=True)
def test_the_conventions_say_why_no_commit_order_avoids_the_red() -> None:
    """The stamp cannot come first, leaves red behind when it follows, and
    cannot share the commit of the template change."""
    exemption = _exemption()
    assert "The stamp cannot come before the template change" in exemption
    assert "every commit from that change until the stamp is red" in exemption
    assert "`self-application-route`" in exemption
