"""The stamp declares the answered runner's labels to actionlint (#293)."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import copier
import pytest
import yaml

from tests.conftest import load_module
from tests.render_support import PROJECT_ROOT, render_answers, run_git, template_repo


def _stamp(tmp_path: Path, base_answers: dict[str, str], runner: str) -> Path:
    answers = {**base_answers, "agentic_actions_runner": runner}
    return render_answers(tmp_path, answers, "stamp")


def _run_actionlint_hook(stamp: Path) -> subprocess.CompletedProcess[str]:
    """Run the stamp's own actionlint hook over every workflow it holds."""
    subprocess.run(["git", "init", "-q"], cwd=stamp, check=True)
    subprocess.run(["git", "add", "-A"], cwd=stamp, check=True)
    return subprocess.run(
        ["prek", "run", "actionlint", "--all-files"],
        cwd=stamp,
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize(
    ("runner", "labels"),
    [
        ("ubuntu-latest", []),
        ("self-hosted", []),
        ("my-label", ["my-label"]),
        ("[self-hosted, my-label]", ["my-label"]),
        ("windows-latest", []),
        ("ubuntu-24.04-arm", []),
        # GitHub gives a self-hosted runner these labels, in either case.
        ("[self-hosted, Linux, X64, my-label]", ["my-label"]),
        # A quoted null is a label like any other string.
        ('[self-hosted, "null"]', ["null"]),
    ],
)
def test_the_label_list_follows_the_answered_runner(
    tmp_path: Path,
    base_answers: dict[str, str],
    runner: str,
    labels: list[str],
) -> None:
    config_path = _stamp(tmp_path, base_answers, runner) / ".github/actionlint.yaml"

    assert config_path.is_file(), "the stamp holds no actionlint config"
    config = yaml.safe_load(config_path.read_text())
    assert config == {"self-hosted-runner": {"labels": labels}}


@pytest.mark.parametrize(
    "runner",
    [
        "ubuntu-latest",
        "self-hosted",
        "my-label",
        "[self-hosted, my-label]",
    ],
)
def test_a_fresh_stamp_passes_the_actionlint_hook(
    tmp_path: Path,
    base_answers: dict[str, str],
    runner: str,
) -> None:
    result = _run_actionlint_hook(_stamp(tmp_path, base_answers, runner))

    assert result.returncode == 0, result.stdout + result.stderr


def test_the_hook_knows_every_label_the_list_leaves_out(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """The extension copies actionlint's label lists, so a bump of the hook's rev
    can outdate them. One job per label, so that no two labels conflict.
    """
    extension = load_module("agentic_ext", PROJECT_ROOT / "extensions" / "agentic.py")
    stamp = _stamp(tmp_path, base_answers, "ubuntu-latest")
    jobs = {
        f"job{index}": {"runs-on": label, "steps": [{"run": "true"}]}
        for index, label in enumerate(sorted(extension.ACTIONLINT_KNOWN_LABELS))
    }
    workflow = stamp / ".github/workflows/every-label.yml"
    workflow.write_text(yaml.safe_dump({"on": "push", "jobs": jobs}))

    result = _run_actionlint_hook(stamp)

    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(
    "runner",
    [
        "",
        "[]",
        "{group: own-runners}",
        "[self-hosted, [my-label]]",
        # The spellings of a YAML null, which names no label in a `runs-on:`.
        "~",
        "null",
        "Null",
        "NULL",
        "[self-hosted, ~]",
        "[self-hosted, null]",
    ],
)
def test_an_answer_that_names_no_label_fails_the_stamp(
    tmp_path: Path,
    base_answers: dict[str, str],
    runner: str,
) -> None:
    with pytest.raises(ValueError, match=re.escape(repr(runner))):
        _stamp(tmp_path, base_answers, runner)


@pytest.mark.parametrize(
    "store",
    ["session-memory", "decision-memory", "evidence-memory"],
)
def test_an_answer_that_names_no_label_fails_a_store_stamp(
    tmp_path: Path,
    base_answers: dict[str, str],
    store: str,
) -> None:
    answers = {**base_answers, "agentic_subtemplate": store}

    with pytest.raises(ValueError, match=re.escape(repr("[]"))):
        _stamp(tmp_path, answers, "[]")


def _release(template: Path, copier_yml: str, tag: str) -> None:
    (template / "copier.yml").write_text(copier_yml)
    run_git(template, "commit", "-q", "-am", f"chore: release {tag}")
    run_git(template, "tag", tag)


def test_a_store_update_stops_on_a_stored_answer_without_a_label(
    tmp_path: Path,
) -> None:
    """A store stamped before the check holds an answer the check refuses.
    The update stops on it instead of rendering another runner in its place.
    """
    template = template_repo(tmp_path)
    with_check = (template / "copier.yml").read_text()
    without_check = re.sub(
        r"(?m)^agentic_actionlint_labels:\n(?:  .*\n)+", "", with_check
    )
    assert without_check != with_check, "fixture: copier.yml holds no check"
    _release(template, without_check, "v1.1.0")
    _release(template, with_check, "v1.2.0")
    store = tmp_path / "store"
    store.mkdir()
    run_git(store, "init", "-q")
    copier.run_copy(
        src_path=str(template),
        dst_path=store,
        data={
            "agentic_subtemplate": "session-memory",
            "agentic_actions_runner": "[]",
        },
        defaults=True,
        unsafe=True,
        skip_tasks=True,
        vcs_ref="v1.1.0",
    )
    run_git(store, "add", "-A")
    run_git(store, "commit", "-q", "-m", "chore: stamp")

    with pytest.raises(ValueError, match=re.escape(repr("[]"))):
        copier.run_update(
            dst_path=store,
            answers_file=".copier-answers.agentic.yml",
            defaults=True,
            overwrite=True,
            unsafe=True,
            skip_tasks=True,
            vcs_ref="v1.2.0",
        )
