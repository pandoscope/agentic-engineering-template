"""The stamped check that a repository defines no term the template owns (#427).

A glossary article exists once, in `template/docs/glossary/`. A stamped
repo may carry the template's file for a term, unchanged, and may drop
it; it may not carry a text of its own, under the term's file name or
under another one.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from tests.test_shared_glossary import SHARED_TERMS, SOURCE_DIR

SCRIPT = "scripts/check_shared_glossary.py"
MANIFEST = "scripts/shared-glossary.json"


def _check(repo: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, SCRIPT], cwd=repo, capture_output=True, text=True
    )


def test_a_fresh_stamp_passes(render_project) -> None:
    result = _check(render_project())

    assert result.returncode == 0, result.stderr


def test_the_manifest_names_every_shared_term(render_project) -> None:
    repo = render_project()

    terms = json.loads((repo / MANIFEST).read_text())["terms"]

    assert set(terms) == set(SHARED_TERMS)
    assert terms["agent-session"]["name"] == "Agent session"


def test_a_repo_that_pruned_every_shared_term_passes(render_project) -> None:
    repo = render_project()
    for term in SHARED_TERMS:
        (repo / "docs" / "glossary" / f"{term}.md").unlink()

    result = _check(repo)

    assert result.returncode == 0, result.stderr


def test_a_repo_without_a_glossary_passes(render_project) -> None:
    repo = render_project()
    shutil.rmtree(repo / "docs" / "glossary")

    result = _check(repo)

    assert result.returncode == 0, result.stderr


def test_a_term_only_the_repo_has_passes(render_project) -> None:
    repo = render_project()
    (repo / "docs" / "glossary" / "grilling-session.md").write_text(
        "## Grilling session\n\nOne [grilling](grilling.md), start to end.\n"
    )

    result = _check(repo)

    assert result.returncode == 0, result.stderr


def test_an_own_text_for_an_owned_term_fails_and_names_the_term(
    render_project,
) -> None:
    repo = render_project()
    (repo / "docs" / "glossary" / "org.md").write_text("## Org\n\nOur own text.\n")

    result = _check(repo)

    assert result.returncode == 1
    assert "docs/glossary/org.md" in result.stderr
    assert "template/docs/glossary/org.md" in result.stderr
    assert "docs/glossary/pando.md" not in result.stderr


@pytest.mark.parametrize(
    ("file_name", "heading"),
    [
        ("session.md", "## Agent session"),
        ("session.md", "## agent-session"),
        ("session.md", "# Our terms\n\n## Agent session"),
        ("session.md", "#no heading\n\n##  Agent session  "),
        ("Agent-Session.md", "## Our session"),
        ("agent_session.md", "## Our session"),
        ("nested/session.md", "## Agent Session"),
    ],
)
def test_an_owned_term_under_another_file_name_fails(
    render_project, file_name: str, heading: str
) -> None:
    repo = render_project()
    (repo / "docs" / "glossary" / "agent-session.md").unlink()
    own = repo / "docs" / "glossary" / file_name
    own.parent.mkdir(exist_ok=True)
    own.write_text(f"{heading}\n\nOur own text.\n")

    result = _check(repo)

    assert result.returncode == 1
    assert f"docs/glossary/{file_name}" in result.stderr
    assert "agent-session" in result.stderr


def test_the_first_h2_alone_names_a_term(render_project) -> None:
    repo = render_project()
    (repo / "docs" / "glossary" / "our-session.md").write_text(
        "# Agent session\n\n## Our session\n\nOur own text.\n\n## Agent session\n"
    )

    result = _check(repo)

    assert result.returncode == 0, result.stderr


def test_a_missing_manifest_fails(render_project) -> None:
    repo = render_project()
    (repo / MANIFEST).unlink()

    result = _check(repo)

    assert result.returncode != 0
    assert "shared-glossary.json" in result.stderr


def test_the_commit_hook_runs_the_check(render_project) -> None:
    config = yaml.safe_load((render_project() / ".pre-commit-config.yaml").read_text())
    (hook,) = [
        hook
        for repo in config["repos"]
        for hook in repo["hooks"]
        if hook["id"] == "shared-glossary"
    ]

    assert hook["entry"] == f"python3 {SCRIPT}"
    assert hook["pass_filenames"] is False


@pytest.mark.parametrize("precommit", ["prek", "none"])
def test_the_lint_workflow_runs_the_check_with_and_without_prek(
    render_project, precommit: str
) -> None:
    repo = render_project(agentic_precommit=precommit)
    workflow = yaml.safe_load((repo / ".github" / "workflows" / "lint.yml").read_text())

    runs = [step.get("run", "") for step in workflow["jobs"]["template-drift"]["steps"]]

    assert f"python3 {SCRIPT}" in [run.strip() for run in runs]


def test_the_templates_own_root_passes_and_runs_the_hook() -> None:
    root = SOURCE_DIR.parents[2]
    config = yaml.safe_load((root / ".pre-commit-config.yaml").read_text())
    hooks = [hook["id"] for repo in config["repos"] for hook in repo["hooks"]]

    result = _check(root)

    assert result.returncode == 0, result.stderr
    assert "shared-glossary" in hooks
