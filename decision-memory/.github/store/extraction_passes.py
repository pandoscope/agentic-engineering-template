"""The `pref-extract:` commits in history: which passes have run.

Every extraction pass ends with such a commit, and `extraction.py`
derives its scope from where those commits stand.

Copier-vendored from the agentic-engineering-template guard
subtemplate — change it there, pull via `copier update`.
"""

from __future__ import annotations

import subprocess

# The commit that closes a pass, and therefore the watermark. A
# dedicated type rather than `chore(extraction):` so the watermark is a
# typed event that cannot be produced by accident — detection
# reliability is the entire reason this is a commit and not a file.
EXTRACTION_PREFIX = "pref-extract:"

# git log --grep is a POSIX BASIC regex over the whole message. Written
# literally rather than through re.escape, which emits `\-` — undefined
# in BRE, where a stray backslash-punctuation is not portably a literal.
# The prefix contains no BRE metacharacters, so only the anchor is
# needed; it pins the match to a line start so a subject matches and a
# mention inside a body does not.
_EXTRACTION_GREP = "^pref-extract:"


def run_git(*args: str) -> str:
    """Stdout of `git <args>`; raises CalledProcessError when git fails."""
    result = subprocess.run(["git", *args], capture_output=True, text=True, check=True)
    return result.stdout


def _is_shallow(root: str) -> bool:
    return run_git("-C", root, "rev-parse", "--is-shallow-repository").strip() == "true"


def _require_complete_history(root: str) -> None:
    """Refuse to derive a watermark from a truncated history.

    Deriving the watermark instead of storing it buys self-healing: a
    session merged without a pass is not lost, because the next pass
    reaches further back. That property depends entirely on the history
    being complete. Under a shallow clone the walk stops at the boundary
    and returns None — indistinguishable from "no pass has ever run",
    and wrong by however much was cut off.

    This is the normal state, not an exotic one: the grilling skill
    tells sessions to shallow-clone the store.

    Refusing rather than fetching: a `status` command that silently
    reaches the network is a surprise, and the remedy is one command the
    caller can run deliberately.
    """
    if _is_shallow(root):
        raise SystemExit(
            "refusing to derive the watermark: this is a shallow clone, so "
            "`pref-extract:` commits older than the boundary are invisible and "
            "the scope would be overstated by however much history is missing. "
            "Run `git fetch --unshallow` and try again."
        )


def _pass_commits(rev_range: str, root: str, *options: str) -> list[str]:
    """SHAs of the `pref-extract:` commits in `rev_range`, newest first.

    Exits on a shallow clone, where older passes are invisible.
    """
    _require_complete_history(root)
    grep = ("--format=%H", "--grep", _EXTRACTION_GREP)
    return run_git("-C", root, "log", *grep, *options, rev_range).split()


def last_extraction_commit(rev_range: str = "HEAD", root: str = ".") -> str | None:
    """SHA of the newest `pref-extract:` commit in `rev_range`, or None.

    None means no pass has ever run over that range, which is not an
    error state: it is what the first pass on a fresh corpus sees, and
    it is why bootstrap needs no special mode.

    That reading is only sound over a COMPLETE history, so a shallow
    clone is refused rather than reported as a bootstrap.
    """
    newest = _pass_commits(rev_range, root, "-n", "1")
    return newest[0] if newest else None


def bounding_passes(root: str = ".") -> list[str]:
    """SHAs of the passes that bound the scope at HEAD, newest first.

    A pass covers every record its history holds, so a pass that is an
    ancestor of another one adds nothing and is left out. On a single
    line of passes the newest remains; after parallel branches merged,
    one remains per branch. Empty when no pass has ever run.

    Exits on a shallow clone, as `last_extraction_commit` does.
    """
    passes = _pass_commits("HEAD", root)
    if not passes:
        return []
    independent = run_git("-C", root, "merge-base", "--independent", *passes).split()
    return [sha for sha in passes if sha in independent]
