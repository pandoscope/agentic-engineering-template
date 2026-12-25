"""The stamp declares the answered runner's labels to actionlint (#293)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import yaml

from tests.render_support import render_answers

RED = pytest.mark.xfail(strict=True, raises=AssertionError, reason="red: #293")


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
        pytest.param("windows-latest", [], marks=RED),
        pytest.param("ubuntu-24.04-arm", [], marks=RED),
        # GitHub gives a self-hosted runner these labels, in either case.
        pytest.param("[self-hosted, Linux, X64, my-label]", ["my-label"], marks=RED),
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
