"""Every rendered job takes its runner from AGENTIC_RUNNER, or from the answer.

The variable is #411, the answer `agentic_actions_runner` #172 and #400.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import copier
import pytest
import yaml

from tests.render_support import (
    release,
    render_answers,
    render_the_bare_answer,
    run_git,
    template_repo,
)

SUBTEMPLATES = ["template", "session-memory", "decision-memory", "evidence-memory"]
RUNNERS = [
    pytest.param("own-runner-label", "own-runner-label", id="label"),
    pytest.param("[self-hosted, my-label]", ["self-hosted", "my-label"], id="list"),
    # An apostrophe ends an expression's string literal,
    # and YAML reads a bare `on` or `1` as a bool or an int.
    pytest.param("[it's, on, 1]", ["it's", "on", "1"], id="quoting"),
]
# Workflows that fail a hook for a reason other than their runner.
KNOWN_FINDINGS = {"actionlint": {"preferences-budget.yml"}}  # #497
# The one form of `runs-on:`: a non-empty variable wins, else the answer.
# A string literal of a GitHub expression doubles each quote inside it.
RUNS_ON = re.compile(
    r"\$\{\{ vars\.AGENTIC_RUNNER && fromJSON\(vars\.AGENTIC_RUNNER\)"
    r" \|\| fromJSON\('((?:[^']|'')*)'\) \}\}"
)


def fallback_runners(stamp: Path) -> dict[tuple[str, str], str | list[str]]:
    """The runner of each job of a stamp where AGENTIC_RUNNER is not set.

    Args:
        stamp: root of a rendered project or store.

    Returns:
        The label or the label list, by workflow file name and job name.

    Raises:
        AssertionError: the stamp has no job, or a job does not take its
            runner from the variable first.
    """
    runners = {}
    for path in sorted((stamp / ".github" / "workflows").glob("*.yml")):
        for name, job in yaml.safe_load(path.read_text()).get("jobs", {}).items():
            if "uses" in job:  # a reusable-workflow call has no runner
                continue
            expression = RUNS_ON.fullmatch(str(job.get("runs-on")))
            assert expression, (path.name, name, job.get("runs-on"))
            literal = expression.group(1).replace("''", "'")
            runners[path.name, name] = json.loads(literal)
    assert runners, f"no rendered jobs found in {stamp}"
    return runners


@pytest.mark.parametrize("subtemplate", SUBTEMPLATES)
@pytest.mark.parametrize(("answer", "runner"), RUNNERS)
def test_every_job_reads_the_variable_and_falls_back_to_the_answer(
    tmp_path: Path,
    base_answers: dict[str, str],
    subtemplate: str,
    answer: str,
    runner: str | list[str],
) -> None:
    """A workflow copied verbatim keeps `ubuntu-latest` whatever the
    answer says: gate-rerun.yml did, while its siblings rendered the
    answer. Checking every job of every rendered workflow catches the
    next one.
    """
    answers = {
        **base_answers,
        "agentic_subtemplate": subtemplate,
        "agentic_actions_runner": answer,
    }
    stamp = render_answers(tmp_path, answers, "stamp")

    for job, fallback in fallback_runners(stamp).items():
        assert fallback == runner, job


@pytest.mark.parametrize("subtemplate", SUBTEMPLATES)
@pytest.mark.parametrize(("answer", "runner"), RUNNERS)
def test_an_update_needs_no_change_to_the_stored_answer(
    tmp_path: Path,
    base_answers: dict[str, str],
    subtemplate: str,
    answer: str,
    runner: str | list[str],
) -> None:
    """A repository stamped before the variable keeps its answer as stored,
    and the update moves its workflows to the variable.
    """
    template = template_repo(tmp_path)
    render_the_bare_answer(template)
    release(template, "v1.1.0")
    run_git(template, "checkout", "v1.0.0", "--", ".")
    release(template, "v1.2.0")
    stamp = tmp_path / "stamp"
    stamp.mkdir()
    run_git(stamp, "init", "-q")
    options = {"defaults": True, "unsafe": True, "skip_tasks": True}
    copier.run_copy(
        src_path=str(template),
        dst_path=stamp,
        data={
            **base_answers,
            "agentic_subtemplate": subtemplate,
            "agentic_actions_runner": answer,
        },
        vcs_ref="v1.1.0",
        **options,
    )
    run_git(stamp, "add", "-A")
    run_git(stamp, "commit", "-q", "-m", "chore: stamp")

    copier.run_update(
        dst_path=stamp,
        answers_file=".copier-answers.agentic.yml",
        overwrite=True,
        vcs_ref="v1.2.0",
        **options,
    )

    stored = yaml.safe_load((stamp / ".copier-answers.agentic.yml").read_text())
    assert stored["_commit"] == "v1.2.0"
    assert stored["agentic_actions_runner"] == answer
    for job, fallback in fallback_runners(stamp).items():
        assert fallback == runner, job


@pytest.mark.parametrize("hook", ["actionlint", "yamllint"])
@pytest.mark.parametrize("subtemplate", SUBTEMPLATES)
@pytest.mark.parametrize(("answer", "runner"), RUNNERS)
def test_the_rendered_workflows_pass_the_stamped_lint_hooks(
    tmp_path: Path,
    base_answers: dict[str, str],
    subtemplate: str,
    answer: str,
    runner: str | list[str],
    hook: str,
) -> None:
    """A store gets no hook configuration of its own, so its workflows are
    linted in a project's stamp, in place of the project's workflows.
    """
    answers = {**base_answers, "agentic_actions_runner": answer}
    project = render_answers(tmp_path, answers, "project")
    if subtemplate != "template":
        store_answers = {**answers, "agentic_subtemplate": subtemplate}
        store = render_answers(tmp_path, store_answers, "store")
        shutil.rmtree(project / ".github/workflows")
        shutil.copytree(store / ".github/workflows", project / ".github/workflows")
    run_git(project, "init", "-q")
    run_git(project, "add", "-A")

    workflows = [
        path
        for path in sorted((project / ".github/workflows").glob("*.yml"))
        if path.name not in KNOWN_FINDINGS.get(hook, set())
    ]
    result = subprocess.run(
        ["prek", "run", hook, "--files", *map(str, workflows)],
        cwd=project,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Passed" in result.stdout, "the hook linted no workflow"
