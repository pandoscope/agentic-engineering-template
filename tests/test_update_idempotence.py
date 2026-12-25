"""A copy followed by an update at the same template ref changes nothing (#423).

The CI job "Conflict detection (copier update)" stamps a fixture and then
updates it against the same ref; any path the update leaves dirty fails it.
Until #57 the skills lock named no ref, so the copy installed each source's
default branch and recorded that content's hash, while the update rendered
the template's older one: measured on #421 and again on #436.

Each lock entry now names a commit, and the copy installs with
`--frozen-lockfile`. These tests run that path in the suite, tasks
included: the template's own lock, a lock pinned behind its source's
default branch, a hash that does not match its commit, and a dirty
checkout. Needs the network.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import copier
import pytest
from copier.errors import TaskError

from tests.render_support import template_repo

PROJECT_ROOT = Path(__file__).parent.parent
ANSWERS_FILE = ".copier-answers.agentic.yml"
# Host tools the post-render `_tasks` invoke.
HOST_TOOLS = ("git", "npx", "uvx", "prek")
TEMPLATE_LOCK = Path("template") / "skills-lock.json.jinja"

# pandoscope/skills on main before #427 changed `derived/grilling`
# (a later commit than this one changed the skill on the default branch),
# and the hash skills 1.7.6 computes for the skill at that commit.
OLDER_GRILLING_REF = "5a493044f927da40a36a52b200209e44c425e41c"
OLDER_GRILLING_HASH = "b8dc60d330e0047ab16675bf2deed83d9d4ffc5f5f90268a260d60848765e6e1"


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout


def _require_host_tools() -> None:
    missing = [tool for tool in HOST_TOOLS if shutil.which(tool) is None]
    assert not missing, f"the update test needs host tools on PATH: {missing}"


def _template_with_grilling_at(tmp_path: Path, ref: str, computed_hash: str) -> Path:
    """Clone this template at HEAD and pin its lock's `grilling` entry.

    Args:
        tmp_path: directory the clone is made in.
        ref: commit of pandoscope/skills the entry names.
        computed_hash: `computedHash` the entry records.

    Returns:
        The clone's path, with the edit committed, to copy from at HEAD.

    Raises:
        AssertionError: the template's lock has no `grilling` entry to pin.
    """
    template = tmp_path / "template-clone"
    _git(tmp_path, "clone", "-q", str(PROJECT_ROOT), str(template))
    lock_path = template / TEMPLATE_LOCK
    lines = lock_path.read_text().splitlines(keepends=True)
    start = lines.index('    "grilling": {\n')
    end = lines.index("    },\n", start)
    lines[start + 1 : end] = [
        '      "source": "pandoscope/skills",\n',
        f'      "ref": "{ref}",\n',
        '      "sourceType": "github",\n',
        '      "skillPath": "derived/grilling/SKILL.md",\n',
        f'      "computedHash": "{computed_hash}"\n',
    ]
    lock_path.write_text("".join(lines))
    _git(
        template,
        "-c",
        "user.name=test",
        "-c",
        "user.email=test@example.com",
        "commit",
        "-qam",
        "test: pin grilling",
        "--no-verify",
    )
    return template


def _copy(template: Path, dst_path: Path, answers: dict[str, str]) -> None:
    """Stamp a fresh fixture with tasks, as a first stamp does."""
    dst_path.mkdir()
    # The tasks run from the work tree's top level, as on a real first stamp.
    _git(dst_path, "init", "-q")
    copier.run_copy(
        src_path=str(template),
        dst_path=dst_path,
        data=answers,
        defaults=True,
        unsafe=True,
        vcs_ref="HEAD",
    )


def _assert_update_leaves_the_tree_clean(
    checkout: Path, dst_path: Path, answers: dict[str, str]
) -> None:
    """Copy, commit, update at the same ref; only the answers file may change.

    The answers file records the resolved commit.
    """
    # DECISION:SCOPE — a dirty checkout is judged on its files as they stand,
    # rather than reported as dirty or judged at HEAD: a run before a commit
    # then tests the edit to be committed. copier commits a dirty checkout only
    # in a temporary clone of its own, and the update cannot check that commit
    # out (#474).
    template = template_repo(dst_path.parent, checkout)
    _copy(template, dst_path, answers)
    _git(dst_path, "add", "-A")
    # The stamp's own hooks are not under test here.
    _git(dst_path, "commit", "-qm", "chore: generated fixture", "--no-verify")

    copier.run_update(
        dst_path=dst_path,
        data=answers,
        answers_file=ANSWERS_FILE,
        defaults=True,
        overwrite=True,
        unsafe=True,
        vcs_ref="HEAD",
    )

    rejects = sorted(str(p.relative_to(dst_path)) for p in dst_path.rglob("*.rej"))
    assert not rejects, f"the update left unresolved conflicts: {rejects}"
    dirty = [
        line
        for line in _git(dst_path, "status", "--porcelain").splitlines()
        if not line.endswith(f" {ANSWERS_FILE}")
    ]
    diff = _git(dst_path, "diff")
    assert not dirty, f"the update left the tree dirty: {dirty}\n{diff}"


def test_copy_then_update_at_the_same_ref_leaves_the_tree_clean(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """The update renders what the copy left, the skills lock included."""
    _require_host_tools()
    _assert_update_leaves_the_tree_clean(
        PROJECT_ROOT, tmp_path / "fixture", base_answers
    )


@pytest.mark.parametrize("kind", ["code", "docs"])
def test_a_fresh_render_installs_writing_skills_and_stays_clean(
    tmp_path: Path,
    base_answers: dict[str, str],
    kind: str,
) -> None:
    """The frozen install puts `writing-skills` in every project kind (#90)."""
    _require_host_tools()
    answers = {**base_answers, "agentic_project_kind": kind}
    dst_path = tmp_path / "fixture"
    _assert_update_leaves_the_tree_clean(PROJECT_ROOT, dst_path, answers)
    assert (dst_path / ".agents/skills/writing-skills/SKILL.md").is_file()


def test_a_skill_pinned_behind_its_default_branch_survives_copy_and_update(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """A skill that changed on its default branch after its ref stays at the ref.

    The fixture's `grilling` entry names a commit older than the head of
    pandoscope/skills; the copy installs that commit, and the update
    renders the same entry.
    """
    _require_host_tools()
    template = _template_with_grilling_at(
        tmp_path, OLDER_GRILLING_REF, OLDER_GRILLING_HASH
    )
    dst_path = tmp_path / "fixture"
    _assert_update_leaves_the_tree_clean(template, dst_path, base_answers)
    assert not (dst_path / ".agents/skills/grilling/session-branch-lib.sh").exists(), (
        "grilling was installed from a commit later than "
        f"{OLDER_GRILLING_REF}: session-branch-lib.sh came with #427"
    )


def test_a_hash_that_does_not_match_its_ref_fails_the_copy(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """The copy installs with a frozen lockfile: a stale hash stops the render."""
    _require_host_tools()
    template = _template_with_grilling_at(tmp_path, OLDER_GRILLING_REF, "0" * 64)
    with pytest.raises(TaskError):
        _copy(template, tmp_path / "fixture", base_answers)


def test_the_template_repo_keeps_a_symlink_a_symlink(tmp_path: Path) -> None:
    """The template ships `.claude/skills` as a link (`_preserve_symlinks`)."""
    repo = template_repo(tmp_path)
    assert (repo / "template" / ".claude" / "skills").is_symlink()


def test_a_dirty_checkout_is_judged_as_it_stands(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """Uncommitted and untracked files are rendered, and the update runs (#474)."""
    _require_host_tools()
    checkout = tmp_path / "checkout"
    _git(tmp_path, "clone", "-q", str(PROJECT_ROOT), str(checkout))
    edited = checkout / "template" / "AGENTS.md.jinja"
    edited.write_text(edited.read_text() + "\nAn uncommitted line.\n")
    (checkout / "template" / "untracked.txt").write_text("probe\n")
    fixture = tmp_path / "fixture"

    _assert_update_leaves_the_tree_clean(checkout, fixture, base_answers)

    assert "An uncommitted line." in (fixture / "AGENTS.md").read_text()
    assert (fixture / "untracked.txt").is_file()
