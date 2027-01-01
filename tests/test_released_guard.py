"""A subject the newest release's store guard refuses says how to repair it (#83)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.conftest import load_module
from tests.recorder_support import STORE_SOURCE
from tests.released_guard import (
    guard_answers,
    newest_release_tag,
    stamp_store,
    unsignposted_refusals,
)
from tests.render_support import run_git, template_repo
from tests.tooling_subjects import WRITTEN_FROM_TEXT, tooling_subjects

pytestmark = pytest.mark.usefixtures("no_host_session")

PROJECT_ROOT = Path(__file__).parent.parent
CURRENT_GUARDS = load_module(
    "current_store_guards", STORE_SOURCE / ".github" / "guards" / "guards.py"
)
UNKNOWN = "commit subject 'pref-fixture: x' matches none of the repo's types"


def test_accepted_subjects_and_refusals_naming_the_remedy_pass() -> None:
    answers = {
        "chore: accepted": None,
        "pref-fixture: x": f"{UNKNOWN}: run `copier update --trust`",
    }

    assert unsignposted_refusals(answers, "v1.2.3") == []


def test_a_refusal_naming_no_remedy_fails_with_the_subject_and_the_tag() -> None:
    answers = {"chore: accepted": None, "pref-fixture: x": UNKNOWN}

    [failure] = unsignposted_refusals(answers, "v1.2.3")

    assert "'pref-fixture: x'" in failure
    assert "v1.2.3" in failure


def _tagged_repo(tmp_path: Path, *tags: str) -> Path:
    repo = tmp_path / "tagged"
    repo.mkdir()
    run_git(repo, "init", "-q")
    run_git(repo, "commit", "-q", "--allow-empty", "-m", "chore: one")
    for tag in tags:
        run_git(repo, "tag", tag)
    return repo


def test_the_newest_release_is_the_highest_version(tmp_path: Path) -> None:
    """Versions compare by number, and a tag that is no release does not count."""
    repo = _tagged_repo(
        tmp_path, "v1.9.0", "v1.10.0", "v1.2.3", "v2.0.0-rc.1", "nightly"
    )

    assert newest_release_tag(repo) == "v1.10.0"


def test_a_checkout_without_a_release_tag_fails(tmp_path: Path) -> None:
    repo = _tagged_repo(tmp_path, "nightly")

    with pytest.raises(AssertionError, match="no release tag"):
        newest_release_tag(repo)


def test_a_stamp_holds_the_guard_of_its_tag(tmp_path: Path) -> None:
    """A type a later commit adds is unknown to the stamp of an earlier tag."""
    template = template_repo(tmp_path)
    guard = template / "decision-memory" / ".github" / "guards" / "guards.py"
    chore = '    re.compile(r"^chore('
    added = '    re.compile(r"^pref-fixture: .+$"),\n'
    guard.write_text(guard.read_text().replace(chore, added + chore, 1))
    run_git(template, "commit", "-q", "-am", "feat: a new commit type")
    run_git(template, "tag", "v1.1.0")

    older = stamp_store(template, "v1.0.0", tmp_path / "older")
    newer = stamp_store(template, "v1.1.0", tmp_path / "newer")

    assert guard_answers(older, ["pref-fixture: x"])["pref-fixture: x"] is not None
    assert guard_answers(newer, ["pref-fixture: x"]) == {"pref-fixture: x": None}


@pytest.mark.xfail(strict=True)
def test_the_subjects_written_from_text_stand_in_their_files() -> None:
    assert WRITTEN_FROM_TEXT
    for name, subjects in WRITTEN_FROM_TEXT.items():
        text = (STORE_SOURCE / name).read_text(encoding="utf-8")
        for subject in subjects:
            assert subject in text, f"{name} no longer says {subject!r}"


@pytest.mark.xfail(strict=True)
def test_the_subjects_hold_every_type_of_the_current_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A type the tooling gains stays untested until its subject is among these."""
    subjects = tooling_subjects(tmp_path, monkeypatch)

    unwritten = [
        pattern.pattern
        for pattern in CURRENT_GUARDS.COMMIT_SUBJECT_RES
        if not any(map(pattern.match, subjects))
    ]
    assert unwritten == [], "no subject of the tooling matches these types"
    assert [s for s in subjects if CURRENT_GUARDS.check_commit_subject(s)] == []


@pytest.mark.xfail(strict=True)
def test_the_newest_releases_guard_takes_every_subject_the_tooling_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tag = newest_release_tag(PROJECT_ROOT)
    store = stamp_store(PROJECT_ROOT, tag, tmp_path / "released")

    answers = guard_answers(store, tooling_subjects(tmp_path, monkeypatch))

    failures = unsignposted_refusals(answers, tag)
    assert not failures, "\n".join(failures)
