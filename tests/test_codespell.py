"""The stamped `.codespellrc` and the codespell hook that reads it (#322).

The file is template-owned: one reviewed list that every stamped repo
carries, so a repo's lines can never drift from the render and no second
source can repeat a key. codespell rejects a repeated key outright
(exit 78) and silently ignores comma-less continuation lines, so each
list stays one key on one line.
"""

from __future__ import annotations

import configparser
import re
import shutil
import subprocess
import time
from pathlib import Path

import copier
import pytest

from tests.render_support import (
    PROJECT_ROOT,
    render_answers,
    run_git,
    template_repo,
)


def _files(root: Path) -> dict[str, bytes]:
    """Every file under ``root`` keyed by its relative path."""
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }


def _hook_rev(dst_path: Path) -> str:
    """The codespell version the stamped prek hook pins.

    Raises:
        AssertionError: the stamped config has no codespell repo entry.
    """
    config = (dst_path / ".pre-commit-config.yaml").read_text()
    match = re.search(r"codespell-project/codespell\n\s+rev: v(\S+)", config)
    assert match, "no codespell hook in the stamped .pre-commit-config.yaml"
    return match.group(1)


def test_each_list_is_one_key_on_one_line(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    dst_path = render_answers(tmp_path, base_answers, "codespell-keys")

    config = configparser.ConfigParser(strict=True, interpolation=None)
    config.read(dst_path / ".codespellrc")
    section = config["codespell"]
    assert section["ignore-words-list"] == "fount"  # codespell:ignore
    assert section["skip"] == "artifacts/naming/*"


def _assert_recopy_leaves_the_stamp_clean(
    checkout: Path, tmp_path: Path, answers: dict[str, str]
) -> Path:
    """Stamp from ``checkout``'s files as they stand, recopy; no file may change.

    Args:
        checkout: work tree whose tracked and untracked files are rendered.
        tmp_path: directory the stamp is made in.
        answers: answers to the template's questions.

    Returns:
        The stamp's path.

    Raises:
        AssertionError: the recopy changed, added or removed a file.
        subprocess.CalledProcessError: a git command failed.
    """
    # copier commits a dirty checkout anew for each render, and the answers
    # file records that commit: both renders read one committed repo instead.
    template = template_repo(tmp_path, checkout)
    dst_path = render_answers(tmp_path, answers, "codespell-recopy", src=template)
    before = _files(dst_path)

    copier.run_recopy(
        dst_path=dst_path,
        answers_file=".copier-answers.agentic.yml",
        defaults=True,
        unsafe=True,
        skip_tasks=True,
        overwrite=True,
        vcs_ref="HEAD",
    )

    assert _files(dst_path) == before
    return dst_path


def test_the_drift_check_leaves_a_fresh_stamp_clean(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """The drift job's `copier recopy --overwrite` changes nothing on a
    stamp that has not been edited, `.codespellrc` included."""
    _assert_recopy_leaves_the_stamp_clean(PROJECT_ROOT, tmp_path, base_answers)


def test_the_drift_check_judges_a_dirty_checkout_as_it_stands(
    tmp_path: Path,
    base_answers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Uncommitted and untracked files are rendered, and the recopy changes
    nothing (#493)."""
    checkout = tmp_path / "checkout"
    run_git(tmp_path, "clone", "-q", str(PROJECT_ROOT), str(checkout))
    edited = checkout / "template" / "AGENTS.md.jinja"
    edited.write_text(edited.read_text() + "\nAn uncommitted line.\n")
    (checkout / "template" / "untracked-in-template.txt").write_text("probe\n")
    (checkout / "untracked.txt").write_text("probe\n")

    recopy = copier.run_recopy

    def _recopy_a_second_later(*args, **kwargs):
        # copier commits a dirty checkout anew for each render, and git
        # dates a commit to the second: within one second, the copy and
        # the recopy can record the same commit by chance.
        time.sleep(1)
        return recopy(*args, **kwargs)

    monkeypatch.setattr(copier, "run_recopy", _recopy_a_second_later)

    dst_path = _assert_recopy_leaves_the_stamp_clean(checkout, tmp_path, base_answers)

    assert "An uncommitted line." in (dst_path / "AGENTS.md").read_text()
    assert (dst_path / "untracked-in-template.txt").is_file()


def test_the_pinned_codespell_honours_both_lists(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """A listed word passes, the listed glob is skipped at any depth, and
    an unlisted typo outside the glob still fails, so codespell ran."""
    if shutil.which("uvx") is None:
        pytest.skip("the hook's codespell runs through uvx")
    dst_path = render_answers(tmp_path, base_answers, "codespell-run")
    naming = dst_path / "artifacts" / "naming" / "runs" / "001"
    naming.mkdir(parents=True)
    (naming / "round.md").write_text("recieve\n")  # codespell:ignore
    (dst_path / "listed.md").write_text("fount\n")  # codespell:ignore
    (dst_path / "control.md").write_text("recieve\n")  # codespell:ignore

    result = subprocess.run(
        [
            "uvx",
            f"codespell=={_hook_rev(dst_path)}",
            "listed.md",
            "artifacts/naming/runs/001/round.md",
            "control.md",
        ],
        cwd=dst_path,
        capture_output=True,
        text=True,
        check=False,
    )

    flagged = sorted({line.split(":")[0] for line in result.stdout.splitlines()})
    assert flagged == ["control.md"], result.stdout + result.stderr
