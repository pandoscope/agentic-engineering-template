"""A decision store's session pull request merges without an approving
review (#446): only the store renders the branch prefix that the
approval job exempts, and the prefix is the one `record.py open`
names its branch with.
"""

from __future__ import annotations

from pathlib import Path

import copier
import pytest
import yaml

from tests.conftest import load_module
from tests.recorder_support import STORE_URL, git, install_fake_gh, make_store

PROJECT_ROOT = Path(__file__).parent.parent


def render(tmp_path: Path, answers: dict[str, str]) -> Path:
    dst_path = tmp_path / answers["agentic_subtemplate"]
    copier.run_copy(
        src_path=str(PROJECT_ROOT),
        dst_path=dst_path,
        data={"agentic_merge_approvers": "actions-user", **answers},
        defaults=True,
        unsafe=True,
        skip_tasks=True,
        # Pin HEAD: with release tags present locally, copier would
        # otherwise render the latest RELEASE instead of this branch.
        vcs_ref="HEAD",
    )
    return dst_path


def approval_env(dst_path: Path) -> dict[str, str]:
    """The environment of the step that runs the approval gate."""
    workflow = yaml.safe_load(
        (dst_path / ".github" / "workflows" / "ci-ok.yml").read_text()
    )
    (step,) = [
        step
        for step in workflow["jobs"]["approval"]["steps"]
        if "check_gate.py approval" in step.get("run", "")
    ]
    return step["env"]


@pytest.mark.xfail(strict=True, reason="red")
def test_a_decision_store_exempts_its_session_branches(tmp_path: Path) -> None:
    dst_path = render(tmp_path, {"agentic_subtemplate": "decision-memory"})
    assert approval_env(dst_path)["APPROVAL_EXEMPT_HEAD_PREFIX"] == "session/"


def test_an_evidence_store_exempts_no_branch(tmp_path: Path) -> None:
    dst_path = render(tmp_path, {"agentic_subtemplate": "evidence-memory"})
    assert "APPROVAL_EXEMPT_HEAD_PREFIX" not in approval_env(dst_path)


def test_a_template_repo_exempts_no_branch(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    dst_path = render(tmp_path, {"agentic_subtemplate": "template", **base_answers})
    assert "APPROVAL_EXEMPT_HEAD_PREFIX" not in approval_env(dst_path)


@pytest.mark.xfail(strict=True, reason="red")
def test_the_exempt_prefix_is_the_one_the_recorder_opens_branches_with(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The prefix and the recorder's branch name are a mirrored pair: a
    rename on one side alone would bring the approval back for every
    session, or exempt a branch no session opened."""
    prefix = approval_env(
        render(tmp_path / "render", {"agentic_subtemplate": "decision-memory"})
    )["APPROVAL_EXEMPT_HEAD_PREFIX"]
    store = make_store(tmp_path, [])
    monkeypatch.setenv("DECISION_MEMORY_URL", STORE_URL)
    install_fake_gh(tmp_path, monkeypatch)
    recorder = load_module(
        f"open_recorder_{tmp_path.name}", store / "tools" / "record.py"
    )
    recorder.main(["open"])
    branch = git(store, "rev-parse", "--abbrev-ref", "HEAD").strip()
    assert branch.startswith(prefix)
