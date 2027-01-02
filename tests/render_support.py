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


def release(template: Path, copier_yml: str, tag: str) -> None:
    """Commit `copier_yml` as the questions of a `template_repo` and tag it.

    Raises:
        subprocess.CalledProcessError: a git command failed.
    """
    (template / "copier.yml").write_text(copier_yml)
    run_git(template, "commit", "-q", "-am", f"chore: release {tag}")
    run_git(template, "tag", tag)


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


def render_answers(
    tmp_path: Path,
    answers: dict[str, str],
    dst_name: str,
    src: Path = PROJECT_ROOT,
) -> Path:
    """Render the template at ``src``'s HEAD into ``tmp_path / dst_name``.

    Args:
        tmp_path: directory the project is made in.
        answers: answers to the template's questions.
        dst_name: name of the project's directory.
        src: work tree or repo the template is read from.

    Returns:
        The rendered project's path. Tasks are not run.
    """
    dst_path = tmp_path / dst_name
    copier.run_copy(
        src_path=str(src),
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
