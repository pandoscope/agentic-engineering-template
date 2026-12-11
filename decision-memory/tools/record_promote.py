"""What `record.py promote` does: adopt one rule into the active set.

Copier-vendored from the agentic-engineering-template guard
subtemplate — change it there, pull via `copier update`.

An agent writes the `pref-promote:` commit on the session's PR; the
principal's approving review on that PR is the promotion. Contract:
the store's docs/conventions.md (§ Counter updates, § Commit types).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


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

    Returns the rule object as written to ``preferences.json``.

    Raises SystemExit, with nothing written, when ``preferences.json``
    is missing or invalid, the position is outside the set, or the set
    with the new rule fails the store's validation (a duplicate id or
    text, a bad id, a dangling reference); and when the commit or the
    push fails.
    """
    raise NotImplementedError
