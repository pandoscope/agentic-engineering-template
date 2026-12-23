"""Which branch `record.py promote` may write on.

Copier-vendored from the agentic-engineering-template guard
subtemplate — change it there, pull via `copier update`.

A promotion lands on the session's pull request, beside the records
the verdict came from (docs/conventions.md § Promotion). One session
opens several branches over its life and its state file names only the
newest, so a promotion may also land on an older branch of the same
session, as long as that branch's pull request is still open. A record
written while the session's identity did not resolve names no session;
only the principal's sentence lets a promotion onto its branch.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from record_store import default_branch, fail, github_slug, run_git  # noqa: E402

SESSION_BRANCH_PREFIX = "session/"
RECORD_DIRECTORIES = ("decisions/", "predictions/")


def promotion_branch(
    repo_dir: Path, state: dict, override: str | None = None
) -> tuple[str, str | None]:
    """The checkout's branch, when a promotion may land on it.

    Params: ``repo_dir`` is the store checkout; ``state`` is the session
    state ``record.py open`` wrote; ``override`` is the principal's
    sentence, or None when none was passed.
    Returns the branch name and the override it took, None when it took
    none. The branch is the one the state file names, or an older session
    branch whose pull request is open and whose records, if it adds any,
    this session wrote. A record there that names no session takes the
    override; a record that names another session is refused with it too.
    Raises SystemExit, naming the branch and the reason, for any other
    branch, and when the forge cannot say whether the pull request is
    open. An ``override`` without a word in it is refused on every branch.
    """
    if override is not None and not override.strip():
        raise fail(
            f"--override is empty ({override!r}) — pass the principal's own "
            "sentence from chat, word for word"
        )
    branch = run_git(repo_dir, "rev-parse", "--abbrev-ref", "HEAD").strip()
    if branch == state["branch"]:
        return branch, None
    if not branch.startswith(SESSION_BRANCH_PREFIX):
        raise fail(
            f"{repo_dir} is on {branch!r}, which is no session branch; this "
            f"session's branch is {state['branch']!r} — a promotion lands on "
            "a session's PR"
        )
    session = state.get("session") or None
    writers = record_sessions(repo_dir, branch)
    # An empty set passes with or without a session key (#448 ruling);
    # a branch that holds records needs the key on every record, or the
    # override for those without one (#452 ruling).
    others = writers - {session, None}
    if others:
        raise fail(
            f"{repo_dir} is on {branch!r}, whose records name the session(s) "
            f"{sorted(others)}, not only this session {session!r} — a "
            "promotion lands on a PR of this session, and --override does "
            "not cover a record that names another session"
        )
    unnamed = None in writers
    if unnamed and override is None:
        raise fail(
            f"{repo_dir} is on {branch!r}, which holds a record that names no "
            f"session, so nothing shows that this session {session!r} wrote "
            'it. To promote here, pass --override "<sentence>": the sentence '
            "must be the principal's own, word for word from chat"
        )
    if not has_open_pull_request(branch):
        raise fail(
            f"{branch!r} has no open pull request — a promotion lands on an "
            "open PR of this session; open it with `record.py submit` on "
            "that branch first"
        )
    return branch, override if unnamed else None


def record_sessions(repo_dir: Path, branch: str) -> set:
    """The ``session`` keys of the records ``branch`` adds over the default branch.

    Returns an empty set when the branch adds no record.
    """
    base = run_git(
        repo_dir, "merge-base", "HEAD", f"origin/{default_branch(repo_dir)}"
    ).strip()
    added = run_git(
        repo_dir,
        "diff",
        "--name-only",
        "--diff-filter=A",
        f"{base}..HEAD",
        "--",
        *RECORD_DIRECTORIES,
    ).split()
    return {
        json.loads((repo_dir / name).read_text(encoding="utf-8")).get("session")
        for name in added
    }


def has_open_pull_request(branch: str) -> bool:
    """Whether the store's forge holds an open pull request from ``branch``.

    Asks the REST interface through `gh api`, which a cloud session
    allows. Raises SystemExit when DECISION_MEMORY_URL names no GitHub
    repository, when gh is missing, or when the call fails: without an
    answer the promotion has no PR it is known to land on.
    """
    url = os.environ.get("DECISION_MEMORY_URL", "")
    slug = github_slug(url)
    if slug is None:
        raise fail(
            f"DECISION_MEMORY_URL {url!r} names no GitHub repository — cannot "
            f"ask whether {branch!r} has an open pull request"
        )
    if shutil.which("gh") is None:
        raise fail(
            f"gh is not on PATH — cannot ask whether {branch!r} has an open "
            "pull request"
        )
    owner = slug.split("/", 1)[0]
    path = f"repos/{slug}/pulls?state=open&head={owner}:{branch}"
    result = subprocess.run(
        ["gh", "api", path, "--jq", "length"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise fail(
            f"gh api {path} failed ({result.stderr.strip()}) — cannot tell "
            f"whether {branch!r} has an open pull request"
        )
    return int(result.stdout.strip()) > 0
