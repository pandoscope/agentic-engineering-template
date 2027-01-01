"""The commit subjects the current `decision-memory` tooling writes (#83)."""

from __future__ import annotations

from pathlib import Path

import pytest

# Subjects a skill or a workflow spells out for an agent or a job to write,
# by the file below `decision-memory/` each is quoted from.
WRITTEN_FROM_TEXT: dict[str, tuple[str, ...]] = {}


def tooling_subjects(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """One subject or more of every kind the current tooling writes.

    Args:
        tmp_path: directory the scratch store is made in.
        monkeypatch: sets the store URL and the scripted `gh` for the recorder.

    Returns:
        The subjects `record.py` committed in a scratch store, followed by
        those of `WRITTEN_FROM_TEXT`.

    Raises:
        SystemExit: a verb of the recorder refused.
        subprocess.CalledProcessError: a git command failed.
    """
    raise NotImplementedError
