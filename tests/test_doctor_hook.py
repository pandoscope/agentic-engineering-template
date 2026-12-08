"""How a stamped `scripts/doctor.sh` decides that the prek git hook is installed.

Git runs a pre-commit hook from two places: an executable file in the
hooks directory, or, from git 2.54, a `hook.<name>.event = pre-commit`
entry in its config. prek 0.6 writes the config entry on git 2.54 and
later and no file (#354). Git ignores a hook file without the execute
bit (#340). doctor reports the hook as installed exactly when git would
run it, and with `--install` runs `prek install` exactly when it would not.

Every host tool doctor checks except git is stubbed, and prek's stub logs
its arguments, so the assertions are about doctor's verdict and about
whether it called prek, not about the host.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).parent.parent
HOOKED = "✓ prek git hook"
STUBBED_TOOLS = ("npx", "uvx", "gh", "prek")


@pytest.fixture(params=["fresh-render", "this-repo"])
def stamp(request: pytest.FixtureRequest, render_project: Callable[..., Path]) -> Path:
    """A prek-configured stamp in a fresh git repository, with no hook yet.

    This repo stamps itself, so its own doctor is the one a template
    update writes into a stamped repository (#340); the "this-repo"
    variant runs every case against that copy as well.
    """
    dst_path = render_project()
    if request.param == "this-repo":
        for doctor_file in ("scripts/doctor.sh", "scripts/lib/doctor-install.sh"):
            shutil.copy2(PROJECT_ROOT / doctor_file, dst_path / doctor_file)
    subprocess.run(["git", "init", "-q", "-b", "main", str(dst_path)], check=True)
    return dst_path


@pytest.fixture
def host(tmp_path: Path) -> tuple[dict[str, str], Path]:
    """An environment with stubbed host tools and an empty global git config.

    Returns:
        The environment for doctor, and the log prek's stub appends its
        arguments to, one call per line.
    """
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "prek-calls.log"
    log.touch()
    for tool in STUBBED_TOOLS:
        stub = bindir / tool
        stub.write_text(f'#!/bin/sh\necho "{tool} $*" >> "{log}"\nexit 0\n')
        stub.chmod(0o755)
    home = tmp_path / "home"
    home.mkdir()
    env = {
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "HOME": str(home),
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    return env, log


def run_doctor(repo: Path, env: dict[str, str], *args: str) -> str:
    """Run the stamp's doctor in ``repo`` and return its stdout.

    Raises:
        AssertionError: doctor exits non-zero, with its output.
    """
    result = subprocess.run(
        ["bash", "scripts/doctor.sh", *args],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, (
        f"doctor {args} exited {result.returncode} in repo={repo}\n"
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )
    return result.stdout


def prek_installs(log: Path) -> list[str]:
    """The `prek install` calls the stub logged."""
    return [
        line for line in log.read_text().splitlines() if line.startswith("prek install")
    ]


def register_in_config(repo: Path, *config: str) -> None:
    """Register a pre-commit hook the way prek 0.6 does on git 2.54 and later."""
    name = "hook.prek-managed-pre-commit"
    subprocess.run(
        ["git", "config", *config, f"{name}.event", "pre-commit"], cwd=repo, check=True
    )
    subprocess.run(
        [
            "git",
            "config",
            *config,
            f"{name}.command",
            "prek hook-impl --hook-type=pre-commit",
        ],
        cwd=repo,
        check=True,
    )


def write_hook_file(repo: Path, mode: int) -> Path:
    """Write a pre-commit hook file with ``mode`` where git looks for it."""
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text("#!/bin/sh\nexit 0\n")
    hook.chmod(mode)
    return hook


def test_a_hook_registered_in_repository_config_counts(
    stamp: Path, host: tuple[dict[str, str], Path]
) -> None:
    env, _ = host
    register_in_config(stamp, "--local")

    assert HOOKED in run_doctor(stamp, env)


def test_install_leaves_a_hook_registered_in_repository_config_alone(
    stamp: Path, host: tuple[dict[str, str], Path]
) -> None:
    env, log = host
    register_in_config(stamp, "--local")

    output = run_doctor(stamp, env, "--install")

    assert HOOKED in output
    assert "just installed" not in output
    assert prek_installs(log) == []


def test_a_config_entry_for_another_event_does_not_count(
    stamp: Path, host: tuple[dict[str, str], Path]
) -> None:
    env, _ = host
    subprocess.run(
        ["git", "config", "--local", "hook.prek-managed-pre-push.event", "pre-push"],
        cwd=stamp,
        check=True,
    )

    assert HOOKED not in run_doctor(stamp, env)


def test_a_hook_in_the_global_config_does_not_count(
    stamp: Path, host: tuple[dict[str, str], Path]
) -> None:
    """The user's global config proves nothing about this repository's hook."""
    env, _ = host
    subprocess.run(
        ["git", "config", "--global", "hook.elsewhere.event", "pre-commit"],
        cwd=stamp,
        env=env,
        check=True,
    )

    assert HOOKED not in run_doctor(stamp, env)


def test_an_executable_hook_file_counts(
    stamp: Path, host: tuple[dict[str, str], Path]
) -> None:
    env, log = host
    write_hook_file(stamp, 0o755)

    assert HOOKED in run_doctor(stamp, env, "--install")
    assert prek_installs(log) == []


def test_a_hook_file_that_is_not_executable_does_not_count(
    stamp: Path, host: tuple[dict[str, str], Path]
) -> None:
    env, _ = host
    write_hook_file(stamp, 0o644)

    assert HOOKED not in run_doctor(stamp, env)


def test_install_installs_over_a_hook_file_that_is_not_executable(
    stamp: Path, host: tuple[dict[str, str], Path]
) -> None:
    env, log = host
    write_hook_file(stamp, 0o644)

    output = run_doctor(stamp, env, "--install")

    assert f"{HOOKED} (just installed)" in output
    assert prek_installs(log) == ["prek install --install-hooks"]


def test_install_installs_a_missing_hook(
    stamp: Path, host: tuple[dict[str, str], Path]
) -> None:
    env, log = host

    output = run_doctor(stamp, env, "--install")

    assert f"{HOOKED} (just installed)" in output
    assert prek_installs(log) == ["prek install --install-hooks"]
