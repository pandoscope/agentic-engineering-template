"""Which session `record.py open` records for, without `--session`.

The sources and their order are those of the grilling skill's
`resolve-store.sh session`.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.conftest import load_module
from tests.recorder_support import git, make_store

pytestmark = pytest.mark.usefixtures("no_host_session")


def open_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    """Run `record.py open` on a fresh store; return the state it wrote."""
    store = make_store(tmp_path, [])
    origin_url = git(store, "config", "--get", "remote.origin.url").strip()
    monkeypatch.setenv("DECISION_MEMORY_URL", origin_url)
    recorder = load_module(
        f"session_id_recorder_{tmp_path.name}", store / "tools" / "record.py"
    )
    recorder.main(["open"])
    state = store / ".recorder-session.json"
    return json.loads(state.read_text(encoding="utf-8"))


def test_open_reads_claude_session_id_when_it_alone_names_the_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLAUDE_SESSION_ID", "local-1")

    state = open_session(tmp_path, monkeypatch)

    assert state["session"] == "local-1"


@pytest.mark.xfail(strict=True)
def test_open_reads_the_harness_id_before_the_claude_session_id(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The harness id ``cse_<id>`` names the session ``session_<id>``."""
    monkeypatch.setenv("CLAUDE_CODE_REMOTE_SESSION_ID", "cse_cloud1")
    monkeypatch.setenv("CLAUDE_SESSION_ID", "local-1")

    state = open_session(tmp_path, monkeypatch)

    assert state["session"] == "session_cloud1"
    said = "Session: session_cloud1 (from CLAUDE_CODE_REMOTE_SESSION_ID)"
    assert said in capsys.readouterr().out
