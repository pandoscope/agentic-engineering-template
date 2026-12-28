"""The merge bot's world, as the tests of `gate_merge` wire it up.

`wire` stands up a private, switched-on repository whose API answers
from the test's lists; the merge tests and the ticket-closing tests of
the bot share it.
"""

import base64
import json
import urllib.error

from tests.gate_support import ROOT, gate_merge

KEYWORDS_PATH = (
    ROOT
    / "template"
    / "{% if agentic_forge == 'github' %}.github{% endif %}"
    / "reference-keywords.json"
)


def pr(number, sha="abc", state="open", draft=False, author="pando-ramet", labels=()):
    return {
        "number": number,
        "state": state,
        "draft": draft,
        "head": {"sha": sha},
        "user": {"login": author},
        "labels": [{"name": name} for name in labels],
    }


def contents(path):
    """The head's `.github/workflows` as the contents API serves it."""
    return {
        "name": "ci.yml",
        "path": ".github/workflows/ci.yml",
        "content": base64.b64encode(b"on:\n  pull_request:\njobs: {}\n").decode(),
        "encoding": "base64",
    }


def wire(
    monkeypatch,
    tmp_path,
    runs,
    jobs,
    merged,
    files=None,
    body="",
    issues=None,
    advisory=None,
):
    """Wire up a private, switched-on repo. Its head carries `files`
    (default: one PR workflow), its checkout carries the advisory list
    `advisory` (default: empty), and the API answers with `runs` and
    `jobs`. The PR at the head carries `body`; `issues` maps an issue
    path to the issue the API serves there, or to the HTTP status it
    refuses the read with. The grace wait after a merge takes no time."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".github").mkdir(exist_ok=True)
    (tmp_path / ".github" / "advisory-jobs.json").write_text(
        json.dumps({"advisory_jobs": advisory or {}})
    )
    for key, value in {
        "GH_TOKEN": "t",
        "GITHUB_REPOSITORY": "o/r",
        "HEAD_SHA": "abc",
        "REPO_PRIVATE": "true",
        "BOT_MERGE_ENABLED": "true",
        "BOT_MERGE_TIMEOUT": "0",
        "REFERENCE_KEYWORDS": str(KEYWORDS_PATH),
        "ADVISORY_JOBS": ".github/advisory-jobs.json",
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(gate_merge, "CLOSE_GRACE_SECONDS", 0)
    files = [contents(".github/workflows/ci.yml")] if files is None else files
    issues = issues or {}

    def fetch(path, token):
        if "/commits/abc/pulls" in path:
            return [pr(3), pr(4, draft=True)]
        if path == "/repos/o/r/pulls/3":
            return {**pr(3, state="closed"), "body": body, "merge_commit_sha": "m3"}
        if path in issues:
            if isinstance(issues[path], int):
                raise urllib.error.HTTPError(path, issues[path], "Refused", {}, None)
            return issues[path]
        if path.endswith("/contents/.github/workflows?ref=abc"):
            return [{k: f[k] for k in ("name", "path")} for f in files]
        for f in files:
            if path == f"/repos/o/r/contents/{f['path']}?ref=abc":
                return f
        raise AssertionError(f"unexpected fetch {path}")

    monkeypatch.setattr(gate_merge, "fetch", fetch)
    monkeypatch.setattr(
        gate_merge,
        "paginate",
        lambda path, token, key=None: runs if "actions/runs?" in path else jobs,
    )
    monkeypatch.setattr(
        gate_merge,
        "put_json",
        lambda path, body, token: merged.append((path, body)) or 200,
    )
