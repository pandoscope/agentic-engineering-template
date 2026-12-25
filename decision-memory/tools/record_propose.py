"""What `record.py propose` does: write a `pref-proposal:` commit.

Copier-vendored from the agentic-engineering-template guard
subtemplate — change it there, pull via `copier update`.

Contract: the store's docs/conventions.md § Commit types and
§ The session flow.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import sys
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from record_core import MAX_SLUG_LENGTH, SLUG_RE  # noqa: E402
from record_empty import one_line, require_session_branch  # noqa: E402
from record_flow import commit_flow, flow_kind, named_path  # noqa: E402
from record_store import fail, push_session  # noqa: E402


def new_proposal(
    repo_dir: Path, *, rule: str, slug: str | None, text: str | None, today: str
) -> str:
    """Write a new file under `proposals/` and commit it.

    Params: ``rule`` is the subject's text; ``slug`` names the file, None
    derives it from ``rule``; ``text`` is the whole file, None writes the
    template for one rule; ``today`` is the date in the file's name,
    YYYY-MM-DD.
    Returns the file's path from the store's root. Raises SystemExit, with
    nothing written, on a slug that is not kebab-case, on an empty text,
    when the file exists, and where ``flow_kind`` refuses.
    """
    if not slug:
        words = re.sub(r"[^a-z0-9]+", "-", rule.lower()).strip("-")
        slug = words[:MAX_SLUG_LENGTH].rstrip("-")
    if not SLUG_RE.match(slug):
        raise fail(f"cannot derive a kebab-case slug from {rule!r}")
    if text is None:
        text = (
            f"# Preference proposal: {slug}\n\n"
            f"- {rule} [confirmed: 0, last: {today}]\n\n"
            "Promotion moves the rule into the active set "
            "(preferences.json + its render): docs/conventions.md "
            "§ Promotion. Merging this file is not promotion.\n"
        )
    if not text.strip():
        raise fail("the text of the proposal is empty — nothing written")

    entry = flow_kind(repo_dir, "pref-proposal")
    name = named_path(entry, name=f"{today}-{slug}")
    path = repo_dir / name
    if path.exists():
        raise fail(
            f"{path} already exists — edit it and pass --proposal {name} to "
            "commit the change"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    commit_flow(repo_dir, entry, [name], rule=rule)
    return name


def changed_proposal(repo_dir: Path, *, rule: str, name: str) -> str:
    """Commit the change the working tree holds of one proposal.

    Params: ``rule`` is the subject's text; ``name`` is the file's path
    from the store's root. Returns ``name``. Raises SystemExit where
    ``flow_kind`` refuses the file or its change.
    """
    entry = flow_kind(repo_dir, "pref-proposal", named=name)
    commit_flow(repo_dir, entry, [name], rule=rule)
    return name


def add_propose_verb(sub, store_root: Callable[[], Path]) -> None:
    """Add the verb to `record.py`'s subcommands.

    Params: ``sub`` is what ``add_subparsers`` returned; ``store_root``
    returns the store checkout the recorder lives in.
    """

    def cmd_propose(args: argparse.Namespace) -> int:
        repo_dir = store_root()
        rule = one_line("--rule", args.rule)
        # Only a commit on a session branch may be pushed. The one-rule
        # template also works on any other branch, and is not pushed.
        pushes = args.proposal is not None or args.from_file is not None
        if pushes:
            require_session_branch(repo_dir)
        if args.proposal is not None:
            if args.slug is not None:
                raise fail("--slug names a new file, and --proposal names an old one")
            name = changed_proposal(repo_dir, rule=rule, name=args.proposal)
        else:
            text = None
            if args.from_file is not None:
                text = Path(args.from_file).read_text(encoding="utf-8")
            today = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
            name = new_proposal(
                repo_dir, rule=rule, slug=args.slug, text=text, today=today
            )
        if pushes:
            push_session(repo_dir)
        print(f"Proposed: {Path(name).name}")
        return 0

    p_propose = sub.add_parser("propose", help="propose a preference rule")
    p_propose.add_argument(
        "--rule",
        required=True,
        help="the rule text, or what the change says in one line; the commit's subject",
    )
    p_propose.add_argument("--slug", help="override the derived file slug")
    content = p_propose.add_mutually_exclusive_group()
    content.add_argument(
        "--from",
        dest="from_file",
        help="Markdown file with the whole text of a new proposal "
        "(default: a template for one rule)",
    )
    content.add_argument(
        "--proposal",
        metavar="PATH",
        help="an existing proposal, changed in the working tree, from the "
        "store's root: commit that change",
    )
    p_propose.set_defaults(func=cmd_propose)
