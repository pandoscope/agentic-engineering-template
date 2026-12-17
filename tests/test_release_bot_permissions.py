"""The release bot's token asks for no more than the org grants (#420).

The org's grant reaches the template as the
`agentic_release_bot_permissions` answer. Every workflow that mints the
bot's token names its permissions, and each name and level must fit the
answer: a token asking beyond what the app holds fails at minting, in
every repository the template stamps.
"""

from __future__ import annotations

from pathlib import Path

import copier
import pytest
import yaml

from tests.bot_token_support import excess_requests, token_steps
from tests.conftest import PROJECT_ROOT

ANSWERS_FILE = ".copier-answers.agentic.yml"

# The list a new org.yml starts with: DEFAULT_PERMISSIONS in
# pandoscope's src/pandoscope/org/orgsection.py.
ORG_DEFAULT = {
    "actions": "read",
    "contents": "write",
    "issues": "write",
    "metadata": "read",
    "organization_projects": "write",
    "pull_requests": "write",
    "workflows": "write",
}

PROJECT_ANSWERS = {
    "agentic_project_name": "Snake Farm",
    "agentic_project_description": "A sample Snake farming project.",
    "agentic_project_slug": "snake-farm",
    "agentic_forge": "github",
    "agentic_repo_owner": "actions-user",
    "agentic_merge_approvers": "actions-user",
}

STORE_ANSWERS = {
    "decision-memory": {"agentic_merge_approvers": "actions-user"},
    "evidence-memory": {"agentic_merge_approvers": "actions-user"},
    "session-memory": {},
}

SUBTEMPLATES = ("template", *STORE_ANSWERS)


def _answers(subtemplate: str) -> dict[str, object]:
    if subtemplate == "template":
        return dict(PROJECT_ANSWERS)
    return {"agentic_subtemplate": subtemplate, **STORE_ANSWERS[subtemplate]}


def _render(dst_path: Path, data: dict[str, object]) -> Path:
    copier.run_copy(
        src_path=str(PROJECT_ROOT),
        dst_path=dst_path,
        data=data,
        defaults=True,
        unsafe=True,
        skip_tasks=True,
        # Pin HEAD: with release tags present locally, copier would
        # otherwise render the latest RELEASE instead of this branch.
        vcs_ref="HEAD",
    )
    return dst_path


def _recorded_answer(dst_path: Path) -> dict[str, str]:
    answers = yaml.safe_load((dst_path / ANSWERS_FILE).read_text())
    return answers["agentic_release_bot_permissions"]


def _workflows(dst_path: Path) -> list[Path]:
    workflows = sorted((dst_path / ".github" / "workflows").glob("*.yml"))
    assert workflows, f"no rendered workflows under {dst_path}"
    return workflows


@pytest.fixture(scope="module")
def default_renders(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Each subtemplate rendered without the answer, so with its default."""
    root = tmp_path_factory.mktemp("default-renders")
    return {name: _render(root / name, _answers(name)) for name in SUBTEMPLATES}


@pytest.mark.parametrize("subtemplate", SUBTEMPLATES)
def test_a_render_without_the_answer_records_the_org_default(
    default_renders: dict[str, Path], subtemplate: str
) -> None:
    """pandoscope fills the answer from org.yml; a stamp without it gets
    the list a new org.yml starts with, and the answers file keeps it
    for the next update."""
    assert _recorded_answer(default_renders[subtemplate]) == ORG_DEFAULT


@pytest.mark.parametrize("subtemplate", SUBTEMPLATES)
def test_every_token_step_names_its_permissions(
    default_renders: dict[str, Path], subtemplate: str
) -> None:
    """A step naming no permission gets everything the installation
    holds, so no answer could bound it."""
    steps = [
        step
        for workflow in _workflows(default_renders[subtemplate])
        for step in token_steps(workflow)
    ]
    assert steps, f"the {subtemplate} render mints no token"
    unnamed = [where for where, permissions in steps if not permissions]
    assert unnamed == []


@pytest.mark.parametrize("subtemplate", SUBTEMPLATES)
def test_every_rendered_workflow_fits_the_default_answer(
    default_renders: dict[str, Path], subtemplate: str
) -> None:
    dst_path = default_renders[subtemplate]
    answer = _recorded_answer(dst_path)
    findings = [
        finding
        for workflow in _workflows(dst_path)
        for finding in excess_requests(workflow, answer)
    ]
    assert findings == []


def test_the_repos_own_workflows_fit_the_default_answer() -> None:
    """This repo is not stamped, so its workflows answer to the default:
    the release fan-out mints the same bot's token as every render."""
    workflows = _workflows(PROJECT_ROOT)
    assert any(token_steps(workflow) for workflow in workflows)
    findings = [
        finding
        for workflow in workflows
        for finding in excess_requests(workflow, ORG_DEFAULT)
    ]
    assert findings == []


def test_a_step_naming_no_permission_is_a_finding(tmp_path: Path) -> None:
    workflow = tmp_path / "bare.yml"
    workflow.write_text(
        yaml.safe_dump(
            {
                "jobs": {
                    "mint": {
                        "steps": [
                            {
                                "name": "Mint",
                                "uses": "actions/create-github-app-token@abc # v2",
                                "with": {"app-id": "x", "private-key": "y"},
                            }
                        ]
                    }
                }
            }
        )
    )
    assert excess_requests(workflow, ORG_DEFAULT) == [
        "bare.yml (job mint, step 'Mint') names no permission-* input"
    ]


def test_a_permission_missing_from_the_answer_names_the_workflow(
    tmp_path: Path,
) -> None:
    """An org whose bot holds no project permission: the board workflow
    asks for one, and the finding names it."""
    answer = {k: v for k, v in ORG_DEFAULT.items() if k != "organization_projects"}
    dst_path = _render(
        tmp_path / "no-projects",
        {**PROJECT_ANSWERS, "agentic_release_bot_permissions": answer},
    )
    assert _recorded_answer(dst_path) == answer

    findings = excess_requests(
        dst_path / ".github" / "workflows" / "add-to-project.yml", answer
    )
    assert findings == [
        "add-to-project.yml (job add, step 'Mint release-bot installation token')"
        " asks organization_projects: write, the answer has no organization_projects"
    ]


def test_a_level_above_the_answer_names_both_levels(tmp_path: Path) -> None:
    """An org whose bot only reads pull requests: the merge bot asks to
    write them, and the finding names both levels."""
    answer = {**ORG_DEFAULT, "pull_requests": "read"}
    dst_path = _render(
        tmp_path / "read-prs",
        {**PROJECT_ANSWERS, "agentic_release_bot_permissions": answer},
    )
    assert _recorded_answer(dst_path) == answer

    findings = excess_requests(
        dst_path / ".github" / "workflows" / "bot-merge.yml", answer
    )
    assert findings == [
        "bot-merge.yml (job merge, step 'Mint release-bot installation token')"
        " asks pull_requests: write, the answer grants pull_requests: read"
    ]
