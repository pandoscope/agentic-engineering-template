"""Every skills-lock entry is pinned to a commit and installs frozen (#439).

An entry without a `ref` installs its source's default branch of the
hour, so every upstream edit of a locked skill broke the update test on
every pull request (#436). These tests hold the pins in place and check
the refresh script with stubs in place of git and the installer.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import re
import shutil
from pathlib import Path

import pytest
import yaml

from tests.conftest import load_module

PROJECT_ROOT = Path(__file__).parent.parent
pins = load_module(
    "refresh_skill_pins", PROJECT_ROOT / "scripts" / "dev" / "refresh_skill_pins.py"
)

FULL_SHA = re.compile(r"[0-9a-f]{40}")
SHA256 = re.compile(r"[0-9a-f]{64}")
NEW_REF = "1" * 40


def _lock_copies() -> dict[str, dict[str, dict[str, str]]]:
    template = (PROJECT_ROOT / pins.TEMPLATE_LOCK).read_text()
    root = json.loads((PROJECT_ROOT / pins.ROOT_LOCK).read_text())
    return {
        str(pins.TEMPLATE_LOCK): pins.template_lock_skills(template),
        str(pins.ROOT_LOCK): root["skills"],
    }


@pytest.mark.parametrize("copy", [str(pins.TEMPLATE_LOCK), str(pins.ROOT_LOCK)])
def test_every_lock_entry_pins_a_full_commit_sha_and_a_hash(copy: str) -> None:
    entries = _lock_copies()[copy]
    assert entries, f"{copy} holds no skills"
    for name, entry in entries.items():
        assert FULL_SHA.fullmatch(entry.get("ref", "")), (
            f"{copy}: {name} has ref={entry.get('ref')!r}, not a full commit SHA"
        )
        assert SHA256.fullmatch(entry.get("computedHash", "")), (
            f"{copy}: {name} has computedHash={entry.get('computedHash')!r}"
        )


def test_the_template_lock_and_the_root_lock_agree() -> None:
    copies = _lock_copies()
    assert copies[str(pins.TEMPLATE_LOCK)] == copies[str(pins.ROOT_LOCK)]


def _install_task() -> str:
    config = yaml.safe_load((PROJECT_ROOT / "copier.yml").read_text())
    return next(task for task in config["_tasks"] if "experimental_install" in task)


def test_the_install_task_installs_a_fixed_version_frozen() -> None:
    """A pin whose hash does not match fails the render, in CI or not."""
    install = _install_task()
    assert "--no-frozen-lockfile" not in install
    assert re.search(
        r"npx skills@\d+\.\d+\.\d+ experimental_install --frozen-lockfile", install
    ), install


def test_the_installer_version_is_the_one_the_install_task_pins() -> None:
    version = re.search(r"skills@(\d+\.\d+\.\d+)", _install_task()).group(1)
    copier_yml = (PROJECT_ROOT / "copier.yml").read_text()
    assert pins.installer_version(copier_yml) == version


def test_the_installer_version_fails_without_an_install_task() -> None:
    with pytest.raises(ValueError, match="skills@"):
        pins.installer_version("_tasks:\n  - true\n")


# --- the refresh, with stubs for git and the installer ---------------------


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A copy of the three files the refresh reads and writes."""
    for path in (pins.TEMPLATE_LOCK, pins.ROOT_LOCK, pins.COPIER_YML):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(PROJECT_ROOT / path, tmp_path / path)
    return tmp_path


class Stubs:
    """Records the calls the refresh makes in place of git and the installer."""

    def __init__(self, head: str = NEW_REF) -> None:
        self.head = head
        self.resolved: list[str] = []
        self.installed: list[tuple[dict[str, dict[str, str]], str]] = []

    def resolve(self, source: str) -> str:
        self.resolved.append(source)
        return self.head

    def install(
        self, entries: dict[str, dict[str, str]], version: str
    ) -> dict[str, str]:
        self.installed.append((entries, version))
        return {name: _hash_for(name, entry["ref"]) for name, entry in entries.items()}


def _hash_for(name: str, ref: str) -> str:
    """A distinct, well-formed hash per skill and commit."""
    return hashlib.sha256(f"{name}@{ref}".encode()).hexdigest()


def _skills(repo: Path) -> dict[str, dict[str, dict[str, str]]]:
    template = (repo / pins.TEMPLATE_LOCK).read_text()
    root = json.loads((repo / pins.ROOT_LOCK).read_text())
    return {
        "template": pins.template_lock_skills(template),
        "root": root["skills"],
    }


def _of_source(source: str) -> set[str]:
    return {
        name
        for name, entry in _lock_copies()[str(pins.ROOT_LOCK)].items()
        if entry["source"] == source
    }


def test_refresh_writes_ref_and_hash_together_into_both_locks(repo: Path) -> None:
    stubs = Stubs()

    written = pins.refresh(
        repo, "pandoscope/skills", None, resolve=stubs.resolve, install=stubs.install
    )

    names = _of_source("pandoscope/skills")
    assert set(written) == names
    assert stubs.resolved == ["pandoscope/skills"]
    [(entries, version)] = stubs.installed
    assert set(entries) == names
    assert {entry["ref"] for entry in entries.values()} == {NEW_REF}
    assert version == pins.installer_version((repo / pins.COPIER_YML).read_text())
    for copy, skills in _skills(repo).items():
        for name in names:
            assert skills[name]["ref"] == NEW_REF, f"{copy}: {name}"
            assert skills[name]["computedHash"] == _hash_for(name, NEW_REF), (
                f"{copy}: {name}"
            )


def test_refresh_leaves_other_sources_alone(repo: Path) -> None:
    before = _skills(repo)
    template_before = (repo / pins.TEMPLATE_LOCK).read_text().splitlines()
    stubs = Stubs()

    pins.refresh(
        repo, "obra/superpowers", None, resolve=stubs.resolve, install=stubs.install
    )

    after = _skills(repo)
    others = set(before["root"]) - _of_source("obra/superpowers")
    assert others
    for copy in before:
        for name in others:
            assert after[copy][name] == before[copy][name], f"{copy}: {name}"
    template_after = (repo / pins.TEMPLATE_LOCK).read_text().splitlines()
    changed = [
        line
        for line in difflib.ndiff(template_before, template_after)
        if line.startswith(("- ", "+ "))
    ]
    assert changed, "the template lock did not change"
    assert all('"ref"' in line or '"computedHash"' in line for line in changed)


def test_refresh_of_every_source_installs_each_source_at_its_own_head(
    repo: Path,
) -> None:
    stubs = Stubs()

    written = pins.refresh(
        repo, None, None, resolve=stubs.resolve, install=stubs.install
    )

    sources = {
        entry["source"] for entry in _lock_copies()[str(pins.ROOT_LOCK)].values()
    }
    assert sorted(stubs.resolved) == sorted(sources)
    assert set(written) == set(_lock_copies()[str(pins.ROOT_LOCK)])


def test_refresh_installs_at_a_named_commit_without_resolving(repo: Path) -> None:
    stubs = Stubs()
    named = "a" * 40

    pins.refresh(
        repo, "mattpocock/skills", named, resolve=stubs.resolve, install=stubs.install
    )

    assert stubs.resolved == []
    for name in _of_source("mattpocock/skills"):
        assert _skills(repo)["root"][name]["ref"] == named


@pytest.mark.parametrize(
    "ref",
    ["main", "1ae6449", "A" * 40, "g" * 40, "1" * 41, "", " " + "1" * 40],
)
def test_refresh_refuses_a_ref_that_is_not_a_full_sha(repo: Path, ref: str) -> None:
    before = _skills(repo)
    stubs = Stubs()

    with pytest.raises(ValueError, match="full commit SHA"):
        pins.refresh(
            repo, "pandoscope/skills", ref, resolve=stubs.resolve, install=stubs.install
        )

    assert stubs.installed == []
    assert _skills(repo) == before


def test_refresh_refuses_a_resolved_head_that_is_not_a_full_sha(repo: Path) -> None:
    before = _skills(repo)
    stubs = Stubs(head="refs/heads/main")

    with pytest.raises(ValueError, match="full commit SHA"):
        pins.refresh(
            repo,
            "pandoscope/skills",
            None,
            resolve=stubs.resolve,
            install=stubs.install,
        )

    assert stubs.installed == []
    assert _skills(repo) == before


def test_refresh_refuses_a_source_the_lock_does_not_name(repo: Path) -> None:
    stubs = Stubs()

    with pytest.raises(ValueError, match="nobody/nothing"):
        pins.refresh(
            repo, "nobody/nothing", None, resolve=stubs.resolve, install=stubs.install
        )


def test_refresh_writes_nothing_when_the_install_misses_a_skill(repo: Path) -> None:
    before = _skills(repo)

    def install(entries: dict[str, dict[str, str]], version: str) -> dict[str, str]:
        hashes = Stubs().install(entries, version)
        hashes.pop(min(hashes))
        return hashes

    with pytest.raises(ValueError, match="no hash"):
        pins.refresh(
            repo, "pandoscope/skills", None, resolve=Stubs().resolve, install=install
        )

    assert _skills(repo) == before


def test_main_refuses_a_ref_without_a_source(capsys: pytest.CaptureFixture) -> None:
    with pytest.raises(SystemExit) as raised:
        pins.main(["--ref", NEW_REF])

    assert raised.value.code != 0
    assert "--source" in capsys.readouterr().err
