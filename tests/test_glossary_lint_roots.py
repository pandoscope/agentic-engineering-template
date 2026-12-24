"""The glossary lint reaches the terms the stamped agent docs link (#457).

The prune keeps a term that any file links, and the stamped AGENTS.md
and CLAUDE.md link shared terms. The lint counts a term as reachable
only from its roots, so each document is a lint root where the repo has it:
a repository whose README links no shared term passes without an edit
of its own.
"""

from __future__ import annotations

import shlex
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from tests.render_support import render_answers
from tests.test_prune_glossary import _git, _prune
from tests.test_shared_glossary import SHARED_TERMS

OWN_README = "# Snake Farm\n\nThis is [Snake Farm](docs/glossary/snake-farm.md).\n"


def _lint_hook(repo: Path) -> dict[str, str]:
    config = yaml.safe_load((repo / ".pre-commit-config.yaml").read_text())
    hooks = [hook for source in config["repos"] for hook in source["hooks"]]
    return next(hook for hook in hooks if hook["id"] == "disambiguate-lint")


def _pruned_repo_without_shared_links(tmp_path: Path, answers: dict[str, str]) -> Path:
    """A stamped, pruned repo whose own README links only its own term."""
    if shutil.which("uvx") is None:
        pytest.skip("the prune and the lint run disambiguate through uvx")
    repo = tmp_path / "consumer"
    repo.mkdir()
    (repo / "README.md").write_text(OWN_README, encoding="utf-8")
    render_answers(tmp_path, answers, repo.name)
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "chore: stamp")

    pruned = _prune(repo)

    assert pruned.returncode == 0, pruned.stderr
    kept = {path.stem for path in (repo / "docs" / "glossary").glob("*.md")}
    assert kept & SHARED_TERMS, "fixture: the stamped docs keep shared terms"
    assert SHARED_TERMS - kept, "fixture: the README keeps no shared term"
    return repo


def _run_lint_hook(repo: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        shlex.split(_lint_hook(repo)["entry"]),
        cwd=repo,
        capture_output=True,
        text=True,
    )


def test_a_repo_whose_readme_links_no_shared_term_passes_the_lint(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    repo = _pruned_repo_without_shared_links(tmp_path, base_answers)

    result = _run_lint_hook(repo)

    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(
    "roots",
    [
        "--roots README.md",
        "--roots=README.md",
        "--roots README.md --glossary docs/glossary",
        "--glossary docs/glossary",
    ],
)
def test_a_roots_answer_keeps_the_agent_docs_as_lint_roots(
    tmp_path: Path, base_answers: dict[str, str], roots: str
) -> None:
    """The repo's own roots come on top: the stamp brings the links to the
    kept terms, so a repo's answer never has to name the stamped docs."""
    answers = {**base_answers, "agentic_disambiguate_roots": roots}
    repo = _pruned_repo_without_shared_links(tmp_path, answers)

    result = _run_lint_hook(repo)

    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("roots", ["", "--roots README.md --glossary docs/glossary"])
@pytest.mark.parametrize(
    "absent", [("CLAUDE.md",), ("AGENTS.md",), ("AGENTS.md", "CLAUDE.md")]
)
def test_a_repo_without_an_agent_doc_passes_the_lint(
    tmp_path: Path, base_answers: dict[str, str], roots: str, absent: tuple[str, ...]
) -> None:
    """disambiguate fails on a root that does not exist, and no answer
    removes a stamped root, so the hook names only the docs on disk."""
    answers = {**base_answers, "agentic_disambiguate_roots": roots}
    repo = _pruned_repo_without_shared_links(tmp_path, answers)
    for name in absent:
        (repo / name).unlink()
    _git(repo, "commit", "-q", "-a", "-m", "chore: drop an agent doc")
    pruned = _prune(repo)
    assert pruned.returncode == 0, pruned.stderr

    result = _run_lint_hook(repo)

    assert result.returncode == 0, result.stdout + result.stderr


def test_a_missing_root_of_the_repos_own_still_fails_the_lint(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    """Only the stamped docs may be absent: a typo in the answer has to show."""
    answers = {**base_answers, "agentic_disambiguate_roots": "--roots docs/gone.md"}
    repo = _pruned_repo_without_shared_links(tmp_path, answers)

    result = _run_lint_hook(repo)

    assert result.returncode != 0
    assert "docs/gone.md" in result.stdout + result.stderr
