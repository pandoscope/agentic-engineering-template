"""What `record.py promote` does: adopt one rule into the active set.

Copier-vendored from the agentic-engineering-template guard
subtemplate — change it there, pull via `copier update`.

Promotion: the store's docs/conventions.md § Promotion. Contract:
the same file's § Counter updates and § Commit types.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from record_flow import commit_flow, fixed_paths, flow_kind  # noqa: E402
from record_store import fail, push_session  # noqa: E402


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
      budget_tokens: the store's token budget (`store.config.json`),
        the one the guards enforce on the rendered set.

    Returns the rule object as written to ``preferences.json``.

    Raises SystemExit, with nothing written, when ``preferences.json``
    is missing or invalid, the position is outside the set, or the set
    with the new rule fails the store's validation (a duplicate id or
    text, a bad id, a dangling reference) or its render exceeds the
    token budget; when the store has no flow file or a file is already
    staged (``record_flow.flow_kind``); and when the commit or the push
    fails.
    """
    entry = flow_kind(repo_dir, "pref-promote")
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
    commit_flow(repo_dir, entry, fixed_paths(entry), body=body, rule=text)
    # DECISION: pushed as it lands, like every record: the promotion
    # belongs on the session's PR (docs/conventions.md § Promotion).
    push_session(repo_dir)
    print(f"pref-promote: {rule_id} at position {position} of {len(rules)}")
    return new_rule
