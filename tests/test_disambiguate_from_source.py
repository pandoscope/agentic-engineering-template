"""The repository that builds disambiguate runs it from its own checkout (#357).

Every other stamp runs the released tool, `uvx disambiguate==<pin>`. In
pandoscope/disambiguate that makes a new drift rule impossible to merge:
the branch's code writes the rule's findings into `.drift-baseline.json`,
and the pinned release, which does not know the rule, reports each
entry as stale. There the hooks, the docs commands, the drift seed and
the prune run the checked-out code instead.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import yaml

from extensions.agentic import drop_absent_stamped_roots
from tests.render_support import PROJECT_ROOT, check_file_contents, render_answers
from tests.test_prune_glossary import _git, _pin

SOURCE = "uv run disambiguate"
# The roots answer the tests give, and what the lint makes of it (#457).
ROOTS = "docs/glossary/ --roots docs/conventions.md"
LINT_ROOTS = "docs/glossary/ --roots AGENTS.md CLAUDE.md docs/conventions.md"
# The lint entry's prefix, which leaves out a stamped root the repo lacks.
DROP_ABSENT = drop_absent_stamped_roots()
HOOKS = ("disambiguate-lint", "disambiguate-drift")


def _hook_entries(dst_path: Path) -> dict[str, str]:
    config = yaml.safe_load((dst_path / ".pre-commit-config.yaml").read_text())
    return {
        hook["id"]: hook["entry"]
        for repo in config["repos"]
        for hook in repo.get("hooks", [])
        if hook["id"] in HOOKS
    }


def test_the_switch_is_template_managed_and_follows_the_slug() -> None:
    """No stamp is asked; copier recomputes it on every update, like the pin."""
    question = yaml.safe_load((PROJECT_ROOT / "copier.yml").read_text())[
        "agentic_disambiguate_from_source"
    ]
    assert question["when"] is False
    assert question["type"] == "bool"
    assert "agentic_project_slug == 'disambiguate'" in str(question["default"])


def test_the_disambiguate_stamp_runs_both_hooks_from_source(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    answers = {**base_answers, "agentic_project_slug": "disambiguate"}
    dst_path = render_answers(tmp_path, answers, "disambiguate")

    assert _hook_entries(dst_path) == {
        "disambiguate-lint": f"{DROP_ABSENT} {SOURCE} --lint --roots README.md AGENTS.md CLAUDE.md",
        "disambiguate-drift": f"{SOURCE} --drift",
    }
    check_file_contents(
        dst_path / ".pre-commit-config.yaml", unexpect_strs=["uvx disambiguate=="]
    )
    check_file_contents(
        dst_path / ".copier-answers.agentic.yml",
        ["agentic_project_slug: disambiguate"],
        unexpect_strs=["agentic_disambiguate_from_source"],
    )


def test_the_disambiguate_stamp_keeps_the_roots_answer(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    answers = {
        **base_answers,
        "agentic_project_slug": "disambiguate",
        "agentic_disambiguate_roots": ROOTS,
    }
    dst_path = render_answers(tmp_path, answers, "disambiguate-roots")

    assert _hook_entries(dst_path) == {
        "disambiguate-lint": f"{DROP_ABSENT} {SOURCE} --lint {LINT_ROOTS}",
        "disambiguate-drift": f"{SOURCE} --drift {ROOTS}",
    }


def test_the_disambiguate_stamp_documents_what_its_hooks_run(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    answers = {**base_answers, "agentic_project_slug": "disambiguate"}
    dst_path = render_answers(tmp_path, answers, "disambiguate-docs")

    check_file_contents(
        dst_path / "AGENTS.md",
        [
            f"{SOURCE} <term>",
            f"{SOURCE} --from <ticket-file>",
            f"{SOURCE} --from -",
            f"{SOURCE} --drift --write-baseline",
        ],
        unexpect_strs=["uvx disambiguate"],
    )


def test_the_disambiguate_stamp_points_its_scripts_at_the_source(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    answers = {**base_answers, "agentic_project_slug": "disambiguate"}
    dst_path = render_answers(tmp_path, answers, "disambiguate-pin-file")

    pin_file = dst_path / "scripts" / "ci" / "disambiguate-version"
    assert pin_file.read_text() == "source\n"


def test_any_other_slug_renders_the_released_hook_entries(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    answers = {
        **base_answers,
        "agentic_project_slug": "disambiguate-fork",
        "agentic_disambiguate_roots": ROOTS,
    }
    dst_path = render_answers(tmp_path, answers, "other-slug")

    assert _hook_entries(dst_path) == {
        "disambiguate-lint": f"{DROP_ABSENT} uvx disambiguate=={_pin()} --lint {LINT_ROOTS}",
        "disambiguate-drift": f"uvx disambiguate=={_pin()} --drift {ROOTS}",
    }
    pin_file = dst_path / "scripts" / "ci" / "disambiguate-version"
    assert pin_file.read_text() == f"{_pin()}\n"
    check_file_contents(
        dst_path / "AGENTS.md",
        [f"uvx disambiguate=={_pin()} <term>"],
        unexpect_strs=[SOURCE],
    )


# The scripts read scripts/ci/disambiguate-version. Stubs for `uv` and
# `uvx` record what a script runs, so the switch is judged without a
# disambiguate checkout or a download. The tool that the pin rules out
# fails: a source stamp must not reach the release, and a pinned stamp
# must not reach the checkout.
_STUB = """#!/usr/bin/env bash
echo "{name} $*" >> "$STUB_LOG"
[ "$STUB_DENY" = {name} ] && exit 9
case " $* " in
    *" --drift --write-baseline"*)
        echo '{{"version": 1, "findings": []}}' > .drift-baseline.json ;;
esac
exit 0
"""


def _source_repo(
    tmp_path: Path, script: str, pin: str = "source", answers: str | None = None
) -> tuple[Path, dict[str, str]]:
    repo = tmp_path / "repo"
    (repo / "scripts" / "ci").mkdir(parents=True)
    (repo / "docs" / "glossary").mkdir(parents=True)
    (repo / "docs" / "glossary" / "term.md").write_text("# Term\n")
    shutil.copy2(
        PROJECT_ROOT / "template" / "scripts" / "ci" / script,
        repo / "scripts" / "ci" / script,
    )
    (repo / "scripts" / "ci" / "disambiguate-version").write_text(f"{pin}\n")
    if answers is not None:
        (repo / ".copier-answers.agentic.yml").write_text(answers)
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "fixture")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("uv", "uvx"):
        (bin_dir / name).write_text(_STUB.format(name=name))
        (bin_dir / name).chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "STUB_LOG": str(tmp_path / "calls.log"),
        "STUB_DENY": "uvx" if pin == "source" else "uv",
    }
    return repo, env


def _calls(tmp_path: Path) -> list[str]:
    return (tmp_path / "calls.log").read_text().splitlines()


def test_the_drift_seed_of_a_source_stamp_runs_the_checkout(tmp_path: Path) -> None:
    repo, env = _source_repo(tmp_path, "drift_baseline.sh")

    result = subprocess.run(
        ["bash", "scripts/ci/drift_baseline.sh"],
        cwd=repo,
        capture_output=True,
        text=True,
        env=env,
    )

    assert result.returncode == 0, result.stderr
    assert _calls(tmp_path) == ["uv run disambiguate --drift --write-baseline"]
    assert (repo / ".drift-baseline.json").exists()


def test_the_prune_of_a_source_stamp_runs_the_checkout(tmp_path: Path) -> None:
    repo, env = _source_repo(tmp_path, "prune_glossary.sh")

    result = subprocess.run(
        ["bash", "scripts/ci/prune_glossary.sh"],
        cwd=repo,
        capture_output=True,
        text=True,
        env=env,
    )

    assert result.returncode == 0, result.stderr
    assert _calls(tmp_path) == ["uv run disambiguate prune"]


# Spec item 2, as the principal ruled it on 2026-12-11: a shared script
# that this change edits may differ from main in its bytes, and with a
# version in the pin file it runs the pinned release with main's
# arguments. Main's calls are `uvx "disambiguate==$pin" --drift
# --write-baseline $roots` and `uvx "disambiguate==$pin" prune`.
def test_the_drift_seed_of_a_pinned_stamp_runs_the_release_as_on_main(
    tmp_path: Path,
) -> None:
    repo, env = _source_repo(
        tmp_path,
        "drift_baseline.sh",
        pin=_pin(),
        answers=f"agentic_disambiguate_roots: {ROOTS}\n",
    )

    result = subprocess.run(
        ["bash", "scripts/ci/drift_baseline.sh"],
        cwd=repo,
        capture_output=True,
        text=True,
        env=env,
    )

    assert result.returncode == 0, result.stderr
    assert _calls(tmp_path) == [
        f"uvx disambiguate=={_pin()} --drift --write-baseline {ROOTS}"
    ]


def test_the_prune_of_a_pinned_stamp_runs_the_release_as_on_main(
    tmp_path: Path,
) -> None:
    repo, env = _source_repo(tmp_path, "prune_glossary.sh", pin=_pin())

    result = subprocess.run(
        ["bash", "scripts/ci/prune_glossary.sh"],
        cwd=repo,
        capture_output=True,
        text=True,
        env=env,
    )

    assert result.returncode == 0, result.stderr
    assert _calls(tmp_path) == [f"uvx disambiguate=={_pin()} prune"]


def test_the_readme_names_the_source_stamp_wherever_it_says_the_tool_runs_pinned() -> (
    None
):
    """The README's list of what a stamp gets holds for the disambiguate stamp too."""
    readme = (PROJECT_ROOT / "README.md").read_text()
    ships = readme.split("## What it ships", 1)[1].split("\n## ", 1)[0]
    pinned = [
        line
        for line in ships.splitlines()
        if "uvx disambiguate==" in line or "pinned `disambiguate" in line
    ]

    assert len(pinned) == 2, pinned
    for line in pinned:
        assert "agentic_disambiguate_from_source" in line, line
