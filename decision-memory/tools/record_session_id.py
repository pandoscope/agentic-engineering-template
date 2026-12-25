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


def find_session() -> tuple[str | None, str | None]:
    """This session's id and the source that named it.

    Returns ``(session, source)``, the first of
    ``CLAUDE_CODE_REMOTE_SESSION_ID`` (``cse_<id>`` is the session
    ``session_<id>``) and ``CLAUDE_SESSION_ID``. Both are None when
    neither is set.
    """
    harness_id = os.environ.get("CLAUDE_CODE_REMOTE_SESSION_ID")
    if harness_id:
        session = "session_" + harness_id.removeprefix("cse_")
        return session, "CLAUDE_CODE_REMOTE_SESSION_ID"
    local_id = os.environ.get("CLAUDE_SESSION_ID")
    if local_id:
        return local_id, "CLAUDE_SESSION_ID"
    return None, None
