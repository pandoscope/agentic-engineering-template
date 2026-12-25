"""The store guards on a pull request whose branch is behind main (#231).

The guards judge the pull request's own commits and no commit of main.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import copier
import pytest

from tests.guard_range_support import (
    PREFERENCE_GUARD,
    PROJECT_ROOT,
    RECORD_GUARD,
    StoreRepo,
)


@pytest.fixture(scope="module")
def rendered_store(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A decision store rendered from this branch of the template."""
    store = tmp_path_factory.mktemp("render") / "store"
    copier.run_copy(
        src_path=str(PROJECT_ROOT),
        dst_path=store,
        data={
            "agentic_subtemplate": "decision-memory",
            "agentic_merge_approvers": "actions-user",
        },
        defaults=True,
        unsafe=True,
        skip_tasks=True,
        # Pin HEAD: with release tags present locally, copier would
        # otherwise render the latest RELEASE instead of this branch.
        vcs_ref="HEAD",
    )
    return store


@pytest.fixture
def store(tmp_path: Path, rendered_store: Path) -> StoreRepo:
    root = tmp_path / "store"
    shutil.copytree(rendered_store, root, symlinks=True)
    return StoreRepo(root)


def test_a_rewrite_on_the_branch_needs_the_label(store: StoreRepo) -> None:
    store.on("pr").write_rule("Rejects every new dependency.")
    store.commit("pref-compact: 1 rules -> 1")
    store.on("main").commit("chore: unrelated")
    store.check_out_merge_ref()

    result = store.run_guard(PREFERENCE_GUARD)

    assert result.returncode == 1, result.stdout + result.stderr
    assert "without the" in result.stdout


def test_a_record_on_the_branch_needs_an_extraction_pass(store: StoreRepo) -> None:
    store.on("pr").add_record("20260801T000000Z-own")
    store.on("main").commit("chore: unrelated")
    store.check_out_merge_ref()

    result = store.run_guard(PREFERENCE_GUARD)

    assert result.returncode == 1, result.stdout + result.stderr
    assert "contains no pref-extract: commit" in result.stdout


def test_a_record_after_the_branch_pass_fails(store: StoreRepo) -> None:
    store.on("pr").add_record("20260801T000000Z-own")
    store.commit("pref-extract: nothing to add")
    store.add_record("20260801T000001Z-late")
    store.on("main").commit("chore: unrelated")
    store.check_out_merge_ref()

    result = store.run_guard(PREFERENCE_GUARD)

    assert result.returncode == 1, result.stdout + result.stderr
    assert "1 record(s) were added after" in result.stdout
    assert "20260801T000001Z-late" in result.stdout


def test_a_foreign_commit_on_the_branch_fails(store: StoreRepo) -> None:
    store.on("pr").commit("fix: repair by hand")
    store.on("main").commit("chore: unrelated")
    store.check_out_merge_ref()

    result = store.run_guard(RECORD_GUARD)

    assert result.returncode == 1, result.stdout + result.stderr
    assert "'fix: repair by hand' matches none" in result.stdout


def test_a_record_deleted_on_the_branch_fails(store: StoreRepo) -> None:
    store.on("main").add_record("20260801T000000Z-kept")
    store.cut_branch()
    (store.on("pr").root / "decisions" / "20260801T000000Z-kept.json").unlink()
    store.commit("chore: drop a record")
    store.on("main").commit("chore: unrelated")
    store.check_out_merge_ref()

    result = store.run_guard(RECORD_GUARD)

    assert result.returncode == 1, result.stdout + result.stderr
    assert "append-only: decisions/ change D" in result.stdout


@pytest.mark.parametrize(
    ("script", "finding"),
    [
        (".github/guards/guards.py", "matches none"),
        (".github/store/preferences_guard.py", "without the"),
    ],
)
def test_base_ranges_a_checkout_of_the_branch(
    store: StoreRepo, script: str, finding: str
) -> None:
    store.on("pr").write_rule("Rejects every new dependency.")
    store.commit("fix: repair by hand")

    result = store.run_script(script, "--base", store.branch_point)

    assert result.returncode == 1, result.stdout + result.stderr
    assert finding in result.stdout


def test_a_rewrite_on_main_needs_no_label_on_the_branch(store: StoreRepo) -> None:
    store.on("pr").commit("chore: unrelated")
    store.on("main").write_rule("Rejects every new dependency.")
    store.commit("pref-compact: 1 rules -> 1")
    store.check_out_merge_ref()

    result = store.run_guard(PREFERENCE_GUARD)

    assert result.returncode == 0, result.stdout + result.stderr


def test_a_bump_on_main_does_not_touch_the_set_of_the_branch(
    store: StoreRepo,
) -> None:
    store.write("store.config.json", '{"budget_tokens": 1}')
    store.commit("chore: lower the budget")
    store.cut_branch()
    store.on("pr").commit("chore: unrelated")
    store.on("main").write_rule("Rejects new dependencies.", confirmed=2)
    store.commit("pref-confirm: Rejects new dependencies. (n=2)")
    store.check_out_merge_ref()

    result = store.run_guard(PREFERENCE_GUARD)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "does not touch the preference set" in result.stdout


@pytest.mark.parametrize(
    "script",
    [
        pytest.param(
            ".github/guards/guards.py",
            marks=pytest.mark.xfail(strict=True),
        ),
        ".github/store/preferences_guard.py",
    ],
)
def test_merge_ref_on_a_head_that_is_no_merge_fails(
    store: StoreRepo, script: str
) -> None:
    store.on("pr").commit("chore: unrelated")

    result = store.run_script(script, "--merge-ref")

    assert result.returncode == 1, result.stdout + result.stderr
    assert "is not a merge of two commits" in result.stderr


def test_a_record_on_main_is_not_late_for_the_branch_pass(store: StoreRepo) -> None:
    store.on("pr").add_record("20260801T000000Z-own")
    store.commit("pref-extract: nothing to add")
    store.on("main").add_record("20260801T000001Z-mains")
    store.commit("pref-extract: nothing to add")
    store.check_out_merge_ref()

    result = store.run_guard(PREFERENCE_GUARD)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "this PR's 1 added record(s)" in result.stdout


@pytest.mark.xfail(strict=True)
def test_a_commit_on_main_is_not_linted_for_the_branch(store: StoreRepo) -> None:
    store.on("pr").commit("chore: unrelated")
    store.on("main").commit("fix: repair by hand")
    store.check_out_merge_ref()

    result = store.run_guard(RECORD_GUARD)

    assert result.returncode == 0, result.stdout + result.stderr
