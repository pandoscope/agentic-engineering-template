"""The secret scan blocks a key that carries the answered prefix (#513)."""

from __future__ import annotations

import re
import secrets
import tomllib
from pathlib import Path

import pytest

from tests.render_support import PROJECT_ROOT
from tests.secret_scan_support import (
    SCANNED_SUBTEMPLATES,
    assert_no_leak,
    assert_one_leak,
    commit_through_hook,
    generated_key,
    needs_the_job_platform,
    scan_as_ci,
    stamp_repo,
)


def _scan_config(repo: Path) -> dict:
    """Return the parsed `.gitleaks.toml` at the root of a stamp."""
    return tomllib.loads((repo / ".gitleaks.toml").read_text())


def _github_token() -> str:
    """Return a token that only gitleaks' own GitHub rule knows."""
    return f"ghp_{secrets.token_hex(18)}"


def test_the_hook_refuses_a_commit_with_a_generated_key(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    repo = stamp_repo(tmp_path, base_answers, "pando")
    key = generated_key("pando")

    assert_one_leak(commit_through_hook(repo, f"{key}\n"), key)


@needs_the_job_platform
@pytest.mark.parametrize("subtemplate", SCANNED_SUBTEMPLATES)
def test_the_ci_scan_fails_on_a_generated_key(
    tmp_path: Path, base_answers: dict[str, str], subtemplate: str
) -> None:
    repo = stamp_repo(tmp_path, base_answers, "pando", subtemplate)
    key = generated_key("pando")

    assert_one_leak(scan_as_ci(repo, f"{key}\n"), key)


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


@pytest.mark.parametrize("subtemplate", SCANNED_SUBTEMPLATES)
def test_the_rule_follows_the_answered_prefix(
    tmp_path: Path, base_answers: dict[str, str], subtemplate: str
) -> None:
    config = _scan_config(stamp_repo(tmp_path, base_answers, "acme", subtemplate))

    assert config["extend"] == {"useDefault": True}
    (rule,) = config["rules"]
    assert re.search(rule["regex"], generated_key("acme"))
    assert re.search(rule["regex"], generated_key("acme", "api_v2"))
    # An escaped newline puts a letter right before the key.
    assert re.search(rule["regex"], f'"first line\\n{generated_key("acme")}"')
    assert not re.search(rule["regex"], generated_key("pando"))


@pytest.mark.parametrize("subtemplate", SCANNED_SUBTEMPLATES)
def test_no_answer_adds_no_rule(
    tmp_path: Path, base_answers: dict[str, str], subtemplate: str
) -> None:
    config = _scan_config(stamp_repo(tmp_path, base_answers, None, subtemplate))

    assert config == {"extend": {"useDefault": True}}


def test_the_hook_scans_for_the_answered_prefix_only(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    repo = stamp_repo(tmp_path, base_answers, "acme")

    assert_no_leak(commit_through_hook(repo, f"{generated_key('pando')}\n"))
    key = generated_key("acme")
    assert_one_leak(commit_through_hook(repo, f"{key}\n"), key)


def test_every_subtemplate_ships_the_same_scan_config() -> None:
    """Copier renders one subtemplate at a time, so each holds a copy."""
    sources = [
        (PROJECT_ROOT / subtemplate / ".gitleaks.toml.jinja").read_bytes()
        for subtemplate in SCANNED_SUBTEMPLATES
    ]

    assert len(set(sources)) == 1


@pytest.mark.parametrize("prefix", ["Acme", "acme-corp", "a.*", "1acme", "a'''"])
def test_a_prefix_that_is_no_lowercase_name_stops_the_stamp(
    tmp_path: Path, base_answers: dict[str, str], prefix: str
) -> None:
    """The prefix lands inside the rule's regex, and a key is lowercase."""
    with pytest.raises(ValueError, match="agentic_key_prefix"):
        stamp_repo(tmp_path, base_answers, prefix)
