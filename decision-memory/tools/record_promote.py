"""What `record.py promote` does: adopt one rule into the active set.

Copier-vendored from the agentic-engineering-template guard
subtemplate — change it there, pull via `copier update`.

Promotion: the store's docs/conventions.md § Promotion. Contract:
the same file's § Counter updates and § Commit types.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from record_branch import promotion_branch  # noqa: E402
from record_flow import commit_flow, fixed_paths, flow_kind  # noqa: E402
from record_store import (  # noqa: E402
    fail,
    load_state,
    load_store_config,
    load_validator,
    push_session,
)


def promote(
    repo_dir: Path,
    validator,
    today: str,
    *,
    rule: str,
    rule_id: str,
    position: int | None,
    doc: str | None,
    verdict: str,
    session_link: str,
    override: str | None,
    proposal: str | None,
    budget_tokens: int,
) -> dict:
    """Write one rule into the active set, render it, commit and push.

    Params:
      repo_dir: the store checkout, on its recording session's branch.
      validator: the store's vendored ``decision_validator`` module.
      today: the promotion date, YYYY-MM-DD; the rule's ``last``.
      rule: the rule text; whitespace runs collapse to single spaces.
      rule_id: the rule's id (grammar: conventions § Rule ids).
      position: 1-based place in the active set, the order being
        priority; None appends at the end, the lowest priority.
      doc: the promotion doc's http(s) URL, or None for ``doc: null``.
      verdict: the principal's verdict, quoted in the commit body.
      session_link: the link to the session that ruled, named in the
        commit body.
      override: the principal's sentence that let the promotion onto a
        branch with a record that names no session, quoted in the commit
        body; None when the branch took none.
      proposal: the path of the promoted proposal, from the store's root,
        that the caller changed or deleted in the working tree; its change
        joins the commit. None when the promotion leaves it as it is.
      budget_tokens: the store's token budget (`store.config.json`),
        the one the guards enforce on the rendered set.

    Returns the rule object as written to ``preferences.json``.

    Raises SystemExit, with nothing written, when ``preferences.json``
    is missing or invalid, the position is outside the set, or the set
    with the new rule fails the store's validation (a duplicate id or
    text, a bad id, a dangling reference) or its render exceeds the
    token budget; when the store has no flow file or a file is already
    staged, or ``proposal`` is no proposal that was changed or deleted
    (``record_flow.flow_kind``); and when the commit or the push
    fails.
    """
    entry = flow_kind(repo_dir, "pref-promote", named=proposal)
    source_path = repo_dir / validator.PREFERENCES_SOURCE
    if not source_path.exists():
        raise fail(
            f"{source_path} missing — every store carries an active set, empty or not"
        )
    data, errors = validator.parse_preferences(source_path.read_text(encoding="utf-8"))
    if errors:
        raise fail(
            f"{validator.PREFERENCES_SOURCE} is invalid — fix it before "
            "promoting:\n" + "\n".join(errors)
        )
    rules = data["rules"]
    if position is None:
        position = len(rules) + 1
    if not 1 <= position <= len(rules) + 1:
        raise fail(
            f"position {position} is outside the active set: it holds "
            f"{len(rules)} rule(s), so a new one goes at 1 to {len(rules) + 1}"
        )

    text = " ".join(rule.split())
    new_rule = {
        validator.ID_KEY: rule_id,
        "rule": text,
        validator.COUNTER_KEY: 0,
        validator.INDEPENDENT_KEY: 0,
        # A rule never confirmed is dated by its promotion
        # (conventions § Counter semantics).
        validator.DATE_KEY: today,
        validator.DOC_KEY: doc,
    }
    rules.insert(position - 1, new_rule)
    errors = validator.validate_preferences(data)
    if errors:
        raise fail(
            f"the active set cannot hold rule {rule_id!r} ({text!r}) — "
            "nothing written:\n" + "\n".join(errors)
        )

    rendered = validator.render_preferences(data)
    errors = validator.check_preferences_budget(rendered, budget_tokens)
    if errors:
        raise fail(
            f"the active set cannot hold rule {rule_id!r} within the store's "
            "token budget — nothing written:\n" + "\n".join(errors)
        )

    source_path.write_text(validator.serialize_preferences(data), encoding="utf-8")
    rendered_path = repo_dir / validator.PREFERENCES_RENDERED
    rendered_path.write_text(rendered, encoding="utf-8")
    # Body grammar authority: the store's docs/conventions.md
    # (§ Commit types) — the verdict, quoted, the session link, and the
    # override, quoted, when one was used.
    body = f'Verdict: "{" ".join(verdict.split())}"\nSession: {session_link}\n'
    if override is not None:
        # DECISION:SCOPE: #452 asks for "a field of its own" in the
        # promotion record. That record is the `pref-promote` commit, as
        # for the verdict; a rule in preferences.json holds no provenance
        # but `doc`.
        body += f'Override: "{" ".join(override.split())}"\n'
    paths = fixed_paths(entry) + ([proposal] if proposal is not None else [])
    commit_flow(repo_dir, entry, paths, body=body, rule=text)
    # DECISION: pushed as it lands, like every record: the promotion
    # belongs on the session's PR (docs/conventions.md § Promotion).
    push_session(repo_dir)
    print(f"pref-promote: {rule_id} at position {position} of {len(rules)}")
    return new_rule


def add_promote_verb(sub, store_root: Callable[[], Path]) -> None:
    """Add the verb to `record.py`'s subcommands.

    Params: ``sub`` is what ``add_subparsers`` returned; ``store_root``
    returns the store checkout the recorder lives in.
    The verb promotes on the branch ``open`` made last or on an older
    branch of the session with an open pull request
    (``record_branch.promotion_branch``), and raises SystemExit when no
    session is open or the checkout is on any other branch.
    """

    def cmd_promote(args: argparse.Namespace) -> int:
        repo_dir = store_root()
        _, override = promotion_branch(repo_dir, load_state(repo_dir), args.override)
        promote(
            repo_dir,
            load_validator(repo_dir),
            dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"),
            rule=args.rule,
            rule_id=args.rule_id,
            position=args.position,
            doc=args.doc,
            verdict=args.verdict,
            session_link=args.session_link,
            override=override,
            proposal=args.proposal,
            budget_tokens=int(load_store_config(repo_dir)["budget_tokens"]),
        )
        if args.override is not None and override is None:
            # DECISION:SCOPE: the commit's field tells a reader that an
            # override was used, so a sentence the branch did not need stays
            # out of it.
            print("--override was not needed on this branch and is not recorded")
        return 0

    p_promote = sub.add_parser(
        "promote", help="write a promoted rule into the active set"
    )
    p_promote.add_argument("--rule", required=True, help="the rule text")
    p_promote.add_argument("--id", dest="rule_id", required=True, help="its id")
    p_promote.add_argument(
        "--position",
        type=int,
        help="1-based place in the active set (default: append at the end)",
    )
    p_promote.add_argument(
        "--doc", help="the promotion doc's http(s) URL (default: doc null)"
    )
    p_promote.add_argument(
        "--verdict", required=True, help="the principal's verdict, verbatim"
    )
    p_promote.add_argument(
        "--session-link", required=True, help="link to the session that ruled"
    )
    p_promote.add_argument(
        "--override",
        metavar="SENTENCE",
        help="promote on a branch with a record that names no session: the "
        "principal's own sentence from chat, word for word",
    )
    p_promote.add_argument(
        "--proposal",
        metavar="PATH",
        help="the promoted proposal, changed or deleted in the working tree, "
        "from the store's root: its change joins the commit",
    )
    p_promote.set_defaults(func=cmd_promote)
