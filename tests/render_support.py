"""Rendering helpers the generated-project suites share.

Every one of them renders the template into a tmp directory and reads
the result, so the render call and the file assertion live here rather
than in whichever suite happened to need them first.
"""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path

import copier

PROJECT_ROOT = Path(__file__).parent.parent
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
GIT += ["-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false"]


def run_git(repo: Path, *args: str) -> None:
    subprocess.run([*GIT, *args], cwd=repo, check=True, capture_output=True)


def template_repo(tmp_path: Path, checkout: Path = PROJECT_ROOT) -> Path:
    """A checkout's working tree as a template repo of its own.

    `copier update` checks out commits and tags. Tagging the checkout would
    leak into every render that resolves the latest tag, so the tags
    live in a throwaway copy of the files as they are, edits included.

    Args:
        tmp_path: directory the repo is made in.
        checkout: work tree whose tracked and untracked files are copied;
            ignored files are left out.

    Returns:
        The repo's path, with one commit, tagged `v1.0.0`.

    Raises:
        subprocess.CalledProcessError: a git command failed.
    """
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=checkout,
        check=True,
        capture_output=True,
    ).stdout.decode()
    repo = tmp_path / "template-repo"
    for name in filter(None, listed.split("\0")):
        src = checkout / name
        # A deleted file is still listed, and so is a nested repo's directory.
        if not (src.is_file() or src.is_symlink()):
            continue
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, repo / name, follow_symlinks=False)
    run_git(repo, "init", "-q", "-b", "main")
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", "chore: template")
    run_git(repo, "tag", "v1.0.0")
    return repo


def release(template: Path, tag: str) -> None:
    """Commit a template repo's edits and tag the commit.

    Args:
        template: a repo that `template_repo` made.
        tag: the release's tag.

    Raises:
        subprocess.CalledProcessError: a git command failed,
            or there is nothing to commit.
    """
    run_git(template, "add", "-A")
    run_git(template, "commit", "-q", "-m", f"chore: release {tag}")
    run_git(template, "tag", tag)


def render_the_bare_answer(template: Path) -> None:
    """Edit a template repo back to workflows that take the runner from the
    answer alone, as every release before #411 did.

    Args:
        template: a repo that `template_repo` made.
    """
    for path in template.rglob("workflows/*.yml.jinja"):
        text = path.read_text()
        path.write_text(
            text.replace("runs_on(agentic_actions_runner)", "agentic_actions_runner")
        )


def check_file_contents(
    file_path: Path,
    expected_strs: Sequence[str] = (),
    unexpect_strs: Sequence[str] = (),
) -> None:
    assert file_path.exists(), f"Expected file missing: {file_path}"
    file_content = file_path.read_text()
    for content in expected_strs:
        assert content in file_content, f"Expected {content!r} in {file_path}"
    for content in unexpect_strs:
        assert content not in file_content, f"Unexpected {content!r} in {file_path}"


def render_answers(tmp_path: Path, answers: dict[str, str], dst_name: str) -> Path:
    dst_path = tmp_path / dst_name
    copier.run_copy(
        src_path=str(PROJECT_ROOT),
        dst_path=dst_path,
        data=answers,
        defaults=True,
        unsafe=True,
        skip_tasks=True,
        # Pin HEAD: with release tags present locally, copier would
        # otherwise render the latest RELEASE instead of this branch
        # (CI checkouts have no tags and already fall back to HEAD).
        vcs_ref="HEAD",
    )
    return dst_path
