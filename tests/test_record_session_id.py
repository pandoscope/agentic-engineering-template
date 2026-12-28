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


def write_session_env(home: Path, text: str) -> None:
    """Put ``text`` into ``<home>/.claude/session.env``."""
    (home / ".claude").mkdir()
    (home / ".claude" / "session.env").write_text(text, encoding="utf-8")


def test_open_reads_claude_session_id_when_it_alone_names_the_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLAUDE_SESSION_ID", "local-1")

    state = open_session(tmp_path, monkeypatch)

    assert state["session"] == "local-1"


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


@pytest.mark.parametrize(
    "session_env",
    [
        "SESSION_ROOT=/x\nSESSION_URL=https://claude.ai/code/session_url1\n",
        'export SESSION_URL="https://claude.ai/code/session_url1/"\n',
        "SESSION_URL=session_stale\nSESSION_URL=session_url1\n",
    ],
    ids=["plain", "exported-quoted-slash", "last-line-wins"],
)
def test_open_reads_session_url_before_the_harness_id(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    no_host_session: Path,
    session_env: str,
) -> None:
    write_session_env(no_host_session, session_env)
    monkeypatch.setenv("CLAUDE_CODE_REMOTE_SESSION_ID", "cse_cloud1")

    state = open_session(tmp_path, monkeypatch)

    assert state["session"] == "session_url1"


def test_open_reads_session_id_before_session_url(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    no_host_session: Path,
) -> None:
    write_session_env(
        no_host_session,
        "SESSION_ID=session_id1\nSESSION_URL=https://claude.ai/code/session_url1\n",
    )

    state = open_session(tmp_path, monkeypatch)

    assert state["session"] == "session_id1"
    said = f"(from SESSION_ID in {no_host_session / '.claude' / 'session.env'})"
    assert said in capsys.readouterr().out


def test_open_says_that_nothing_names_the_session(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    no_host_session: Path,
) -> None:
    """The transcript id is no session id, so it is never stored as one."""
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "0f4c3a6e-transcript")

    state = open_session(tmp_path, monkeypatch)

    assert state["session"] is None
    assert "0f4c3a6e-transcript" not in json.dumps(state)
    env_file = no_host_session / ".claude" / "session.env"
    said = (
        "Session: none — nothing names this session "
        f"(no SESSION_ID or SESSION_URL in {env_file}, "
        "no CLAUDE_CODE_REMOTE_SESSION_ID, no CLAUDE_SESSION_ID)"
    )
    assert said in capsys.readouterr().out


@pytest.mark.parametrize(
    ("session_env", "harness_id", "named"),
    [
        ("SESSION_ID=cse_x\n", "", "SESSION_ID='cse_x'"),
        ("SESSION_URL=https://claude.ai/code/\n", "", "SESSION_URL="),
        ("", "session_x", "CLAUDE_CODE_REMOTE_SESSION_ID='session_x'"),
    ],
    ids=["session-id", "session-url", "harness-id"],
)
def test_open_refuses_a_value_that_names_no_session(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    no_host_session: Path,
    session_env: str,
    harness_id: str,
    named: str,
) -> None:
    """A broken source fails before `open` makes anything."""
    write_session_env(no_host_session, session_env)
    monkeypatch.setenv("CLAUDE_CODE_REMOTE_SESSION_ID", harness_id)

    with pytest.raises(SystemExit) as refusal:
        open_session(tmp_path, monkeypatch)

    assert named in str(refusal.value)
    store = tmp_path / "decision-memory"
    assert git(store, "rev-parse", "--abbrev-ref", "HEAD").strip() == "main"
    assert not (store / ".recorder-session.json").exists()


def test_open_passes_an_empty_session_id_line_to_session_url(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_host_session: Path
) -> None:
    write_session_env(no_host_session, "SESSION_ID=\nSESSION_URL=session_url1\n")

    state = open_session(tmp_path, monkeypatch)

    assert state["session"] == "session_url1"


def test_open_takes_the_session_option_without_reading_the_sources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The grilling skill passes ``--session``; no source can refuse it."""
    monkeypatch.setenv("CLAUDE_CODE_REMOTE_SESSION_ID", "broken")
    store = make_store(tmp_path, [])
    origin_url = git(store, "config", "--get", "remote.origin.url").strip()
    monkeypatch.setenv("DECISION_MEMORY_URL", origin_url)
    recorder = load_module(
        f"session_option_recorder_{tmp_path.name}", store / "tools" / "record.py"
    )

    recorder.main(["open", "--session", "session_given"])

    state = (store / ".recorder-session.json").read_text(encoding="utf-8")
    assert json.loads(state)["session"] == "session_given"


def test_open_reads_past_a_byte_that_is_not_utf8_in_session_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_host_session: Path
) -> None:
    """`resolve-store.sh session` reads bytes, so a Latin-1 line stops neither."""
    (no_host_session / ".claude").mkdir()
    (no_host_session / ".claude" / "session.env").write_bytes(
        b"SESSION_URL=https://claude.ai/code/session_url1\nSESSION_ROOT=/home/jos\xe9\n"
    )
    monkeypatch.setenv("CLAUDE_CODE_REMOTE_SESSION_ID", "cse_cloud1")

    state = open_session(tmp_path, monkeypatch)

    assert state["session"] == "session_url1"


def test_open_fails_on_a_session_env_it_cannot_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_host_session: Path
) -> None:
    """The harness id does not stand in for a file that fails to read."""
    (no_host_session / ".claude" / "session.env").mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_CODE_REMOTE_SESSION_ID", "cse_cloud1")

    with pytest.raises(OSError, match="session.env"):
        open_session(tmp_path, monkeypatch)
