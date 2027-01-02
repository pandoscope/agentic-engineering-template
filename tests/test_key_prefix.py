"""The secret scan blocks a key that carries the answered prefix (#513)."""

from __future__ import annotations

import re
import secrets
import subprocess
import tomllib
from pathlib import Path

import copier
import pytest

from tests.render_support import (
    PROJECT_ROOT,
    check_file_contents,
    release,
    run_git,
    template_repo,
)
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


def test_the_hook_refuses_a_key_whose_purpose_holds_false(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    """The default rules allow every secret that holds `false`."""
    repo = stamp_repo(tmp_path, base_answers, "pando")
    key = generated_key("pando", "false_positive")

    assert_one_leak(commit_through_hook(repo, f"{key}\n"), key)


@needs_the_job_platform
@pytest.mark.parametrize("subtemplate", SCANNED_SUBTEMPLATES)
def test_the_ci_scan_fails_on_a_key_whose_purpose_holds_false(
    tmp_path: Path, base_answers: dict[str, str], subtemplate: str
) -> None:
    repo = stamp_repo(tmp_path, base_answers, "pando", subtemplate)
    key = generated_key("pando", "false_positive")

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


def _documented_command(repo: Path) -> str:
    """Return the command that the header of `.gitleaks.toml` documents."""
    (command,) = re.findall(
        r"^#\s+(echo .*openssl.*)$", (repo / ".gitleaks.toml").read_text(), re.M
    )
    return command


@pytest.mark.parametrize("subtemplate", SCANNED_SUBTEMPLATES)
def test_the_documented_command_generates_a_key_the_rule_finds(
    tmp_path: Path, base_answers: dict[str, str], subtemplate: str
) -> None:
    repo = stamp_repo(tmp_path, base_answers, "acme", subtemplate)
    key = subprocess.run(
        ["bash", "-c", _documented_command(repo)],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()

    (rule,) = _scan_config(repo)["rules"]
    assert re.fullmatch(rule["regex"], key)


def test_the_hook_lets_the_documented_command_and_a_placeholder_pass(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    repo = stamp_repo(tmp_path, base_answers, "pando")
    content = f"{_documented_command(repo)}\npando_preview_<random>\n"

    assert_no_leak(commit_through_hook(repo, content))


@needs_the_job_platform
def test_the_ci_scan_lets_the_documented_command_and_a_placeholder_pass(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    repo = stamp_repo(tmp_path, base_answers, "pando")
    content = f"{_documented_command(repo)}\npando_preview_<random>\n"

    assert_no_leak(scan_as_ci(repo, content))


def test_the_agent_rules_name_the_format_when_a_prefix_is_answered(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    named = stamp_repo(tmp_path / "named", base_answers, "acme")
    check_file_contents(
        named / "AGENTS.md", ["`acme_<purpose>_<random>`", "`.gitleaks.toml`"]
    )

    unnamed = stamp_repo(tmp_path / "unnamed", base_answers, None)
    check_file_contents(unnamed / "AGENTS.md", unexpect_strs=[".gitleaks.toml"])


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


@pytest.mark.parametrize("subtemplate", SCANNED_SUBTEMPLATES)
def test_the_header_forbids_local_edits_and_promises_no_replacement(
    tmp_path: Path, base_answers: dict[str, str], subtemplate: str
) -> None:
    """Copier merges a local edit into the new render, it replaces nothing."""
    repo = stamp_repo(tmp_path, base_answers, None, subtemplate)

    check_file_contents(
        repo / ".gitleaks.toml",
        ["a repository does not edit this file"],
        ["replaces"],
    )


def test_the_readme_forbids_local_edits_and_promises_no_replacement() -> None:
    readme = (PROJECT_ROOT / "README.md").read_text()
    (row,) = re.findall(r"^\| `\.gitleaks\.toml` \|.*$", readme, re.M)

    assert "a repository does not edit it" in row
    assert "replaces" not in row


@pytest.mark.parametrize(
    "prefix", ["Acme", "acme-corp", "a.*", "1acme", "a'''", "pando\n"]
)
def test_a_prefix_that_is_no_lowercase_name_stops_the_stamp(
    tmp_path: Path, base_answers: dict[str, str], prefix: str
) -> None:
    """The prefix lands inside the rule's regex, and a key is lowercase."""
    with pytest.raises(ValueError, match="agentic_key_prefix"):
        stamp_repo(tmp_path, base_answers, prefix)


@pytest.mark.parametrize("prefix", ["Pando", "|\n  pando"])
@pytest.mark.parametrize("subtemplate", SCANNED_SUBTEMPLATES)
def test_an_update_stops_on_an_invalid_stored_prefix(
    tmp_path: Path, base_answers: dict[str, str], subtemplate: str, prefix: str
) -> None:
    """Someone sets the prefix in the answers before the update that asks for it.
    The update names the answer instead of rendering a scan without the rule.
    """
    template = template_repo(tmp_path)
    with_prefix = (template / "copier.yml").read_text()
    without_prefix = re.sub(
        r"(?m)^agentic_key_prefix\w*:\n(?:  .*\n)+", "", with_prefix
    )
    assert without_prefix != with_prefix, "fixture: copier.yml asks for no prefix"
    release(template, without_prefix, "v1.1.0")
    release(template, with_prefix, "v1.2.0")
    repo = tmp_path / "stamp"
    copier.run_copy(
        src_path=str(template),
        dst_path=repo,
        data={**base_answers, "agentic_subtemplate": subtemplate},
        defaults=True,
        unsafe=True,
        skip_tasks=True,
        vcs_ref="v1.1.0",
    )
    with (repo / ".copier-answers.agentic.yml").open("a") as answers:
        answers.write(f"agentic_key_prefix: {prefix}\n")
    run_git(repo, "init", "-q")
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", "chore: stamp")

    with pytest.raises(ValueError, match="agentic_key_prefix"):
        copier.run_update(
            dst_path=repo,
            answers_file=".copier-answers.agentic.yml",
            defaults=True,
            overwrite=True,
            unsafe=True,
            skip_tasks=True,
            vcs_ref="v1.2.0",
        )
