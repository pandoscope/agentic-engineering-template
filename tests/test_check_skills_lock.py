"""A vendored skill that differs from its lock entry is named (#328).

`template/scripts/check_skills_lock.py` computes each folder's hash as
the `skills` CLI does, offline and without Node, so a runner that cannot
run the installer can still say which skills are stale.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.conftest import load_module
from tests.render_support import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "template" / "scripts" / "check_skills_lock.py"
SKILLS = Path(".agents") / "skills"

# `computeSkillFolderHash` of skills 1.7.6 (dist/cli.mjs), the authority on
# the hash: every file but those in .git and node_modules, sorted by
# localeCompare, each path followed by its content.
CLI_HASH = """
const { readdirSync, readFileSync } = require("node:fs");
const { join } = require("node:path");
const base = process.argv[1];
const walk = (dir) => readdirSync(join(base, dir), { withFileTypes: true })
  .flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory())
      return [".git", "node_modules"].includes(entry.name) ? [] : walk(path);
    return entry.isFile() ? [path] : [];
  });
const hash = require("node:crypto").createHash("sha256");
const files = walk("").map((path) => ({
  path: path.split("\\\\").join("/"),
  content: readFileSync(join(base, path)),
}));
for (const file of files.sort((a, b) => a.path.localeCompare(b.path)))
  hash.update(file.path).update(file.content);
process.stdout.write(hash.digest("hex"));
"""


def _cli_hash(folder: Path) -> str:
    return subprocess.run(
        ["node", "-e", CLI_HASH, str(folder)],
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def _write(folder: Path, files: dict[str, str]) -> None:
    for name, content in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repository with two vendored skills that match its lock."""
    folder = tmp_path / "repo"
    entries = {}
    for name in ("alpha", "beta"):
        files = {"SKILL.md": f"# {name}\n", "rules/one.md": "One.\n"}
        _write(folder / SKILLS / name, files)
        entries[name] = {"computedHash": _cli_hash(folder / SKILLS / name)}
    lock = {"version": 1, "skills": entries}
    (folder / "skills-lock.json").write_text(json.dumps(lock))
    return folder


def _check(repo: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT)], cwd=repo, capture_output=True, text=True
    )


def test_the_hash_is_the_installers(tmp_path: Path) -> None:
    """Names whose order differs between bytes and localeCompare."""
    punctuation = " _-,;:!?.'\"()[]{}@*\\&#%`^+<=>|~$"
    names = [f"a{char}b.md" for char in punctuation]
    names += ["SKILL.md", "check.sh", "Check.sh", "a/B.md", "A/a.md", "ab", "aB", "Ab"]
    names += ["render/build.ts", "render.ts", "render-x/y", "0.md", "10.md", "9.md"]
    names += ["node_modules/skipped.js", ".git/skipped", "sub/node_modules/skipped"]
    folder = tmp_path / "skill"
    _write(folder, {name: f"content of {name}" for name in names})
    (folder / "link.md").symlink_to("SKILL.md")

    check = load_module("check_skills_lock", SCRIPT)

    assert check.folder_hash(folder) == _cli_hash(folder)


def test_a_path_whose_order_the_check_does_not_know_fails(tmp_path: Path) -> None:
    _write(tmp_path / "skill", {"größe.md": "x"})
    check = load_module("check_skills_lock_order", SCRIPT)
    with pytest.raises(ValueError, match="größe.md"):
        check.folder_hash(tmp_path / "skill")


def test_skills_that_match_the_lock_pass(repo: Path) -> None:
    result = _check(repo)
    assert (result.returncode, result.stdout) == (0, ""), result.stderr


def test_a_skill_the_lock_does_not_name_is_not_judged(repo: Path) -> None:
    _write(repo / SKILLS / "own", {"SKILL.md": "# Own\n"})
    result = _check(repo)
    assert (result.returncode, result.stdout) == (0, ""), result.stderr


def test_every_skill_that_differs_is_named(repo: Path) -> None:
    (repo / SKILLS / "alpha" / "rules" / "one.md").write_text("Older.\n")
    (repo / SKILLS / "beta" / "leftover.md").write_text("Removed upstream.\n")

    result = _check(repo)

    assert result.returncode == 1, result.stderr
    assert result.stdout == (
        "alpha: .agents/skills/alpha differs from skills-lock.json\n"
        "beta: .agents/skills/beta differs from skills-lock.json\n"
    )


def test_a_locked_skill_that_is_not_vendored_is_named(repo: Path) -> None:
    (repo / SKILLS / "beta").rename(repo / SKILLS / "gamma")

    result = _check(repo)

    assert result.returncode == 1, result.stderr
    assert result.stdout == "beta: .agents/skills/beta is missing\n"


def test_a_repository_without_installed_skills_passes(repo: Path) -> None:
    """Its own skill, which the lock does not name, changes nothing."""
    (repo / SKILLS / "alpha").rename(repo / SKILLS / "own")
    shutil.rmtree(repo / SKILLS / "beta")

    result = _check(repo)

    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


@pytest.mark.parametrize("lock", [None, "<<<<<<< before updating\n"])
def test_a_lock_that_cannot_be_read_fails(repo: Path, lock: str | None) -> None:
    """An update that conflicts on the lock commits it with the markers."""
    path = repo / "skills-lock.json"
    path.unlink()
    if lock is not None:
        path.write_text(lock)

    result = _check(repo)

    assert result.returncode == 1
    assert "skills-lock.json" in result.stderr
