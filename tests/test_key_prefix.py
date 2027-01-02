"""The secret scan blocks a key that carries the answered prefix (#513)."""

from __future__ import annotations

import secrets
from pathlib import Path

import pytest

from tests.secret_scan_support import (
    SCANNED_SUBTEMPLATES,
    assert_no_leak,
    assert_one_leak,
    commit_through_hook,
    needs_the_job_platform,
    scan_as_ci,
    stamp_repo,
)


def _github_token() -> str:
    """Return a token that only gitleaks' own GitHub rule knows."""
    return f"ghp_{secrets.token_hex(18)}"


def test_the_hook_refuses_what_a_default_rule_knows(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    repo = stamp_repo(tmp_path, base_answers, "pando")
    token = _github_token()

    assert_one_leak(commit_through_hook(repo, f"{token}\n"), token)


@needs_the_job_platform
@pytest.mark.parametrize("prefix", ["pando", None])
@pytest.mark.parametrize("subtemplate", SCANNED_SUBTEMPLATES)
def test_the_ci_scan_fails_on_what_a_default_rule_knows(
    tmp_path: Path,
    base_answers: dict[str, str],
    subtemplate: str,
    prefix: str | None,
) -> None:
    repo = stamp_repo(tmp_path, base_answers, prefix, subtemplate)
    token = _github_token()

    assert_one_leak(scan_as_ci(repo, f"{token}\n"), token)


def test_the_hook_lets_a_placeholder_pass(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    repo = stamp_repo(tmp_path, base_answers, "pando")

    assert_no_leak(commit_through_hook(repo, "pando_preview_<random>\n"))
