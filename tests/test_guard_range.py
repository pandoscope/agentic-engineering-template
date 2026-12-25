"""The store guards judge a pull request's own commits, and no others.

Each test runs a guard step of a rendered store workflow in a checkout
of the merge ref, as the runner does. The branch is behind `main`, and
the event's `base.sha` is the commit the branch started from.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from tests.recorder_support import VALIDATOR, git, rule
from tests.render_support import render_answers

PREFERENCE_GUARD = ("preferences-guard.yml", "preferences_guard.py")
RECORD_GUARD = ("guards.yml", "guards.py")

OLD_RULE = rule("prefer-small", "Prefer the small change.")
REWRITTEN_RULE = rule("prefer-small", "Prefer the smallest change that works.")


def _commit(store: Path, subject: str) -> str:
    git(store, "add", "-A")
    git(store, "commit", "--quiet", "--allow-empty", "-m", subject)
    return git(store, "rev-parse", "HEAD").strip()


def _write_rules(store: Path, *rules: dict) -> None:
    data = {"rules": list(rules)}
    (store / "preferences.json").write_text(VALIDATOR.serialize_preferences(data))
    (store / "preferences.txt").write_text(VALIDATOR.render_preferences(data))


def _add_record(store: Path, record_id: str) -> None:
    """Commit a decision record that only its file name describes."""
    decisions = store / "decisions"
    decisions.mkdir(exist_ok=True)
    (decisions / f"{record_id}.json").write_text(json.dumps({"id": record_id}))
    _commit(store, f"decision(factory): {record_id} — a")


@pytest.fixture
def store(tmp_path: Path) -> Path:
    """A rendered store on `branch`, which starts at the tip of `main`."""
    path = render_answers(
        tmp_path,
        {
            "agentic_subtemplate": "decision-memory",
            "agentic_merge_approvers": "actions-user",
        },
        "decision-memory",
    )
    git(path, "init", "--quiet", "-b", "main")
    git(path, "config", "user.email", "store@example.com")
    git(path, "config", "user.name", "Store Test")
    _write_rules(path, OLD_RULE)
    _commit(path, "chore: seed store")
    git(path, "checkout", "--quiet", "-b", "branch")
    return path


def _check_out_merge_ref(store: Path) -> str:
    """Check out the merge of `branch` into `main`; return the event's base.sha."""
    base_sha = git(store, "merge-base", "main", "branch").strip()
    git(store, "checkout", "--quiet", "--detach", "main")
    git(store, "merge", "--quiet", "--no-ff", "-m", "Merge branch into main", "branch")
    return base_sha


def _run_guard_step(
    store: Path, guard: tuple[str, str], base_sha: str
) -> subprocess.CompletedProcess[str]:
    """Run the workflow step that calls the guard, on an unlabelled pull request.

    `guard` is the workflow's file name and the script its step calls.
    An expression this event does not define raises a KeyError.
    """
    workflow_name, script = guard
    event = {
        "github.event.pull_request.base.sha": base_sha,
        "github.event.pull_request.body": "",
        "join(github.event.pull_request.labels.*.name, ',')": "",
    }

    def expand(text: str) -> str:
        return re.sub(r"\$\{\{ (.*?) \}\}", lambda match: event[match[1]], text)

    workflow = yaml.safe_load(
        (store / ".github" / "workflows" / workflow_name).read_text()
    )
    (job,) = workflow["jobs"].values()
    (step,) = [step for step in job["steps"] if script in step.get("run", "")]
    step_env = {name: expand(value) for name, value in step.get("env", {}).items()}
    return subprocess.run(
        ["bash", "-e", "-c", expand(step["run"])],
        cwd=store,
        env={**os.environ, "RUNNER_TEMP": str(store.parent), **step_env},
        capture_output=True,
        text=True,
        check=False,
    )


def _run_script(
    store: Path, script: str, *args: str
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, script, *args],
        cwd=store,
        capture_output=True,
        text=True,
        check=False,
    )


def test_an_unlabelled_rewrite_on_the_branch_fails(store: Path) -> None:
    _write_rules(store, REWRITTEN_RULE)
    sha = _commit(store, "pref-compact: 1 rule -> 1")
    git(store, "checkout", "--quiet", "main")
    _commit(store, "chore: main moves on")

    result = _run_guard_step(store, PREFERENCE_GUARD, _check_out_merge_ref(store))

    assert result.returncode == 1, result.stdout + result.stderr
    assert "without the 'preferences-carve-out' label" in result.stdout
    assert f"{sha[:9]}: rewrites existing preference rules" in result.stdout


def test_a_foreign_commit_subject_on_the_branch_fails(store: Path) -> None:
    sha = _commit(store, "docs: a type the store does not use")
    git(store, "checkout", "--quiet", "main")
    _commit(store, "chore: main moves on")

    result = _run_guard_step(store, RECORD_GUARD, _check_out_merge_ref(store))

    assert result.returncode == 1, result.stdout + result.stderr
    assert f"GUARD FAIL: {sha[:9]}: " in result.stdout


@pytest.mark.parametrize(
    "script",
    [".github/store/preferences_guard.py", ".github/guards/guards.py"],
)
def test_base_sets_the_range_of_a_local_run(store: Path, script: str) -> None:
    """On the branch itself, `--base` picks the commits both guards judge."""
    _write_rules(store, REWRITTEN_RULE)
    rewrite = _commit(store, "docs: rewrite a rule")
    _commit(store, "chore: nothing to judge")

    judged = _run_script(store, script, "--base", "main")
    left_out = _run_script(store, script, "--base", rewrite)

    assert judged.returncode == 1, judged.stdout + judged.stderr
    assert rewrite[:9] in judged.stdout
    assert left_out.returncode == 0, left_out.stdout + left_out.stderr


def test_a_rewrite_on_main_needs_no_label_on_the_branch(store: Path) -> None:
    _commit(store, "chore: touches no preference")
    git(store, "checkout", "--quiet", "main")
    _write_rules(store, REWRITTEN_RULE)
    _commit(store, "pref-compact: 1 rule -> 1")

    result = _run_guard_step(store, PREFERENCE_GUARD, _check_out_merge_ref(store))

    assert result.returncode == 0, result.stdout + result.stderr
    assert "rewrites existing preference rules" not in result.stdout


def test_without_base_a_head_that_is_no_merge_fails(store: Path) -> None:
    """The first parent of a plain commit would leave out the branch's others."""
    sha = _commit(store, "chore: one commit")

    result = _run_script(store, ".github/store/preferences_guard.py")

    assert result.returncode == 1, result.stdout + result.stderr
    assert f"HEAD ({sha[:9]}) has 1 parent(s)" in result.stderr
    assert "--base <sha>" in result.stderr


def test_a_commit_on_main_is_not_linted_for_the_branch(store: Path) -> None:
    _commit(store, "chore: a type the store uses")
    git(store, "checkout", "--quiet", "main")
    _commit(store, "docs: a type the store does not use")

    result = _run_guard_step(store, RECORD_GUARD, _check_out_merge_ref(store))

    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.xfail(strict=True)
def test_a_record_on_main_is_not_late_for_the_branch_pass(store: Path) -> None:
    _add_record(store, "20261201T100000Z-on-branch")
    _commit(store, "pref-extract: 1 record")
    git(store, "checkout", "--quiet", "main")
    _add_record(store, "20261202T100000Z-on-main")

    result = _run_guard_step(store, PREFERENCE_GUARD, _check_out_merge_ref(store))

    assert result.returncode == 0, result.stdout + result.stderr
    assert "closes this PR's 1 added record(s)" in result.stdout


@pytest.mark.xfail(strict=True)
def test_a_record_after_the_branch_pass_is_late(store: Path) -> None:
    _add_record(store, "20261201T100000Z-on-branch")
    _commit(store, "pref-extract: 1 record")
    _add_record(store, "20261203T100000Z-late")
    git(store, "checkout", "--quiet", "main")
    _add_record(store, "20261202T100000Z-on-main")

    result = _run_guard_step(store, PREFERENCE_GUARD, _check_out_merge_ref(store))

    assert result.returncode == 1, result.stdout + result.stderr
    assert "GUARD FAIL: 1 record(s) were added after" in result.stdout
    assert "20261203T100000Z-late —" in result.stdout
