"""The config stamp's reconcilers, run against a stubbed gh.

The reconcilers are bash, so their suites are bats, under
`tests/reconcilers/` with the stub they share. Each suite runs here
against a config stamp rendered from this branch, so what is tested is
what a config repository receives, not the template source.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import copier
import pytest

from tests.conftest import PROJECT_ROOT

SUITES = sorted((PROJECT_ROOT / "tests" / "reconcilers").glob("*.bats"))

# The reconcilers use associative arrays, which need bash 4; macOS
# ships bash 3.2 as `bash` unless a newer one comes first on PATH.
REQUIRED_TOOLS = ("bats", "jq")


def _host_lacks() -> str | None:
    """Name what the host lacks to run the suites, or None."""
    missing = [tool for tool in REQUIRED_TOOLS if shutil.which(tool) is None]
    if missing:
        return f"the reconciler suites need host tools on PATH: {missing}"
    major = subprocess.run(
        ["bash", "-c", "echo ${BASH_VERSINFO[0]}"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if int(major) < 4:
        return f"the reconcilers need bash 4 or later; `bash` on PATH is {major}"
    return None


@pytest.fixture(scope="module")
def config_stamp(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Render one config stamp for every suite to run against."""
    dst_path = tmp_path_factory.mktemp("config") / "meta"
    copier.run_copy(
        src_path=str(PROJECT_ROOT),
        dst_path=dst_path,
        data={
            "agentic_project_name": "Meta",
            "agentic_project_description": "The org's config repository.",
            "agentic_project_slug": "meta",
            "agentic_project_kind": "config",
            "agentic_repo_owner": "acme",
            "agentic_merge_approvers": "actions-user",
        },
        defaults=True,
        unsafe=True,
        skip_tasks=True,
        vcs_ref="HEAD",
    )
    return dst_path


def test_every_suite_is_found() -> None:
    """A moved directory must not turn the suites into zero tests."""
    assert SUITES


@pytest.mark.parametrize("suite", SUITES, ids=[suite.stem for suite in SUITES])
def test_the_reconciler_suite_passes(suite: Path, config_stamp: Path) -> None:
    lacks = _host_lacks()
    if lacks:
        pytest.skip(lacks)

    result = subprocess.run(
        ["bats", str(suite)],
        env={**os.environ, "RECONCILER_ROOT": str(config_stamp)},
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stdout + result.stderr
