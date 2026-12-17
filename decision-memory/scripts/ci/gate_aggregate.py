"""The `aggregate` subcommand (#137, #406): every job of every
pull_request-triggered workflow on this head SHA succeeded — written on
the head as the commit status `ci-ok`, the one required context.

ci-verdict.yml runs it each time a workflow run at a PR head is
requested or completes. It judges once and ends: the completion of the
last run starts it again, so no runner waits for the others (#406).
"""

import base64
import os

import yaml

from gate_api import SERVER, fetch, paginate, post_json

CONTEXT = "ci-ok"
WORKFLOWS = ".github/workflows"
# GitHub refuses a status whose description runs past 140 characters.
DESCRIPTION_LIMIT = 140
# The conclusion of a run that GitHub holds until a maintainer approves
# it, as it does a first-time contributor's fork: the run has no jobs.
HELD = "action_required"


def triggers_of(doc):
    """The `on:` mapping of a parsed workflow. YAML 1.1 reads bare
    `on` as boolean True, so both spellings are looked up."""
    if not isinstance(doc, dict):
        return {}
    on = doc.get("on", doc.get(True, {}))
    if isinstance(on, str):
        return {on: None}
    if isinstance(on, list):
        return {name: None for name in on}
    return on if isinstance(on, dict) else {}


def expects_pr_run(text):
    """Does this workflow produce a run for every PR head SHA?

    True when it triggers on pull_request with default types or an
    explicit list containing `synchronize` — anything narrower (say
    `[opened]`) has no run for later pushes, so no run can be awaited.
    """
    triggers = triggers_of(yaml.safe_load(text))
    if "pull_request" not in triggers:
        return False
    spec = triggers["pull_request"] or {}
    types = spec.get("types") if isinstance(spec, dict) else None
    return types is None or "synchronize" in types


def aggregate_verdict(expected, runs, jobs_of):
    """(pending, failures) over the expected workflows' newest runs.

    A run is green by its own conclusion of success alone, with at least
    one job, and every job a success. A run held for approval, as GitHub
    holds a first-time contributor's fork, has completed with the
    conclusion `action_required` and no jobs: it is pending, first in
    the list, until it is approved and runs. A run with any other
    conclusion is a failure, whatever its jobs say: a run cut off before
    its jobs started shows none of them red. A newer run of the same
    workflow supersedes it, since `runs` holds the newest run alone.

    A workflow with no run is pending while any expected run at the head
    is unfinished or held: the first events at a head arrive before
    every run exists, and that run's completion judges again. Once every
    expected run is completed, no completion is left to judge again, so
    a workflow still without a run is a failure: a paths or branches
    filter that does not match is the likely reason. A later run at the
    head judges again (#406).

    A completed job with any conclusion but success is a failure: a job
    that was cancelled or skipped did not pass, and a gate that shrugged
    there would read absence as health.
    """
    unfinished = any(
        runs[path]["status"] != "completed" or runs[path].get("conclusion") == HELD
        for path in expected
        if path in runs
    )
    held, pending, failures = [], [], []
    for path in expected:
        run = runs.get(path)
        if run is None and unfinished:
            pending.append(f"{path}: no run for this head SHA yet")
            continue
        if run is None:
            failures.append(
                f"{path}: no run for this head SHA, and no run left to start "
                "one; a paths or branches filter likely skipped it"
            )
            continue
        if run["status"] != "completed":
            pending.append(f"{path}: run {run['id']} is {run['status']}")
            continue
        conclusion = run.get("conclusion")
        if conclusion == HELD:
            held.append(
                f"{path}: run {run['id']} is held: the runs at this head wait "
                "for approval"
            )
            continue
        failures.extend(run_failures(path, run, conclusion, jobs_of(run["id"])))
    return held + pending, failures


def run_failures(path, run, conclusion, jobs):
    """The failures of one completed, unheld run of the workflow `path`.

    Returns one item per job whose conclusion is not success. A run that
    did not succeed while no job says why, or a run without jobs, gives
    one item that names the run's own conclusion instead. Returns [] for
    a green run.
    """
    failures = [
        f"{path}: job '{job['name']}' concluded {job['conclusion']}"
        for job in jobs
        if job["conclusion"] != "success"
    ]
    if failures:
        return failures
    if conclusion != "success":
        return [f"{path}: run {run['id']} concluded {conclusion}"]
    if not jobs:
        return [f"{path}: run {run['id']} concluded success with no jobs"]
    return []


def newest_runs(listed):
    """The newest run per workflow path among `listed`, keyed by path.

    A head collects several runs of one workflow: a review re-runs the
    CI gate under pull_request_review, and a concurrency group cancels
    the run it replaces. The run with the highest id holds the live
    verdict, whatever event produced it. Returns {} for no runs.
    """
    runs = {}
    for run in sorted(listed, key=lambda r: r["id"]):
        runs[run["path"]] = run
    return runs


def expected_workflows(repo, sha, token):
    """The PR workflows of the head under judgement, read from the head.

    A workflow_run fires on the default branch and checks that branch
    out, so the files on disk are not the head's. From those files a
    verdict would await forever a workflow that the head removed, and
    never await one that the head added. The contents API at the head
    SHA serves the head itself. Returns the paths, sorted.
    """
    expected = []
    for entry in fetch(f"/repos/{repo}/contents/{WORKFLOWS}?ref={sha}", token):
        if not entry["name"].endswith((".yml", ".yaml")):
            continue
        blob = fetch(f"/repos/{repo}/contents/{entry['path']}?ref={sha}", token)
        text = base64.b64decode(blob["content"]).decode("utf-8")
        if expects_pr_run(text):
            expected.append(entry["path"])
    return sorted(expected)


def head_verdict(repo, sha, expected, token):
    """(pending, failures) over the newest runs of `expected` at `sha`.

    Every run at the head counts, whatever event produced it: the
    review's own run of the CI gate holds the live verdict once a review
    lands. See `aggregate_verdict` for what each list holds.
    """
    listed = paginate(
        f"/repos/{repo}/actions/runs?head_sha={sha}", token, "workflow_runs"
    )

    def jobs_of(run_id):
        return paginate(f"/repos/{repo}/actions/runs/{run_id}/jobs", token, "jobs")

    return aggregate_verdict(expected, newest_runs(listed), jobs_of)


def shorten(text):
    """`text` cut to the description GitHub accepts, marked with `…`."""
    if len(text) <= DESCRIPTION_LIMIT:
        return text
    return text[: DESCRIPTION_LIMIT - 1] + "…"


def commit_status(pending, failures):
    """The `ci-ok` status that a verdict writes on the head.

    Returns {"state", "description"}: "failure" when any job failed or
    a workflow got no run, whatever is still pending, since a later run
    cannot undo a red job of another workflow; "pending" when a run is
    still to come or in flight; "success" otherwise. The description names the first item
    and how many more there are, cut to what GitHub accepts.
    """
    if failures:
        state, items = "failure", failures
    elif pending:
        state, items = "pending", pending
    else:
        return {
            "state": "success",
            "description": "Every job of every PR workflow succeeded.",
        }
    description = items[0]
    if len(items) > 1:
        description += f" (+{len(items) - 1} more)"
    return {"state": state, "description": shorten(description)}


def run_aggregate():
    """Judge the head once and write the verdict on it as `ci-ok`.

    Returns 0 on every verdict: the status carries it, and this run
    sits on the default branch's commit, where a red job would mark
    that commit instead of the head. An API refusal propagates as
    `urllib.error.HTTPError` and fails the job, since no verdict was
    written then.
    """
    token = os.environ["GH_TOKEN"]
    repo = os.environ["GITHUB_REPOSITORY"]
    sha = os.environ["HEAD_SHA"]
    run_url = f"{SERVER}/{repo}/actions/runs/{os.environ['GITHUB_RUN_ID']}"

    expected = expected_workflows(repo, sha, token)
    print("Aggregating:", ", ".join(expected))
    pending, failures = head_verdict(repo, sha, expected, token)
    for failure in failures:
        print(f"::error::{failure}")
    for item in pending:
        print(f"pending: {item}")

    status = commit_status(pending, failures)
    post_json(
        f"/repos/{repo}/statuses/{sha}",
        {**status, "context": CONTEXT, "target_url": run_url},
        token,
    )
    print(f"{CONTEXT} on {sha[:7]}: {status['state']} — {status['description']}")
    return 0
