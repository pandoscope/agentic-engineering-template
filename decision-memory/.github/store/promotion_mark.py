"""The promotion session's mark on a decision record.

The grilling skill's promotion step writes `"promotion_session": true`
on each record of the session that puts an extraction pass's candidates
to the principal. Those records rule on the pass's candidates, and the
`pref-promote:` commits carry their outcome, so no extraction pass reads
them: the gate lets them follow the pass commit (`extraction.check_pass`),
and the next pass leaves them out of its scope (`extraction.scope_ids`,
`extraction.build_batch`).

Copier-vendored from the agentic-engineering-template guard
subtemplate — change it there, pull via `copier update`.
"""

from __future__ import annotations

import json
import subprocess

# DECISION: the mark is a record field, not a commit trailer. Records keep
# every field `record.py` is handed, so the grilling skill writes it with no
# change to the store's tools, and it survives a rebase of the pull request,
# which a mark naming the pass commit's SHA would not.
PROMOTION_MARK = "promotion_session"


def is_marked(record: object) -> bool:
    """Is ``record`` a dict whose promotion mark is the JSON value `true`?

    Any other value, a missing field, or a record that is no dict is no
    mark.
    """
    return isinstance(record, dict) and record.get(PROMOTION_MARK) is True


def is_promotion_record(path: str, root: str = ".") -> bool:
    """Does the record at ``path`` in HEAD carry the promotion mark?

    ``path`` is relative to the repository at ``root``. A record that is
    missing at HEAD or does not parse is no promotion record: the gate
    fails it as any late record, and the next pass reads it.
    """
    result = subprocess.run(
        ["git", "-C", root, "show", f"HEAD:{path}"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return False
    try:
        record = json.loads(result.stdout)
    except json.JSONDecodeError:
        return False
    return is_marked(record)
