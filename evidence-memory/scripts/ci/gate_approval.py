"""The `approval` subcommand: an allowlisted human's latest review
APPROVES the current head commit — or the PR is authored by one (#187).

A repository whose workflow sets RECORD_LANE has a second lane (#410):
a PR that only adds tier-1 records under that directory passes without
a review once the jobs RECORD_LANE_JOBS names are green on its head.
The evidence store opens it; every other PR takes the human lane.
"""

import base64
import json
import os
import time

from gate_aggregate import own_workflow_path
from gate_api import fetch, paginate
from gate_ticket import live_pr


def latest_reviews(reviews):
    """Each reviewer's latest state-bearing review, in submission order.

    COMMENTED reviews carry no verdict and are skipped; everything else
    (APPROVED, CHANGES_REQUESTED, DISMISSED) overwrites the reviewer's
    earlier entry — GitHub returns reviews chronologically, so the last
    one standing is the reviewer's current word.
    """
    current = {}
    for review in reviews:
        if review.get("state") == "COMMENTED":
            continue
        user = (review.get("user") or {}).get("login")
        if user:
            current[user] = review
    return current


def approval_violations(reviews, approvers, author, labels, head_sha):
    """Why the PR lacks a current human approval, and whether the
    escape held.

    The pass conditions, in order:
    - `automated` label on a bot-authored PR — the same escape as the
      ticket gate, so release and template-update PRs do not wait on a
      human click (#187 records this as a deliberate hole).
    - the PR's AUTHOR is an allowlisted approver — an author cannot
      approve their own PR, and authorship is approval by the same
      party.
    - some approver's latest review is APPROVED on the current head
      commit. An approval on an older commit is stale and named as
      such: whatever was approved is not what would merge.

    A CHANGES_REQUESTED from an approver is named explicitly — it is
    not merely "no approval", it is a standing objection.
    """
    if "automated" in labels and str(author).endswith("[bot]"):
        return [], True
    if author in approvers:
        return [], False

    problems = []
    stale = []
    for user, review in latest_reviews(reviews).items():
        if user not in approvers:
            continue
        state = review.get("state")
        if state == "APPROVED":
            if review.get("commit_id") == head_sha:
                return [], False
            stale.append(
                f"approval by {user} is stale — it approved "
                f"{str(review.get('commit_id'))[:7]}, the head is now "
                f"{str(head_sha)[:7]}; re-approve the current state"
            )
        elif state == "CHANGES_REQUESTED":
            problems.append(
                f"{user} requested changes — address them or have the review dismissed"
            )
    problems.extend(stale)
    if not problems:
        problems.append(
            "no approving review from an allowlisted human "
            f"({'/'.join(sorted(approvers)) or 'none configured'}) — "
            "an approver clicks Approve, or authors the PR"
        )
    return problems, False


def record_lane_refusals(files, tiers, lane_dir):
    """Why this PR is not one for the record lane (#410).

    Params:
    - files: the PR's changed files as the API lists them, each a
      dict with `filename` and `status` (`added`, `modified`,
      `removed`, `renamed`, ...).
    - tiers: the `tier` of each added file under `lane_dir` at the
      head, by filename; None when the file could not be read as a
      record.
    - lane_dir: the records directory, with its trailing slash.

    Returns [] when every changed path is an added file under
    `lane_dir` and every one of them is a tier-1 record; otherwise one
    line per reason the PR waits for a human.
    """
    if not files:
        return [f"the PR adds no record under {lane_dir}"]
    refusals = []
    for changed in files:
        name = changed["filename"]
        status = changed["status"]
        if not name.startswith(lane_dir):
            refusals.append(f"{name} is outside {lane_dir}")
            continue
        if status != "added":
            refusals.append(f"{name} is {status}; the lane takes only added records")
            continue
        tier = tiers.get(name)
        # `True == 1` in Python, and the guard refuses a boolean tier.
        if isinstance(tier, bool) or tier != 1:
            refusals.append(
                f"{name} is tier {tier}; only a tier-1 record merges without "
                "a human, a tier-2 record keeps its review (#103)"
            )
    return refusals


def lane_job_verdict(required, jobs):
    """(pending, failures) of the jobs the record lane requires green.

    Params:
    - required: the job names that must have succeeded on the head.
    - jobs: every job of the newest run of each PR workflow on the
      head, the gate's own run included.

    Returns two lists of lines: the required jobs not yet concluded or
    not yet started, and the required jobs that concluded with
    anything but success.
    """
    pending, failures = [], []
    for name in required:
        matching = [job for job in jobs if job.get("name") == name]
        if not matching:
            pending.append(f"job '{name}' has no run on this head yet")
            continue
        for job in matching:
            if job.get("status") != "completed":
                pending.append(f"job '{name}' is {job.get('status')}")
            elif job.get("conclusion") != "success":
                failures.append(f"job '{name}' concluded {job.get('conclusion')}")
    return pending, failures


def head_tiers(files, lane_dir, repo, sha, token):
    """The `tier` of each added file under `lane_dir`, read at the head.

    Returns {filename: tier}, the tier None when the file is not a JSON
    object or carries no tier.

    DECISION: a file that does not parse as a record yields None, not an
    error. The lane then refuses it and the PR takes the human lane,
    where an approver can still pass it; an error here would leave the
    job red under any approval. The guard names the parse failure.
    """
    tiers = {}
    for changed in files:
        name = changed["filename"]
        if changed["status"] != "added" or not name.startswith(lane_dir):
            continue
        blob = fetch(f"/repos/{repo}/contents/{name}?ref={sha}", token)
        raw = base64.b64decode(blob["content"])
        try:
            record = json.loads(raw)
        except ValueError:
            record = None
        tiers[name] = record.get("tier") if isinstance(record, dict) else None
    return tiers


def head_jobs(repo, sha, token):
    """Every job of the newest run of each PR workflow on `sha`.

    The gate's own workflow is read from its own run, job by job, as the
    aggregate does: its run cannot complete while this job is inside it,
    and on a review event it is invisible to a listing filtered to
    `event=pull_request`.
    """
    own_run = int(os.environ["GITHUB_RUN_ID"])
    own_path = own_workflow_path(os.environ["GITHUB_WORKFLOW_REF"], repo)
    listed = paginate(
        f"/repos/{repo}/actions/runs?head_sha={sha}&event=pull_request",
        token,
        "workflow_runs",
    )
    newest = {}
    for run in sorted(listed, key=lambda r: r["id"]):
        newest[run["path"]] = run
    run_ids = [run["id"] for path, run in newest.items() if path != own_path]
    run_ids.append(own_run)
    jobs = []
    for run_id in run_ids:
        jobs.extend(
            paginate(f"/repos/{repo}/actions/runs/{run_id}/jobs", token, "jobs")
        )
    return jobs


def record_lane(pr, lane_dir, repo, token):
    """Why `pr` waits for a human; [] when the record lane passes it.

    Judges the paths and tiers first, then waits for the jobs named in
    RECORD_LANE_JOBS to conclude on the head, polling every 15 seconds
    until CI_OK_TIMEOUT (the aggregate's own limit) runs out. A job
    still pending at the timeout is a refusal, never a pass.
    """
    sha = pr["head"]["sha"]
    files = paginate(f"/repos/{repo}/pulls/{pr['number']}/files", token)
    refusals = record_lane_refusals(
        files, head_tiers(files, lane_dir, repo, sha, token), lane_dir
    )
    if refusals:
        return refusals
    required = os.environ["RECORD_LANE_JOBS"].split()
    deadline = time.monotonic() + int(os.environ.get("CI_OK_TIMEOUT", "1500"))
    while True:
        pending, failures = lane_job_verdict(required, head_jobs(repo, sha, token))
        if failures:
            return failures
        if not pending:
            return []
        if time.monotonic() > deadline:
            return [f"still pending at the gate's timeout: {line}" for line in pending]
        print("record lane waiting:", "; ".join(pending))
        time.sleep(15)


def approvers_config():
    """The central approvers file — required, never defaulted (#144).

    An empty list is as loud as a missing file: a gate that waved
    through every PR because nobody was listed would read absence as
    approval.
    """
    with open(os.environ["MERGE_APPROVERS"], encoding="utf-8") as handle:
        approvers = json.load(handle)["approvers"]
    if not approvers or not all(isinstance(a, str) and a for a in approvers):
        raise ValueError(
            f"{os.environ['MERGE_APPROVERS']} lists no approvers — "
            "name at least one human login"
        )
    return approvers


def run_approval():
    token = os.environ["GH_TOKEN"]
    repo = os.environ["GITHUB_REPOSITORY"]
    with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as handle:
        event = json.load(handle)
    pr = live_pr(event["pull_request"], token)
    # DECISION:FALLBACK: RECORD_LANE unset → no record lane; the human
    # lane alone judges, as it does in every repository but an evidence
    # store. The log says "record lane: off". Covered by
    # test_run_without_a_record_lane_reads_no_files.
    lane_dir = os.environ.get("RECORD_LANE")
    if lane_dir:
        refusals = record_lane(pr, lane_dir, repo, token)
        if not refusals:
            print(
                f"record lane: every change adds a tier-1 record under "
                f"{lane_dir} and {os.environ['RECORD_LANE_JOBS']} succeeded "
                "on this head; no review needed (#410)."
            )
            return 0
        print("human lane: the record lane does not take this PR —")
        for refusal in refusals:
            print(f"  {refusal}")
    else:
        print("record lane: off in this repository.")
        print("human lane: an allowlisted human approves this head.")
    reviews = paginate(f"/repos/{repo}/pulls/{pr['number']}/reviews", token)
    problems, escaped = approval_violations(
        reviews,
        approvers_config(),
        pr["user"]["login"],
        [label["name"] for label in pr.get("labels", [])],
        pr["head"]["sha"],
    )
    if escaped:
        print("automated escape: bot-authored PR carries the automated label.")
        return 0
    for problem in problems:
        print(f"::error::{problem}")
    if not problems:
        print("A current human approval covers this head.")
    return 1 if problems else 0
