"""What `record.py submit` does, once a session is finished.

Copier-vendored from the agentic-engineering-template guard
subtemplate — change it there, pull via `copier update`.

Reads the records the session branch added, bumps the counter of every
rule a preference-driven record cited, and opens the PR — through
`gh pr create`, else through the forge's REST interface — or prints the
handoff when nothing in the environment can open one.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from record_confirm import bump_preference_counter, confirmations_for  # noqa: E402
from record_pass import commit_bump, read_active_set  # noqa: E402
from record_store import fail, github_slug, run_git  # noqa: E402


def session_records(repo_dir: Path, base_commit: str) -> list[dict]:
    """Every record this session branch added, read from disk."""
    added = run_git(
        repo_dir,
        "diff",
        "--name-only",
        "--diff-filter=A",
        f"{base_commit}..HEAD",
        "--",
        "decisions/",
    ).split()
    # Scoped to decisions/ deliberately: a prediction is an agent's own
    # choice, and letting one reach the counters would be the rule
    # confirming itself through a second door.
    records = []
    for name in added:
        path = repo_dir / name
        records.append(json.loads(path.read_text(encoding="utf-8")))
    if not records:
        raise fail("no records on this session branch — nothing to submit")
    return records


def _bump_cited_rule(
    repo_dir: Path,
    validator,
    rule: str,
    today: str,
    *,
    independent: bool,
) -> None:
    """Bump one cited rule's counter and commit it as ``pref-confirm``.

    Raises SystemExit, with nothing written, where
    ``record_pass.read_active_set`` refuses the active set.
    """
    if not (repo_dir / validator.PREFERENCES_SOURCE).exists():
        print(f"WARN: no {validator.PREFERENCES_SOURCE} — cannot bump {rule!r}")
        return
    data = read_active_set(repo_dir, validator)
    count = bump_preference_counter(
        data, rule, today, validator, independent=independent
    )
    if count is None:
        print(
            f"WARN: cited rule {rule!r} not found in "
            f"{validator.PREFERENCES_SOURCE} — no counter bumped "
            "(proposal?)"
        )
        return
    print(commit_bump(repo_dir, validator, data, rule, count))


def confirm_preferences(
    repo_dir: Path, records: list[dict], validator, today: str
) -> None:
    """Bump the counter of every rule a preference-driven record cited."""
    for record in records:
        if record.get("prediction_stream") != "preference-driven":
            continue
        confirmations, skipped = confirmations_for(record)
        for rule, reason in skipped:
            print(f"pref-skip: {rule} ({reason}) — no counter bumped")
        for rule, independent in confirmations:
            _bump_cited_rule(repo_dir, validator, rule, today, independent=independent)


def open_pr(branch: str, base: str, title: str, body: str) -> None:
    """Open the session's PR from ``branch`` into ``base``, as a draft.

    Tries `gh pr create`, then the forge's REST interface through
    `gh api`. Prints the PR's URL, or the handoff when neither opens it.

    The PR is a draft from its opening on: in a decision store the merge
    bot merges a ready, green session PR without an approving review,
    and the session marks it ready only when its session-end steps are
    through (#446).
    """
    url = os.environ.get("DECISION_MEMORY_URL", "")
    slug = github_slug(url)
    if slug and shutil.which("gh"):
        result = subprocess.run(
            [
                "gh",
                "pr",
                "create",
                "--repo",
                slug,
                "--head",
                branch,
                "--draft",
                "--title",
                title,
                "--body",
                body,
            ],
            capture_output=True,
            text=True,
        )
        if result.returncode == 0:
            print(result.stdout.strip())
            return
        # DECISION:FALLBACK — missing: `gh pr create`, which goes through
        # GraphQL and which a cloud session refuses. In its place: the
        # same PR through the forge's REST interface, `gh api`; where
        # that is refused too, the handoff below. The session is told on
        # stderr which call failed and why. Tests:
        # tests/test_record_submit_rest.py.
        print(
            f"gh pr create failed ({result.stderr.strip()}) — opening the PR "
            "through the REST interface.",
            file=sys.stderr,
        )
        rest = subprocess.run(
            [
                "gh",
                "api",
                "--method",
                "POST",
                f"repos/{slug}/pulls",
                "-f",
                f"title={title}",
                "-f",
                f"head={branch}",
                "-f",
                f"base={base}",
                "-f",
                f"body={body}",
                # -F, not -f: GitHub wants a JSON boolean here.
                "-F",
                "draft=true",
                "--jq",
                ".html_url",
            ],
            capture_output=True,
            text=True,
        )
        if rest.returncode == 0:
            print(rest.stdout.strip())
            return
        print(
            f"gh api POST repos/{slug}/pulls failed ({rest.stderr.strip()}) — "
            "falling back to handoff.",
            file=sys.stderr,
        )

    print()
    print("── PR handoff (managed environment / no usable gh) ──")
    print("The branch is pushed; open the PR with the tooling your")
    print("environment declares, as a draft, using exactly this title and body:")
    print()
    print(f"Title: {title}")
    print("Body:")
    print(body)
