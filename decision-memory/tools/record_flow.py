"""The recorder's commits of the session-end flow.

Copier-vendored from the agentic-engineering-template guard
subtemplate — change it there, pull via `copier update`.

`.github/session-flow.json` says how the subject of each commit kind
reads and which files it may touch. The merge approval check reads the
same file, so a commit written here stays within what a session's pull
request may change without a review (docs/conventions.md § The session
flow).
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import record_core  # noqa: E402  (path bootstrap above)

from record_store import fail, push_session, run_git  # noqa: E402

FLOW_RELPATH = Path(".github") / "session-flow.json"


def flow_kind(repo_dir: Path, kind: str) -> dict:
    """The flow file's entry for ``kind``, before anything is written.

    Raises SystemExit when the flow file is missing or does not list the
    kind, and when a file is already staged: it would ride along in the
    commit, and the kind may not allow it.
    """
    path = repo_dir / FLOW_RELPATH
    if not path.exists():
        raise fail(
            f"session flow file missing at {path} — the store must vendor the "
            "decision-memory subtemplate (copier update)"
        )
    kinds = json.loads(path.read_text(encoding="utf-8"))["kinds"]
    if kind not in kinds:
        raise fail(f"{path} lists no commit kind {kind!r}, only {sorted(kinds)}")
    staged = run_git(repo_dir, "diff", "--cached", "--name-only").split("\n")
    staged = [name for name in staged if name]
    if staged:
        raise fail(
            f"already staged in {repo_dir}: {staged} — a `{kind}` commit holds "
            "only what its kind may change; commit or unstage these first"
        )
    return kinds[kind]


def named_path(entry: dict, **values: str) -> str:
    """The path of the one file a commit of this kind adds.

    ``values`` fills the placeholders of the first path the kind may add.
    """
    [pattern, *_] = [c["path"] for c in entry["changes"] if "add" in c["may"]]
    return pattern.format(**values)


def fixed_paths(entry: dict) -> list[str]:
    """The files this kind changes that have one fixed name."""
    return [c["path"] for c in entry["changes"] if "{" not in c["path"]]


def commit_flow(
    repo_dir: Path, entry: dict, paths: list[str], *, body: str = "", **values
) -> str:
    """Commit ``paths`` as one commit of the kind ``entry`` describes.

    ``values`` fills the subject's placeholders; ``body`` follows it after
    a blank line. A commit without paths is an empty commit. Returns the
    subject. Raises SystemExit when git refuses.
    """
    subject = entry["subject"].format(**values)
    message = f"{subject}\n\n{body}" if body else subject
    if paths:
        run_git(repo_dir, "add", "--", *paths)
        run_git(repo_dir, "commit", "--quiet", "-m", message)
    else:
        run_git(repo_dir, "commit", "--quiet", "--allow-empty", "-m", message)
    return subject


def commit_record(repo_dir: Path, record: dict, kind: str = "decision") -> None:
    """Write one record of ``kind``, commit it and push it.

    Raises SystemExit when the record's file exists: records are
    immutable.
    """
    entry = flow_kind(repo_dir, kind)
    record_id = record["id"]
    name = named_path(entry, id=record_id)
    path = repo_dir / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise fail(f"{path} already exists — records are immutable")
    path.write_text(record_core.serialize_record(record), encoding="utf-8")
    chosen = " ".join(str(record.get("chosen", "")).split())
    if len(chosen) > 100:
        chosen = chosen[:99] + "…"
    subject = commit_flow(
        repo_dir,
        entry,
        [name],
        project=record["project"],
        slug=record_id.split("Z-", 1)[1],
        chosen=chosen,
    )
    push_session(repo_dir)
    print(f"Recorded {record_id} ({subject})")
