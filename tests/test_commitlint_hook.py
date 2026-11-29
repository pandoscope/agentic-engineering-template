"""The stamped commitlint commit-msg hook, installed from scratch (#344).

The hook's `rev` fixes the `@commitlint/cli` it runs; the preset in
`additional_dependencies` is installed by npm on the hook environment's
first install. An unversioned preset resolves to the latest release, and a
preset one major ahead of the cli enables rules the cli lacks
(measured: config-conventional 21.3.0 under cli 20.5.3 crashed every
commit with `Found rules without implementation: header-breaking-change`).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import yaml

from tests.render_support import render_answers

PRESET = "@commitlint/config-conventional"
HOST_TOOLS = ("git", "npm", "prek")


def _commitlint_hook(config: Path) -> dict:
    stamped = yaml.safe_load(config.read_text())
    return next(
        hook
        for repo in stamped["repos"]
        for hook in repo.get("hooks", [])
        if hook.get("id") == "commitlint"
    )


def test_commitlint_preset_names_a_version(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """The preset in `additional_dependencies` carries a version, so a
    fresh install cannot drift past the major the hook's cli implements."""
    dst_path = render_answers(tmp_path, base_answers, "commitlint-pin")

    hook = _commitlint_hook(dst_path / ".pre-commit-config.yaml")
    presets = [dep for dep in hook["additional_dependencies"] if dep.startswith(PRESET)]

    assert presets, f"no {PRESET} in {hook['additional_dependencies']}"
    for dep in presets:
        assert re.fullmatch(rf"{re.escape(PRESET)}@\d+(\.\d+){{0,2}}", dep), (
            f"{PRESET} must name a version, got {dep!r}"
        )


def test_commit_passes_commitlint_with_a_freshly_installed_hook_environment(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """`git commit -m "test: x"` in a stamped repo passes the commitlint
    hook when the hook environment is installed from nothing.

    An empty `PREK_HOME` stands in for `prek clean`: npm resolves the
    preset afresh, as in a newly started session. Needs the network.
    """
    missing = [tool for tool in HOST_TOOLS if shutil.which(tool) is None]
    assert not missing, f"commitlint hook test needs host tools on PATH: {missing}"

    dst_path = render_answers(tmp_path, base_answers, "commitlint-fresh")
    env = {**os.environ, "PREK_HOME": str(tmp_path / "prek-home")}

    def run(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            args, cwd=dst_path, env=env, capture_output=True, text=True, check=False
        )

    for args in (
        ("git", "init", "-q", "-b", "main"),
        ("git", "add", "-A"),
        ("prek", "install", "--hook-type", "commit-msg"),
        ("prek", "install-hooks"),
    ):
        step = run(*args)
        assert step.returncode == 0, f"{args} failed:\n{step.stdout}\n{step.stderr}"

    commit = run("git", "commit", "-q", "-m", "test: x")

    assert commit.returncode == 0, (
        f"commit failed:\nstdout:\n{commit.stdout}\nstderr:\n{commit.stderr}"
    )
