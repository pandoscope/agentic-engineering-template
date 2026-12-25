"""Which session `record.py open` records for, when `--session` names none.

Copier-vendored from the agentic-engineering-template decision-memory
subtemplate — change it there, pull via `copier update`.

This is one half of a mirrored pair. The authoritative half is
``find_this_session`` of the grilling skill, which
``resolve-store.sh session`` prints: pandoscope/skills,
``derived/grilling/session-branch-lib.sh``. Sources and their order
change on both sides together, until the one shared reader of
pandoscope/meta#302 replaces both.
"""

from __future__ import annotations

import os
import re
from pathlib import Path


def read_session_env(path: Path, name: str) -> str:
    """The value the last ``name=`` line of the file at ``path`` gives.

    Returns it without whitespace and double quotes, or "" when the file
    or such a line is absent. Raises OSError when the file exists and
    cannot be read.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""
    values = re.findall(rf"^(?:export )?{name}=(.*)$", text, re.MULTILINE)
    if not values:
        return ""
    return re.sub(r'[\s"]', "", values[-1])


def find_session() -> tuple[str | None, str | None]:
    """This session's id and the source that named it.

    Returns ``(session, source)``, the first of ``SESSION_ID``, then
    ``SESSION_URL``, in ``~/.claude/session.env`` (a URL's last segment),
    ``CLAUDE_CODE_REMOTE_SESSION_ID`` (``cse_<id>`` is the session
    ``session_<id>``) and ``CLAUDE_SESSION_ID``. Both are None when
    none of them is set. Raises OSError when session.env exists and
    cannot be read.
    """
    env_file = Path.home() / ".claude" / "session.env"
    for name in ("SESSION_ID", "SESSION_URL"):
        value = read_session_env(env_file, name)
        if value:
            session = value.removesuffix("/").rsplit("/", 1)[-1]
            return session, f"{name} in {env_file}"
    harness_id = os.environ.get("CLAUDE_CODE_REMOTE_SESSION_ID")
    if harness_id:
        session = "session_" + harness_id.removeprefix("cse_")
        return session, "CLAUDE_CODE_REMOTE_SESSION_ID"
    local_id = os.environ.get("CLAUDE_SESSION_ID")
    if local_id:
        return local_id, "CLAUDE_SESSION_ID"
    return None, None
