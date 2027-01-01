"""A template update reinstalls every skill that differs from its lock (#328).

These tests run the rendered template-update workflow's own scripts: the
update step with the real copier and the pinned installer, then the pull
request step with `gh` recording what it is sent. Needs the network.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import copier
import pytest
import yaml

from tests.render_support import run_git, template_repo

ANSWERS_FILE = ".copier-answers.agentic.yml"
SKILLS = Path(".agents") / "skills"
CHECK = Path("scripts") / "check_skills_lock.py"
UPDATE_STEP = "Run copier update against the latest template tag"
PR_STEP = "Open update PR, or land the commit on the joined one"
HOST_TOOLS = ("git", "npx", "uvx", "jq")

# A commit of pandoscope/skills older than the one the template's lock
# names, and the hash of its `grilling` (tests/test_update_idempotence.py).
OLD_REF = "5a493044f927da40a36a52b200209e44c425e41c"
OLD_HASH = "b8dc60d330e0047ab16675bf2deed83d9d4ffc5f5f90268a260d60848765e6e1"

# Answers the calls of the pull request step and records what they carry.
GH = """#!/usr/bin/env bash
set -euo pipefail
case "$1 $2" in
  "api graphql") cp "$4" "$RECORD/graphql.json" ;;
  "release view") echo "Release notes." ;;
  "pr create")
    while [ "$1" != --body-file ]; do shift; done
    cp "$2" "$RECORD/body.md" ;;
esac
"""


def _pin_grilling(template: Path, ref: str, computed_hash: str) -> None:
    path = template / "template" / "skills-lock.json.jinja"
    head, tail = path.read_text().split('    "grilling": {\n')
    entry, rest = tail.split("    },\n", 1)
    lines = [
        f'      "ref": "{ref}",'
        if '"ref"' in line
        else f'      "computedHash": "{computed_hash}"'
        if '"computedHash"' in line
        else line
        for line in entry.splitlines()
    ]
    path.write_text(
        f'{head}    "grilling": {{\n' + "\n".join(lines) + f"\n    }},\n{rest}"
    )


@pytest.fixture
def consumer(tmp_path: Path, base_answers: dict[str, str]) -> Path:
    """A repository one release behind, stale before the update.

    v1.0.0 pins an older `grilling` and has no drift check; v2.0.0 is the
    template as it stands. In the repository `caveman` has an old text and
    a file its source dropped, and `writing-adrs` is missing, while the
    lock entries of both stay the same in v2.0.0. `own` is the
    repository's own skill.
    """
    missing = [tool for tool in HOST_TOOLS if shutil.which(tool) is None]
    assert not missing, f"the update needs host tools on PATH: {missing}"
    template = template_repo(tmp_path)
    run_git(template, "tag", "-d", "v1.0.0")
    lock = template / "template" / "skills-lock.json.jinja"
    current = lock.read_text()
    check = template / "template" / CHECK
    script = check.read_text()
    _pin_grilling(template, OLD_REF, OLD_HASH)
    check.unlink()
    run_git(template, "commit", "-qam", "older release")
    run_git(template, "tag", "v1.0.0")
    lock.write_text(current)
    check.write_text(script)
    run_git(template, "add", "-A")
    run_git(template, "commit", "-qm", "current release")
    run_git(template, "tag", "v2.0.0")

    repo = tmp_path / "consumer"
    repo.mkdir()
    run_git(repo, "init", "-q", "-b", "main")
    copier.run_copy(
        str(template),
        repo,
        data=base_answers,
        defaults=True,
        unsafe=True,
        vcs_ref="v1.0.0",
    )
    skills = repo / SKILLS
    (skills / "caveman" / "SKILL.md").write_text("An old text.\n")
    (skills / "caveman" / "dropped.md").write_text("Gone from the source.\n")
    shutil.rmtree(skills / "writing-adrs")
    (skills / "own").mkdir()
    (skills / "own" / "SKILL.md").write_text("The repository's own.\n")
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-qm", "consumer", "--no-verify")
    return repo


def _stale(repo: Path) -> str:
    result = subprocess.run(
        [sys.executable, str(CHECK)], cwd=repo, capture_output=True, text=True
    )
    assert result.returncode == int(bool(result.stdout)), result.stderr
    return result.stdout


def _run_step(repo: Path, name: str, env: dict[str, str]) -> None:
    path = repo / ".github" / "workflows" / "template-update.yml"
    steps = yaml.safe_load(path.read_text())["jobs"]["update"]["steps"]
    (step,) = [step for step in steps if step.get("name") == name]
    values = {k: v for k, v in step.get("env", {}).items() if "${{" not in v}
    result = subprocess.run(
        ["bash", "-c", step["run"]],
        cwd=repo,
        env={**os.environ, **values, **env},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def _update_pull_request(
    tmp_path: Path, repo: Path, tools: dict[str, str]
) -> tuple[dict, str]:
    """Run the workflow's update and pull request steps.

    Args:
        tmp_path: directory for the runner's files.
        repo: the repository to update, a clean checkout.
        tools: scripts that stand in for programs, from name to content.

    Returns:
        The commit's `fileChanges` and the pull request's body.
    """
    runner = tmp_path / "runner"
    record = tmp_path / "record"
    programs = tmp_path / "programs"
    for folder in (runner, record, programs):
        folder.mkdir()
    for name, content in {"gh": GH, **tools}.items():
        (programs / name).write_text(content)
        (programs / name).chmod(0o755)
    output = runner / "output"
    env = {
        "PATH": f"{programs}{os.pathsep}{os.environ['PATH']}",
        "RUNNER_TEMP": str(runner),
        "RECORD": str(record),
        "GITHUB_OUTPUT": str(output),
        "GITHUB_REPOSITORY": "actions-user/snake-farm",
    }
    _run_step(repo, UPDATE_STEP, env)
    outputs = dict(line.split("=", 1) for line in output.read_text().splitlines())
    assert outputs["changed"] == "true"
    refs = {"OLD_REF": outputs["old_ref"], "NEW_REF": outputs["new_ref"]}
    _run_step(repo, PR_STEP, {**env, **refs, "EXISTING_BRANCH": "", "EXISTING_PR": ""})
    request = json.loads((record / "graphql.json").read_text())
    changes = request["variables"]["input"]["fileChanges"]
    return changes, (record / "body.md").read_text()


def test_the_update_pull_request_carries_every_skill_the_lock_names(
    tmp_path: Path, consumer: Path
) -> None:
    changes, body = _update_pull_request(tmp_path, consumer, {})

    added = {
        entry["path"]: base64.b64decode(entry["contents"]).decode()
        for entry in changes["additions"]
    }
    # `grilling`: its lock entry moved, and the new version has this file.
    assert f"{SKILLS}/grilling/session-branch-lib.sh" in added
    # Stale before the update, under a lock entry that did not move.
    assert "An old text." not in added[f"{SKILLS}/caveman/SKILL.md"]
    assert f"{SKILLS}/writing-adrs/SKILL.md" in added
    deleted = {entry["path"] for entry in changes["deletions"]}
    assert f"{SKILLS}/caveman/dropped.md" in deleted
    assert not [path for path in {*added, *deleted} if "/own/" in path]
    assert _stale(consumer) == ""
    assert "stale" not in body.lower()


def test_an_update_by_the_old_workflow_reinstalls_too(consumer: Path) -> None:
    """The update that brings the check is run by the workflow before it.

    That workflow only runs `copier update --skip-tasks`.
    """
    copier.run_update(
        consumer,
        answers_file=ANSWERS_FILE,
        defaults=True,
        overwrite=True,
        unsafe=True,
        skip_tasks=True,
        vcs_ref="v2.0.0",
    )

    assert _stale(consumer) == ""


def test_without_the_installer_the_pull_request_names_the_stale_skills(
    tmp_path: Path, consumer: Path
) -> None:
    npx = "#!/usr/bin/env bash\necho 'npx: no network' >&2\nexit 1\n"

    changes, body = _update_pull_request(tmp_path, consumer, {"npx": npx})

    stale = _stale(consumer)
    named = [line.split(":")[0] for line in stale.splitlines()]
    assert named == ["caveman", "grilling", "writing-adrs"]
    assert stale in body
    assert "npx skills@1.7.6 experimental_install --frozen-lockfile --force" in body
    assert "skills-lock.json" in {entry["path"] for entry in changes["additions"]}


def test_an_update_leaves_a_repository_without_installed_skills_alone(
    tmp_path: Path, consumer: Path
) -> None:
    """Such a repository has the lock, and here one skill of its own."""
    for folder in (consumer / SKILLS).iterdir():
        if folder.name != "own":
            shutil.rmtree(folder)
    run_git(consumer, "add", "-A")
    run_git(consumer, "commit", "-qm", "no installed skills", "--no-verify")

    changes, body = _update_pull_request(tmp_path, consumer, {})

    paths = {entry["path"] for entry in changes["additions"] + changes["deletions"]}
    assert "skills-lock.json" in paths
    assert not [path for path in paths if path.startswith(f"{SKILLS}/")]
    assert _stale(consumer) == ""
    assert "stale" not in body.lower()


def test_a_store_update_reports_no_skills(tmp_path: Path) -> None:
    """The stores share the workflow and have neither a lock nor the check."""
    template = template_repo(tmp_path)
    store = tmp_path / "store"
    copier.run_copy(
        str(template),
        store,
        data={"agentic_subtemplate": "session-memory"},
        defaults=True,
        unsafe=True,
        skip_tasks=True,
        vcs_ref="v1.0.0",
    )
    run_git(store, "init", "-q", "-b", "main")
    run_git(store, "add", "-A")
    run_git(store, "commit", "-qm", "store")
    run_git(template, "commit", "-q", "--allow-empty", "-m", "next release")
    run_git(template, "tag", "v2.0.0")

    _, body = _update_pull_request(tmp_path, store, {})

    assert "v1.0.0` -> `v2.0.0" in body
    assert "stale" not in body.lower()
