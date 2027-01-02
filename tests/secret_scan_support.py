"""Runs a stamped repository's own secret scan, by hook and by CI job (#513).

No key stands in a file of this repository: every test generates the key it
needs when it runs.
"""

from __future__ import annotations

import os
import platform
import secrets
import subprocess
from pathlib import Path

import pytest
import yaml

from tests.render_support import GIT, render_answers, run_git

SCAN_STEP = "gitleaks finds no credential in any PR commit"
# The subtemplates whose ci-ok.yml runs gitleaks.
SCANNED_SUBTEMPLATES = ("template", "decision-memory", "evidence-memory")

# The job's step downloads the Linux binary, so only such a host can run it.
needs_the_job_platform = pytest.mark.skipif(
    (platform.system(), platform.machine()) != ("Linux", "x86_64"),
    reason="the leaks job downloads gitleaks for linux x64",
)


def generated_key(prefix: str, purpose: str = "preview") -> str:
    """Return a fresh key `<prefix>_<purpose>_<64 lowercase hex digits>`."""
    return f"{prefix}_{purpose}_{secrets.token_hex(32)}"


def stamp_repo(
    tmp_path: Path,
    base_answers: dict[str, str],
    prefix: str | None,
    subtemplate: str = "template",
) -> Path:
    """Stamp a repository and commit the stamp on top of an empty commit.

    Args:
        tmp_path: directory the repository is made in.
        base_answers: the answers of the `base_answers` fixture.
        prefix: the `agentic_key_prefix` answer; None leaves it unanswered.
        subtemplate: one of SCANNED_SUBTEMPLATES.

    Returns:
        The repository's path.

    Raises:
        subprocess.CalledProcessError: a git command failed.
    """
    answers = {"agentic_subtemplate": subtemplate}
    if subtemplate == "template":
        answers |= base_answers
    else:
        answers["agentic_merge_approvers"] = base_answers["agentic_merge_approvers"]
    if prefix is not None:
        answers["agentic_key_prefix"] = prefix
    repo = render_answers(tmp_path, answers, "stamp")
    run_git(repo, "init", "-q", "-b", "claude/1-scan")
    run_git(repo, "commit", "-q", "--allow-empty", "-m", "chore: start")
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", "chore: stamp")
    return repo


def commit_through_hook(repo: Path, content: str) -> subprocess.CompletedProcess[str]:
    """Commit `content` with the stamped gitleaks hook installed.

    The other hooks of the stamp are skipped: they judge other things.

    Args:
        repo: a repository of `stamp_repo`.
        content: text of the file the commit adds.

    Returns:
        The finished `git commit`, non-zero when the hook refused it.
    """
    config = yaml.safe_load((repo / ".pre-commit-config.yaml").read_text())
    hooks = [hook["id"] for source in config["repos"] for hook in source["hooks"]]
    assert "gitleaks" in hooks
    skipped = ",".join(hook for hook in hooks if hook != "gitleaks")
    subprocess.run(["prek", "install"], cwd=repo, check=True, capture_output=True)
    (repo / "notes.txt").write_text(content)
    run_git(repo, "add", "notes.txt")
    return subprocess.run(
        [*GIT, "commit", "-m", "docs: notes"],
        cwd=repo,
        env={**os.environ, "SKIP": skipped},
        capture_output=True,
        text=True,
    )


def scan_as_ci(repo: Path, content: str) -> subprocess.CompletedProcess[str]:
    """Commit `content` and run the stamped `leaks` job's gitleaks step.

    The step runs as the workflow holds it, over every commit after the
    repository's first, so the stamp's own files are scanned too.

    Args:
        repo: a repository of `stamp_repo`.
        content: text of the file the commit adds.

    Returns:
        The finished step, non-zero when the scan found something.
    """
    (repo / "notes.txt").write_text(content)
    run_git(repo, "add", "notes.txt")
    run_git(repo, "commit", "-q", "-m", "docs: notes")
    workflow = yaml.safe_load((repo / ".github/workflows/ci-ok.yml").read_text())
    steps = workflow["jobs"]["leaks"]["steps"]
    (script,) = [step["run"] for step in steps if step.get("name") == SCAN_STEP]
    first = subprocess.run(
        ["git", "rev-list", "--max-parents=0", "HEAD"],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return subprocess.run(
        # GitHub runs a step without a `shell` key this way.
        ["bash", "-e", "-c", script],
        cwd=repo,
        env={**os.environ, "BASE_SHA": first, "HEAD_SHA": "HEAD"},
        capture_output=True,
        text=True,
    )


def assert_one_leak(result: subprocess.CompletedProcess[str], key: str) -> None:
    """Fail unless the scan ended on exactly one finding and kept `key` hidden."""
    output = result.stdout + result.stderr
    assert key not in output, "the report shows the key"
    assert result.returncode == 1, output
    assert "leaks found: 1" in output, output


def assert_no_leak(result: subprocess.CompletedProcess[str]) -> None:
    """Fail unless the scan passed."""
    assert result.returncode == 0, result.stdout + result.stderr
