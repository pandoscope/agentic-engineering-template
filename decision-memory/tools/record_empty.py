"""The flow's commits that change no file: `record.py extract` and
`record.py confirm-prediction`.

Copier-vendored from the agentic-engineering-template guard
subtemplate — change it there, pull via `copier update`.

Contract: the store's docs/conventions.md § Commit types and
§ The session flow.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from record_branch import SESSION_BRANCH_PREFIX  # noqa: E402
from record_flow import commit_flow, flow_kind, named_path  # noqa: E402
from record_store import fail, push_session, run_git  # noqa: E402


def one_line(argument: str, text: str) -> str:
    """``text`` on one line, its words untouched.

    Raises SystemExit naming ``argument`` when the text is empty or holds
    quotation marks alone, as the merge approval check reads it.
    """
    line = " ".join(text.split())
    if not line.strip(" \"'"):
        raise fail(f"{argument} is empty ({text!r}) — nothing written")
    return line


def require_session_branch(repo_dir: Path) -> None:
    """Raise SystemExit unless the checkout is on a session branch.

    Both commits belong on a session's pull request, and they are pushed
    as they land.
    """
    branch = run_git(repo_dir, "rev-parse", "--abbrev-ref", "HEAD").strip()
    if not branch.startswith(SESSION_BRANCH_PREFIX):
        raise fail(
            f"{repo_dir} is on {branch!r}, which is no session branch — this "
            "commit belongs on a session's pull request; check out its branch"
        )


def extract_pass(repo_dir: Path, *, summary: str, body: str) -> str:
    """Close an extraction pass with its `pref-extract:` commit; push it.

    Params: ``summary`` is the subject's text, ``body`` the detail for
    whoever reads the log, "" for none.
    Returns the commit subject. Raises SystemExit, with nothing written,
    on a branch that is no session branch and on an empty summary.
    """
    require_session_branch(repo_dir)
    entry = flow_kind(repo_dir, "pref-extract")
    line = one_line("--summary", summary)
    subject = commit_flow(repo_dir, entry, [], body=body, summary=line)
    push_session(repo_dir)
    return subject


def confirm_prediction(
    repo_dir: Path, *, prediction_id: str, question: str, answer: str, session_link: str
) -> str:
    """Write the `pred-confirm:` commit of one prediction; push it.

    Params: ``prediction_id`` is the prediction's id; ``question`` is what
    the principal was asked about it; ``answer`` is the principal's reply,
    word for word; ``session_link`` links the session that asked.
    Returns the commit subject. Raises SystemExit, with nothing written,
    on a branch that is no session branch, when the branch holds no such
    prediction, and when the question, the answer or the link is empty.
    """
    require_session_branch(repo_dir)
    entry = flow_kind(repo_dir, "pred-confirm")
    # The line names pair with `filled_lines` in the flow file, which the
    # check reads; docs/conventions.md § Commit types holds the grammar.
    body = (
        f"Asked: {one_line('--question', question)}\n"
        f"Answer: {one_line('--answer', answer)}\n"
        f"Session: {one_line('--session-link', session_link)}\n"
    )
    path = named_path(flow_kind(repo_dir, "prediction"), id=prediction_id)
    if not run_git(repo_dir, "ls-tree", "--name-only", "HEAD", "--", path).strip():
        raise fail(f"this branch holds no {path} — nothing to confirm")
    subject = commit_flow(repo_dir, entry, [], body=body, id=prediction_id)
    push_session(repo_dir)
    return subject


def add_empty_commit_verbs(sub, store_root: Callable[[], Path]) -> None:
    """Add both verbs to `record.py`'s subcommands.

    Params: ``sub`` is what ``add_subparsers`` returned; ``store_root``
    returns the store checkout the recorder lives in.
    """

    def cmd_extract(args: argparse.Namespace) -> int:
        print(extract_pass(store_root(), summary=args.summary, body=args.body))
        return 0

    def cmd_confirm_prediction(args: argparse.Namespace) -> int:
        subject = confirm_prediction(
            store_root(),
            prediction_id=args.prediction_id,
            question=args.question,
            answer=args.answer,
            session_link=args.session_link,
        )
        print(subject)
        return 0

    p_extract = sub.add_parser("extract", help="close an extraction pass")
    p_extract.add_argument(
        "--summary", required=True, help="what the pass covered and found"
    )
    p_extract.add_argument(
        "--body", default="", help="the detail for whoever reads the log"
    )
    p_extract.set_defaults(func=cmd_extract)

    p_confirm = sub.add_parser(
        "confirm-prediction", help="confirm one prediction the principal approved"
    )
    p_confirm.add_argument(
        "--id", dest="prediction_id", required=True, help="the prediction's id"
    )
    p_confirm.add_argument(
        "--question", required=True, help="the question put to the principal"
    )
    p_confirm.add_argument(
        "--answer", required=True, help="the principal's reply, word for word"
    )
    p_confirm.add_argument(
        "--session-link", required=True, help="link to the session that asked"
    )
    p_confirm.set_defaults(func=cmd_confirm_prediction)
