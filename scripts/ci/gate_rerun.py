"""The `rerun` subcommand (gate-rerun.yml, #190): stale non-green gate
runs on this head SHA are re-run in place, so a superseded red stops
blocking merge. Not one of ci-ok.yml's jobs.

gate-rerun.yml runs it each time a run of the CI gate at a pull request's
head completes. It re-runs at most one stale run and ends: the completion
of that re-run starts it again for the next, so no runner waits for a run
in flight (#434).
"""

import datetime
import os
import http.client
import urllib.error
import urllib.parse

from gate_api import paginate, post

# DECISION: the lookup's failures by class, not a bare `Exception`. The
# classes cover what the network and the body can do to a read (#397):
# OSError holds URLError, HTTPError, TimeoutError and every reset
# connection; ValueError holds a JSONDecodeError; HTTPException holds a
# body cut short. A defect in this file still ends the job loudly.
LOOKUP_FAILURES = (OSError, ValueError, http.client.HTTPException)
# The conclusion of a run that GitHub holds until a maintainer approves
# it, as it does a first-time contributor's fork: the run has no jobs.
HELD = "action_required"
# The events whose runs count at a pull request's head (#434). Mirrored
# pair, this list the authoritative side: the job `if:` of
# bot-merge.yml and gate-rerun.yml names the same events, and
# test_generate_workflows.py pins the two equal.
PR_EVENTS = ("pull_request", "pull_request_review", "pull_request_review_comment")


def pr_runs(listed):
    """The runs among `listed` that a pull request event started, in
    the order of `listed`.

    A run of another event, such as a push to the same branch, starts
    no re-run and satisfies nothing, so it is neither a run to wait for
    nor one to re-run (#434).
    """
    return [run for run in listed if run["event"] in PR_EVENTS]


def stale_gate_runs(runs, gate_path):
    """Completed non-green runs of the gate workflow, oldest first.

    A re-judge event spawns a FRESH gate run; the prior red run's check
    runs stay `failure` on the same head SHA, and required-check
    evaluation counts that stale red over the newer green (#190 —
    observed blocking #188's merge). Only re-running the old run in
    place supersedes its verdict. `skipped` already passes evaluation,
    so it is not stale. A run held for approval has not run, and a
    re-run would run a first-time contributor's code without the
    approval it waits for, so it is not stale either. Anything else
    non-success is.
    """
    return [
        run
        for run in sorted(runs, key=lambda run: run["id"])
        if run["path"] == gate_path
        and run["status"] == "completed"
        and run["conclusion"] not in ("success", "skipped", HELD)
    ]


def gate_busy(runs, gate_path):
    """Is any run of the gate workflow still queued or in flight?

    Re-running an old run while a fresh one is in progress queues into
    the same `ci-ok-<pr>` concurrency group and cancel-in-progress
    kills the fresh run — trading one stale red for another. The rerun
    therefore waits for quiet first, which is also why it lives in its
    own workflow with its own group.
    """
    return any(
        run["path"] == gate_path and run["status"] != "completed" for run in runs
    )


def moment(stamp):
    """The time of an API timestamp such as `2026-01-01T00:00:00Z`."""
    return datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def rerun_candidates(runs, gate_path):
    """The stale gate runs that a completion may re-run, oldest first.

    The newest gate run holds the live verdict and is never one: it has
    just judged live data. Every other stale run is, unless its latest
    attempt started after the newest run was last updated: that attempt
    was re-run since the newest run finished, and judged what the newest
    run judged. Each run is therefore re-run once per newest run, which
    ends the chain of re-runs that each completion starts. Returns []
    when no gate run is listed.
    """
    gate_runs = [run for run in runs if run["path"] == gate_path]
    if not gate_runs:
        return []
    newest = max(gate_runs, key=lambda run: run["id"])
    finished = moment(newest["updated_at"])
    return [
        run
        for run in stale_gate_runs(runs, gate_path)
        if run["id"] != newest["id"] and moment(run["run_started_at"]) < finished
    ]


def run_head(run):
    """The `owner:branch` a run ran on, as the pulls `head` filter takes
    it, or None when the run names no head branch or head repository.

    The head is the one way to a run's pull request once that pull
    request is closed: GitHub then reports the run's `pull_requests` as
    empty (#389, measured on skills#361's runs).
    """
    branch = run.get("head_branch")
    owner = ((run.get("head_repository") or {}).get("owner") or {}).get("login")
    if not branch or not owner:
        return None
    return f"{owner}:{branch}"


def of_closed_pull_request(run, pulls_by_head):
    """Does the run belong to a closed pull request (#389)?

    Two pull requests share a head commit when one branch is moved
    forward to another. A closed one has no approval, so its re-run
    `merge approval` and `ci-ok` go red, and GitHub shows that red on
    the open one's commit. `pulls_by_head` maps a head to every pull
    request on it, of any state, or to None when the lookup failed.
    True only when the head has pull requests and none of them is open;
    a run whose pull request cannot be determined is re-run as before.
    """
    pulls = pulls_by_head.get(run_head(run))
    return bool(pulls) and all(pull["state"] == "closed" for pull in pulls)


def pulls_on_head(repo, head, token):
    """Every pull request on one head, of any state, or None.

    DECISION:FALLBACK — missing: the pull requests on a run's head,
    when the lookup fails in any way: refused (403, 404), another HTTP
    error, a reset connection, a failed name resolution, a timeout, or
    a body that is no JSON (#397). In their place the run counts as one
    whose pull request cannot be determined, and is re-run as before
    #389. The job log is told by a `::warning::` naming the head, the
    failure and that fallback. Tests (test_gate_rerun.py):
    test_the_job_reruns_a_run_whose_pull_request_cannot_be_determined,
    test_a_lookup_that_fails_off_http_reruns_the_run,
    test_a_refused_lookup_is_named_in_the_log_with_its_fallback.
    """
    query = urllib.parse.urlencode({"head": head, "state": "all"})
    try:
        return paginate(f"/repos/{repo}/pulls?{query}", token)
    except LOOKUP_FAILURES as err:
        print(
            f"::warning::pull requests on {head} not read "
            f"({type(err).__name__}: {err}); its gate runs are "
            "re-run without the closed pull request check"
        )
        return None


def run_rerun():
    """Re-run the oldest stale red gate run once, then stop.

    This job SYNCS old runs with the gate's current verdict; it never
    judges. A rerun re-executes the gate's own jobs, which read live
    data (#159), so a red flips green only when the condition genuinely
    holds now — a still-unmet condition reruns red and keeps blocking,
    which is correct and not this job's failure. Hence exit 0 on every
    orderly path.

    One re-run per job: two at once would meet in the gate's
    `ci-ok-<pr>` concurrency group, and the second would cancel the
    first. While a gate run is in flight the job ends at once, since
    that run's completion starts it again. A refused re-run is named
    and the next candidate tried in its place.
    """
    token = os.environ["GH_TOKEN"]
    repo = os.environ["GITHUB_REPOSITORY"]
    sha = os.environ["HEAD_SHA"]
    gate_path = os.environ["GATE_WORKFLOW"]

    runs = pr_runs(
        paginate(f"/repos/{repo}/actions/runs?head_sha={sha}", token, "workflow_runs")
    )
    if gate_busy(runs, gate_path):
        print(
            f"A gate run on {sha} is in flight; its completion starts this job again."
        )
        return 0

    candidates = rerun_candidates(runs, gate_path)
    pulls_by_head = {}
    for head in sorted({run_head(run) for run in candidates} - {None}):
        pulls_by_head[head] = pulls_on_head(repo, head, token)
    for run in candidates:
        if of_closed_pull_request(run, pulls_by_head):
            print(f"leaving out run {run['id']}: its pull request is closed")
            continue
        print(f"re-running failed jobs of run {run['id']} ({run['conclusion']})")
        try:
            post(f"/repos/{repo}/actions/runs/{run['id']}/rerun-failed-jobs", token)
        except urllib.error.HTTPError as err:
            # E.g. a cancelled run with nothing rerunnable (409) —
            # note it and move on; syncing must not go red itself.
            print(f"::warning::rerun of {run['id']} refused: {err}")
            continue
        print("Its completion starts this job again for the next stale run.")
        return 0
    print(f"No stale non-green gate run left to re-run on {sha}.")
    return 0
