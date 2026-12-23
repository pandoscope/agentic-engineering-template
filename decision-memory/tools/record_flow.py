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
from pathlib import Path, PurePosixPath

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import record_core  # noqa: E402  (path bootstrap above)

from record_store import fail, push_session, run_git  # noqa: E402

FLOW_RELPATH = Path(".github") / "session-flow.json"


def flow_kind(repo_dir: Path, kind: str, *, named: str | None = None) -> dict:
    """The flow file's entry for ``kind``, before anything is written.

    ``named`` is the path of the one file that the caller of a verb changed
    for this commit, or None; it may be staged.
    Raises SystemExit when the flow file is missing or does not list the
    kind, when ``check_named_change`` refuses ``named``, and when another
    file is already staged: it would ride along in the commit, and the kind
    may not allow it.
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
    staged = [change for change in staged_changes(repo_dir) if change[1] != named]
    if staged:
        listed = ", ".join(f"{action} {name}" for action, name in staged)
        raise fail(
            f"already staged in {repo_dir}: {listed} — a `{kind}` commit holds "
            f"only what its kind may change: {may_change(kinds[kind])}; commit "
            "or unstage these first"
        )
    if named is not None:
        check_named_change(repo_dir, kind, kinds[kind], named)
    return kinds[kind]


def staged_changes(repo_dir: Path) -> list[tuple[str, str]]:
    """What the index does against HEAD, as ``(action, path)`` pairs.

    The action is `add`, `change` or `delete`, as the flow file spells it.
    A rename is a deletion and an addition, as the merge approval check
    judges it: git's default would list the new path alone.
    """
    actions = {"A": "add", "D": "delete"}
    output = run_git(repo_dir, "diff", "--cached", "--no-renames", "--name-status")
    changes = []
    for line in output.splitlines():
        status, name = line.split("\t", 1)
        changes.append((actions.get(status, "change"), name))
    return changes


def may_change(entry: dict) -> str:
    """What a commit of this kind may do to which files, for a message."""
    parts = []
    for change in entry["changes"]:
        limit = f", at most {change['at_most']}" if "at_most" in change else ""
        parts.append(f"{change['path']} ({' or '.join(change['may'])}{limit})")
    return ", ".join(parts) or "no file"


def check_named_change(repo_dir: Path, kind: str, entry: dict, name: str) -> None:
    """Refuse ``name`` unless a commit of this kind may hold its change.

    The change is what the working tree does to the file against HEAD,
    staged or not. Raises SystemExit when the kind names no such file by a
    ``{name}`` placeholder, when the file does not exist or is unchanged,
    and when the kind may not do to it what was done.
    """
    allowed = f"a `{kind}` commit may change {may_change(entry)}"
    actions = {
        action
        for change in entry["changes"]
        if "{name}" in change["path"]
        and change["path"].format(name=PurePosixPath(name).stem) == name
        for action in change["may"]
    }
    if not actions:
        raise fail(f"{name} is no proposal of the store — {allowed}")
    committed = run_git(repo_dir, "ls-tree", "--name-only", "HEAD", "--", name).strip()
    present = (repo_dir / name).is_file()
    if not committed and not present:
        raise fail(
            f"{name} does not exist in {repo_dir} — pass its path from the store's root"
        )
    if not committed:
        action = "add"
    elif not present:
        action = "delete"
    elif run_git(repo_dir, "diff", "--name-only", "HEAD", "--", name).strip():
        action = "change"
    else:
        raise fail(f"{name} is unchanged — edit it first, then run this verb")
    if action not in actions:
        raise fail(f"a `{kind}` commit may not {action} {name} — {allowed}")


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
    a blank line. A path whose file is gone is committed as a deletion. A
    commit without paths is an empty commit. Returns the subject. Raises
    SystemExit when git refuses.
    """
    subject = entry["subject"].format(**values)
    message = f"{subject}\n\n{body}" if body else subject
    if paths:
        # `git add` fails on a path whose deletion is already staged.
        run_git(repo_dir, "update-index", "--add", "--remove", "--", *paths)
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
