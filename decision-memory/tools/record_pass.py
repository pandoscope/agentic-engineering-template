"""What an extraction pass writes about the active rules: `record.py
confirm-rule` and `record.py drift`.

Copier-vendored from the agentic-engineering-template guard
subtemplate — change it there, pull via `copier update`.

`record.py submit` bumps the rules that a session's records cited, with
the same functions. Contract: the store's docs/conventions.md
§ Counter updates and § The session flow.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from record_confirm import bump_entry  # noqa: E402
from record_core import SLUG_RE  # noqa: E402
from record_empty import one_line, require_session_branch  # noqa: E402
from record_flow import (  # noqa: E402
    commit_flow,
    fixed_paths,
    flow_kind,
    named_path,
)
from record_store import fail, load_validator, push_session  # noqa: E402


def read_active_set(repo_dir: Path, validator) -> dict:
    """The parsed `preferences.json`, fit for a counter bump.

    Raises SystemExit when the file is missing or invalid, or when its
    render was stale before the bump: the render holds no counter, so a
    bump leaves it as it is, and a `pref-confirm` commit may not repair it.
    """
    source_path = repo_dir / validator.PREFERENCES_SOURCE
    rendered_path = repo_dir / validator.PREFERENCES_RENDERED
    if not source_path.exists():
        raise fail(
            f"{source_path} missing — every store carries an active set, empty or not"
        )
    data, errors = validator.parse_preferences(source_path.read_text(encoding="utf-8"))
    if errors:
        raise fail(
            f"{validator.PREFERENCES_SOURCE} is invalid — fix it before "
            "bumping a counter:\n" + "\n".join(errors)
        )
    if not rendered_path.exists() or validator.render_preferences(
        data
    ) != rendered_path.read_text(encoding="utf-8"):
        raise fail(
            f"{validator.PREFERENCES_RENDERED} is not the render of "
            f"{validator.PREFERENCES_SOURCE}, and a `pref-confirm` commit may "
            "not change it — run "
            "`python .github/store/render_preferences.py render` and commit "
            "the result first"
        )
    return data


def commit_bump(repo_dir: Path, validator, data: dict, rule: str, count: int) -> str:
    """Write the bumped set ``data`` and commit it as ``pref-confirm``.

    ``rule`` and ``count`` fill the commit's subject, which is returned.
    """
    entry = flow_kind(repo_dir, "pref-confirm")
    source_path = repo_dir / validator.PREFERENCES_SOURCE
    source_path.write_text(validator.serialize_preferences(data), encoding="utf-8")
    return commit_flow(repo_dir, entry, fixed_paths(entry), rule=rule, count=count)


def active_rule(data: dict, rule_id: str, validator) -> dict:
    """The active rule with the id ``rule_id``, or SystemExit."""
    for entry in data["rules"]:
        if entry[validator.ID_KEY] == rule_id:
            return entry
    raise fail(
        f"no active rule has the id {rule_id!r}, only "
        f"{[entry[validator.ID_KEY] for entry in data['rules']]} — nothing written"
    )


def confirm_rule(repo_dir: Path, *, rule_id: str, today: str, independent: bool) -> str:
    """Raise one active rule's counter, commit and push it.

    Params: ``rule_id`` is the rule's id; ``today`` the confirmation's
    date, YYYY-MM-DD; ``independent`` raises the `independent` count too
    (conventions § Counter semantics).
    Returns the commit subject. Raises SystemExit, with nothing written,
    on a branch that is no session branch, on an unknown id, and where
    ``read_active_set`` or ``flow_kind`` refuses.
    """
    require_session_branch(repo_dir)
    validator = load_validator(repo_dir)
    data = read_active_set(repo_dir, validator)
    entry = active_rule(data, rule_id, validator)
    count = bump_entry(entry, today, validator, independent=independent)
    subject = commit_bump(repo_dir, validator, data, entry["rule"], count)
    push_session(repo_dir)
    return subject


def flag_drift(
    repo_dir: Path, *, rule_id: str, slug: str, summary: str, text: str, today: str
) -> str:
    """Write a drift flag under `proposals/`, commit and push it.

    Params: ``rule_id`` is the id of the active rule that the records
    contradict; ``slug`` names the file; ``summary`` is the subject's
    text; ``text`` is the finding in Markdown; ``today`` is the date in
    the file's name, YYYY-MM-DD.
    Returns the commit subject. Raises SystemExit, with nothing written,
    on a branch that is no session branch, on an unknown id, on a slug
    that is not kebab-case, on an empty summary or text, and when the
    file exists.
    """
    require_session_branch(repo_dir)
    entry = flow_kind(repo_dir, "pref-drift")
    validator = load_validator(repo_dir)
    active_rule(read_active_set(repo_dir, validator), rule_id, validator)
    if not SLUG_RE.match(slug):
        raise fail(f"--slug {slug!r} is not kebab-case — nothing written")
    line = one_line("--summary", summary)
    if not text.strip():
        raise fail("the text of the drift flag is empty — nothing written")
    name = named_path(entry, name=f"{today}-drift-{slug}")
    path = repo_dir / name
    if path.exists():
        raise fail(f"{path} already exists — nothing written")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"# Drift: {slug}\n\nRule: [[{rule_id}]]\n\n{text.strip()}\n",
        encoding="utf-8",
    )
    subject = commit_flow(repo_dir, entry, [name], summary=line)
    push_session(repo_dir)
    return subject


def add_pass_verbs(sub, store_root: Callable[[], Path]) -> None:
    """Add this module's verbs to `record.py`'s subcommands.

    Params: ``sub`` is what ``add_subparsers`` returned; ``store_root``
    returns the store checkout the recorder lives in.
    """

    def today() -> str:
        return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")

    def cmd_confirm_rule(args: argparse.Namespace) -> int:
        subject = confirm_rule(
            store_root(),
            rule_id=args.rule_id,
            today=today(),
            independent=args.independent,
        )
        print(subject)
        return 0

    def cmd_drift(args: argparse.Namespace) -> int:
        if args.from_file:
            text = Path(args.from_file).read_text(encoding="utf-8")
        else:
            text = sys.stdin.read()
        subject = flag_drift(
            store_root(),
            rule_id=args.rule_id,
            slug=args.slug,
            summary=args.summary,
            text=text,
            today=today(),
        )
        print(subject)
        return 0

    p_confirm = sub.add_parser("confirm-rule", help="raise one active rule's counter")
    p_confirm.add_argument("--id", dest="rule_id", required=True, help="the rule's id")
    p_confirm.add_argument(
        "--independent",
        action="store_true",
        help="the rule did not cite itself into the slot that was chosen",
    )
    p_confirm.set_defaults(func=cmd_confirm_rule)

    p_drift = sub.add_parser("drift", help="flag an active rule the records contradict")
    p_drift.add_argument("--id", dest="rule_id", required=True, help="the rule's id")
    p_drift.add_argument("--slug", required=True, help="the kebab-case file slug")
    p_drift.add_argument(
        "--summary", required=True, help="what the records contradict, in one line"
    )
    p_drift.add_argument(
        "--from",
        dest="from_file",
        help="Markdown file with the finding (default: read stdin)",
    )
    p_drift.set_defaults(func=cmd_drift)
