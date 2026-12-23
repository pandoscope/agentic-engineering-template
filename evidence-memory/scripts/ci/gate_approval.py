"""The `approval` subcommand: an allowlisted human's latest review
APPROVES the current head commit — or the PR is authored by one (#187),
or it is a decision store's session PR (#446) whose commits and whose
diff as a whole stay within the session flow (#449).

The merge bot (`gate_merge.py`) asks the same question before it merges
(#454), so the verdict stands apart from the job: `approval_problems`.
"""

import json
import os

from gate_api import paginate
from gate_session import diff_violation, flow_violation
from gate_ticket import live_pr

# The most files the REST API lists for one commit, or for one pull request.
MAX_FILES = 3000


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


def session_exempt(pr, prefix):
    """Is this PR one that `prefix` can exempt from the approval (#446)?

    What it changes decides whether it is exempt
    (`session_violation`).

    Params:
    - pr: the pull request as the REST API returns it; read are
      `head.ref`, `head.repo.full_name` and `base.repo.full_name`.
    - prefix: the branch prefix of the PRs that need no approving
      review, `session/` in a decision store; "" exempts nothing.

    Returns True when `prefix` is non-empty, the head branch starts
    with it, and the head branch lives in the base repository. Returns
    False otherwise: a fork's branch is no session's branch, whatever
    its name.
    """
    if not prefix:
        return False
    if not pr["head"]["ref"].startswith(prefix):
        return False
    head_repo = pr["head"].get("repo") or {}
    return head_repo.get("full_name") == pr["base"]["repo"]["full_name"]


def session_violation(repo, pr, token):
    """Why the session PR `pr` is not exempt from the approval, or None.

    Reads the PR's commits, each commit's files and the files of the PR's
    diff to its base branch from the API, and the flow file that
    SESSION_FLOW names. Judges the commits one by one
    (`gate_session.flow_violation`) and the diff as a whole
    (`gate_session.diff_violation`); the reason names what each found. A
    list that the API cut short is a reason of its own: what it left out
    was never judged.

    Raises KeyError when SESSION_FLOW is unset and FileNotFoundError
    when it names no file: a store that exempts a branch must say what
    the branch may change.
    """
    with open(os.environ["SESSION_FLOW"], encoding="utf-8") as handle:
        flow = json.load(handle)
    listed = paginate(f"/repos/{repo}/pulls/{pr['number']}/commits", token)
    if len(listed) != pr["commits"]:
        return (
            f"the API lists {len(listed)} of {pr['commits']} commits of this "
            "pull request, so the session flow cannot be checked"
        )
    commits = []
    for entry in listed:
        files = paginate(f"/repos/{repo}/commits/{entry['sha']}", token, "files")
        if len(files) >= MAX_FILES:
            return (
                f"commit {entry['sha'][:7]} changes {len(files)} files or more, "
                "past what the API lists, so the session flow cannot be checked"
            )
        commits.append(
            {
                "sha": entry["sha"],
                "message": entry["commit"]["message"],
                "parents": entry["parents"],
                "files": files,
            }
        )
    diff = paginate(f"/repos/{repo}/pulls/{pr['number']}/files", token)
    if len(diff) >= MAX_FILES:
        return (
            f"this pull request changes {len(diff)} files or more, past what "
            "the API lists, so the session flow cannot be checked"
        )
    reasons = [flow_violation(commits, flow), diff_violation(diff, flow)]
    return "; ".join(reason for reason in reasons if reason) or None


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


def approval_problems(repo, pr, token):
    """Why `pr` may not merge without a further approval, one sentence
    each; an empty list when a current approval covers its head, or when
    it needs none.

    `pr` is the pull request as `GET /pulls/{n}` returns it. The
    approvers, the exempt branch prefix and the flow file come from
    MERGE_APPROVERS, APPROVAL_EXEMPT_HEAD_PREFIX and SESSION_FLOW.
    Prints why a pull request passes.
    """
    # DECISION: an unset prefix exempts nothing. Only a decision store
    # renders it (ci-ok.yml), so a template repo and an evidence store
    # keep the approval on every branch without saying anything (#446).
    prefix = os.environ.get("APPROVAL_EXEMPT_HEAD_PREFIX", "")
    outside_flow = None
    if session_exempt(pr, prefix):
        outside_flow = session_violation(repo, pr, token)
        if outside_flow is None:
            print(
                f"{pr['head']['ref']} is a session branch of this decision "
                "store and its changes stay within the session flow: it needs "
                "no approving review; the merge bot merges it once it is no "
                "draft and every other job succeeded (#446, #449)."
            )
            return []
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
        return []
    if problems and outside_flow:
        problems.insert(
            0, f"this session pull request needs an approving review: {outside_flow}"
        )
    if not problems:
        print("A current human approval covers this head.")
    return problems


def run_approval():
    token = os.environ["GH_TOKEN"]
    with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as handle:
        event = json.load(handle)
    pr = live_pr(event["pull_request"], token)
    problems = approval_problems(os.environ["GITHUB_REPOSITORY"], pr, token)
    for problem in problems:
        print(f"::error::{problem}")
    return 1 if problems else 0
