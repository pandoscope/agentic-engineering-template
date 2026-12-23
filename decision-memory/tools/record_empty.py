"""The flow's commits that change no file: `record.py extract` and
`record.py confirm-prediction`.

Copier-vendored from the agentic-engineering-template guard
subtemplate — change it there, pull via `copier update`.

Contract: the store's docs/conventions.md § Commit types and
§ The session flow.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from pathlib import Path


def extract_pass(repo_dir: Path, *, summary: str, body: str) -> str:
    """Close an extraction pass with its `pref-extract:` commit; push it.

    Params: ``summary`` is the subject's text, ``body`` the detail for
    whoever reads the log, "" for none.
    Returns the commit subject. Raises SystemExit, with nothing written,
    on a branch that is no session branch and on an empty summary.
    """
    raise NotImplementedError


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
    raise NotImplementedError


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
