"""A store writer with no store named fails and writes nothing (#127).

Each writer runs as a process against a real store checkout, so the exit
status and the files are what a session would see.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.recorder_support import git, make_store

PROJECT_ROOT = Path(__file__).parent.parent
EVIDENCE_SOURCE = PROJECT_ROOT / "evidence-memory"
URL_VARIABLE = "EVIDENCE_MEMORY_URL"

DRAFT = {
    "slug": "store-url-unset",
    "symptom": "the writer files a record into the directory it stands in",
    "triage": "code-bug",
    "tier": 1,
    "rung": "capsule",
    "ticket": "https://github.com/acme/widget/issues/1",
    "environment": "python 3.13, repo@abc1234",
    "expected": "a writer with no store named exits non-zero",
    "observed": "it writes a record",
}


def _make_evidence_store(tmp_path: Path, origin_url: str) -> Path:
    """A checkout the writer accepts, its origin set to `origin_url`."""
    store = tmp_path / "checkout"
    for directory in ("tools", ".github/guards"):
        shutil.copytree(
            EVIDENCE_SOURCE / directory,
            store / directory,
            ignore=shutil.ignore_patterns("__pycache__"),
        )
    subprocess.run(["git", "init", "--quiet", str(store)], check=True)
    git(store, "remote", "add", "origin", origin_url)
    return store


def _capture(
    store: Path, *args: str, url: str | None = None
) -> subprocess.CompletedProcess[str]:
    """Run the store's writer from the store's root, `url` as the variable.

    `url=None` leaves the variable unset.
    """
    env = {key: value for key, value in os.environ.items() if key != URL_VARIABLE}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if url is not None:
        env[URL_VARIABLE] = url
    return subprocess.run(
        [sys.executable, str(store / "tools" / "capture.py"), "--draft", "-", *args],
        cwd=store,
        env=env,
        input=json.dumps(DRAFT),
        capture_output=True,
        text=True,
        check=False,
    )


def _records(store: Path) -> list[Path]:
    return sorted(store.glob("records/*.json"))


@pytest.mark.parametrize("url", [None, ""], ids=["unset", "empty"])
def test_capture_without_a_named_store_fails_and_writes_nothing(
    tmp_path: Path, url: str | None
) -> None:
    store = _make_evidence_store(tmp_path, "https://github.com/acme/evidence-memory")

    result = _capture(store, url=url)

    assert result.returncode != 0
    assert URL_VARIABLE in result.stderr
    assert "--store" in result.stderr
    # Where the variable is set, per environment.
    for environment in ("shell profile", "environment's configuration", "secret"):
        assert environment in result.stderr
    assert _records(store) == []


def test_capture_refuses_a_checkout_the_variable_does_not_name(
    tmp_path: Path,
) -> None:
    """Standing in another store's checkout is no way to name it."""
    store = _make_evidence_store(tmp_path, "https://github.com/other/evidence-memory")

    result = _capture(store, url="https://github.com/acme/evidence-memory.git")

    assert result.returncode != 0
    assert "other/evidence-memory" in result.stderr
    assert "acme/evidence-memory" in result.stderr
    assert _records(store) == []


@pytest.mark.parametrize(
    "origin_url",
    [
        "https://github.com/acme/evidence-memory",
        # A managed environment rewrites the remote through a local proxy.
        "http://127.0.0.1:41729/git/acme/evidence-memory",
    ],
    ids=["direct", "proxied"],
)
def test_capture_writes_into_the_checkout_the_variable_names(
    tmp_path: Path, origin_url: str
) -> None:
    store = _make_evidence_store(tmp_path, origin_url)

    result = _capture(store, url="https://github.com/acme/evidence-memory.git")

    assert result.returncode == 0, result.stderr
    assert len(_records(store)) == 1


@pytest.mark.parametrize(
    "url",
    [None, "https://github.com/acme/evidence-memory"],
    ids=["unset", "naming another repo"],
)
def test_capture_takes_an_explicit_store_as_it_is(
    tmp_path: Path, url: str | None
) -> None:
    store = _make_evidence_store(tmp_path, "https://github.com/other/evidence-memory")

    result = _capture(store, "--store", str(store), url=url)

    assert result.returncode == 0, result.stderr
    assert len(_records(store)) == 1


def test_capture_refuses_a_checkout_without_an_origin(tmp_path: Path) -> None:
    store = _make_evidence_store(tmp_path, "https://github.com/acme/evidence-memory")
    git(store, "remote", "remove", "origin")

    result = _capture(store, url="https://github.com/acme/evidence-memory")

    assert result.returncode != 0
    assert "nothing written" in result.stderr
    assert _records(store) == []


def _snapshot(store: Path) -> tuple[str, str, str]:
    """The branch, every ref and every uncommitted or ignored file."""
    return (
        git(store, "rev-parse", "--abbrev-ref", "HEAD"),
        git(store, "for-each-ref"),
        git(store, "status", "--porcelain", "--ignored"),
    )


@pytest.mark.parametrize("url", [None, ""], ids=["unset", "empty"])
def test_record_open_without_the_variable_fails_and_writes_nothing(
    tmp_path: Path, url: str | None
) -> None:
    store = make_store(tmp_path, [])
    before = _snapshot(store)
    env = {
        key: value for key, value in os.environ.items() if key != "DECISION_MEMORY_URL"
    }
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if url is not None:
        env["DECISION_MEMORY_URL"] = url

    result = subprocess.run(
        [sys.executable, str(store / "tools" / "record.py"), "open"],
        cwd=store,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0
    assert "DECISION_MEMORY_URL is unset" in result.stderr
    assert _snapshot(store) == before
