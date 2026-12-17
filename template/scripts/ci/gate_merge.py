"""The `merge` subcommand (bot-merge.yml, agentic-engineering-template#260):
the release bot merges a private repo's PR once the `ci-ok` job of its
CI gate run succeeded. Not one of ci-ok.yml's jobs.

bot-merge.yml runs it each time a run of the CI gate completes. It
judges that run once and ends: the gate's `ci-ok` job already waited
for every other PR workflow, so no runner of the bot waits too (#434).

Ruled on pandoscope/meta#132. GitHub Free enforces no rulesets on a
private repo. There ci-ok is advisory and the merge button works on
red. Repository permissions still hold, so the plan uses them: no human
holds write to main, and this job, acting as the bot, is the one path
in. The job takes the verdict of the gate run's `ci-ok` job, which
judges live data with the aggregate. It never fabricates green: a PR
that the gate rejects stays open.

After a merge the job closes the tickets of this repository that the
PR's body closes (#386): GitHub left them open on merges by the bot.
"""

import os
import time
import urllib.error
import urllib.parse

from gate_api import fetch, paginate, patch_json, post_json, put_json
from gate_rerun import HELD, PR_EVENTS, run_head
from gate_ticket import closing_refs, reference_config

SWITCH = "BOT_MERGE_ENABLED"
# Mirrored pair, ci-ok.yml the authoritative side: the name that the CI
# gate gives its aggregate job. test_gate_workflows.py pins the two
# equal.
GATE_JOB = "ci-ok"
PERMISSIONS = "contents: write and pull_requests: write"
# DECISION:SCOPE — #386 asks for the tickets "still open a few seconds
# after the merge"; five seconds is the reading taken. A ticket that
# GitHub closes later gets a second close, which changes nothing.
CLOSE_GRACE_SECONDS = 5
# The answers that mean the bot's token may not read or close a ticket.
REFUSED = (401, 403, 404)


def eligibility(repo_private, switch):
    """Why the bot does not merge in this repository, or None.

    Two conditions hold the bot back, and each names itself, so a run
    that does nothing says which one held it. First, the repository
    must be private: a public repo keeps its rulesets, and this job
    must never double as a second gate there. Second, the org variable
    BOT_MERGE_ENABLED must be "true": meta's credential sync sets it on
    exactly the private repos that need branch protection, and excludes
    session-memory there by name.
    """
    if str(repo_private).lower() != "true":
        return "repository is public — rulesets gate it, the bot does not merge here"
    if str(switch).lower() != "true":
        return f"{SWITCH} is not 'true' — the bot does not merge in this repository"
    return None


def gate_verdict(run, jobs_of):
    """Why the CI gate run `run` lets no pull request merge, or None.

    `jobs_of` maps a run id to the jobs of that run's latest attempt.
    Returns None when a pull request event started `run`, the run has
    completed and its `ci-ok` job succeeded. Otherwise returns why not:
    a run of another event, a run still in flight (its completion starts
    the bot again), a run held for approval, which has no jobs, or a
    `ci-ok` job that is missing or did not succeed. Reads no job of a
    run that the first three hold back.
    """
    if run["event"] not in PR_EVENTS:
        return (
            f"gate run {run['id']} was started by {run['event']}, not by a pull "
            "request event"
        )
    if run["status"] != "completed":
        return (
            f"gate run {run['id']} is {run['status']}; its completion starts "
            "the bot again"
        )
    if run["conclusion"] == HELD:
        return f"gate run {run['id']} is held: the runs at this head wait for approval"
    verdicts = [
        job["conclusion"] for job in jobs_of(run["id"]) if job["name"] == GATE_JOB
    ]
    if not verdicts:
        return f"gate run {run['id']} has no {GATE_JOB} job"
    if any(conclusion != "success" for conclusion in verdicts):
        return f"{GATE_JOB} of gate run {run['id']} concluded {', '.join(map(str, verdicts))}"
    return None


def pull_request_of(pulls, run):
    """(pull request, None) for the one pull request that `run` judged,
    or (None, why not).

    `pulls` are the pull requests on the run's head branch, as the API
    lists them. The run's pull request is the one open pull request
    there; another pull request on the same commit sits on another
    branch and is not `run`'s (#434). Returns why not when no pull
    request there is open, when several are, since the run does not say
    which of them it judged, when it is a draft, since the author said
    "not yet", or when its head moved on from the commit `run` judged:
    the gate run of the new head judges that one.
    """
    head = run_head(run)
    open_pulls = [pr for pr in pulls if pr["state"] == "open"]
    if not open_pulls:
        return None, f"no open pull request has the head {head}"
    if len(open_pulls) > 1:
        numbers = ", ".join(f"#{pr['number']}" for pr in open_pulls)
        return None, (
            f"{numbers} are open on the head {head}, and the gate run does not "
            "say which one it judged"
        )
    [pr] = open_pulls
    if pr["draft"]:
        return None, f"#{pr['number']} is a draft"
    judged = run["head_sha"]
    current = pr["head"]["sha"]
    if current != judged:
        return None, (
            f"#{pr['number']} moved on to {current[:7]}; gate run {run['id']} "
            f"judged {judged[:7]}"
        )
    return pr, None


def open_tickets(issues):
    """The tickets among `issues` that are still open.

    `issues` maps a ticket, as owner/repo#n, to the issue the API
    serves for it. Returns those whose state is "open", sorted; a
    ticket that GitHub or a person already closed is left alone.
    """
    # DECISION:SCOPE — the issues API serves a pull request under its
    # number too, and a close there closes the PR. GitHub's closing
    # keywords close issues only, so a PR named as a ticket stays open.
    return sorted(
        ticket
        for ticket, issue in issues.items()
        if issue["state"] == "open" and "pull_request" not in issue
    )


def closing_comment(pr_ref, merge_ref):
    """The one comment on a ticket that the bot closes.

    `pr_ref` is the merged PR as owner/repo#n, `merge_ref` its merge
    commit as owner/repo@sha; both autolink in any repository. Returns
    the comment's Markdown body.
    """
    return (
        f"Closed by the merge bot: {pr_ref} names this ticket with a closing "
        f"keyword and merged as {merge_ref}."
    )


def refusal_line(ticket, pr_ref, status):
    """The log line for a ticket that the bot may not read or close.

    `ticket` is owner/repo#n, `pr_ref` the merged PR, `status` the HTTP
    status of the refusal. Returns one `::error::` line that names the
    ticket, the PR and the permission the token lacks on the ticket's
    repository, before the status.
    """
    ticket_repo = ticket.rpartition("#")[0]
    return (
        f"::error::{ticket} stays open after the merge of {pr_ref} — a missing "
        f"permission: the release bot needs issues: write on {ticket_repo} "
        f"(HTTP {status})."
    )


def same_repository(name, repo):
    """Whether `name` and `repo`, each owner/repo, name one repository.

    GitHub compares owner and repository names without regard to letter
    case, so `Owner/Repo` and `owner/repo` name the same repository
    (#416). Returns True when they do, False otherwise.
    """
    # DECISION:SCOPE — GitHub folds letter case of ASCII names only, and
    # owner and repository names are ASCII, so lower() matches it.
    return name.lower() == repo.lower()


def split_by_repository(tickets, repo):
    """Split `tickets`, each owner/repo#n, by whether `repo` holds them.

    A ticket belongs to `repo` when `same_repository` says so, in any
    letter case (#416). Returns a pair of sorted lists without
    duplicates: the tickets of `repo`, spelled as `repo` spells it, which
    the bot closes, and the tickets of every other repository, spelled
    as given, which it leaves open.
    """
    own = set()
    foreign = set()
    for ticket in tickets:
        ticket_repo, _, number = ticket.rpartition("#")
        if same_repository(ticket_repo, repo):
            own.add(f"{repo}#{number}")
        else:
            foreign.add(ticket)
    return sorted(own), sorted(foreign)


def foreign_line(ticket, pr_ref, repo):
    """The log line for a ticket of another repository.

    `ticket` is owner/repo#n outside `repo`, `pr_ref` the merged PR.
    Returns one `::warning::` line that names the ticket and says that
    the merge bot closes tickets of its own repository only.
    """
    return (
        f"::warning::{ticket} stays open after the merge of {pr_ref}: the "
        f"merge bot closes tickets of its own repository {repo} only."
    )


def issue_path(ticket):
    """The API path of `ticket`, given as owner/repo#n."""
    ticket_repo, _, number = ticket.rpartition("#")
    return f"/repos/{ticket_repo}/issues/{number}"


def close_tickets(repo, number, token, config):
    """Close the tickets that the merged PR `number` closes (#386).

    GitHub left such tickets open on merges by the bot, for a cause no
    session can read, so the bot does not rely on GitHub's own close.
    It reads the PR's body live and takes the tickets of its closing
    keywords, as the ticket gate defines them in `config`. A ticket of
    another repository gets one `foreign_line` and stays open: the
    bot's token is minted for `repo` only. After a grace wait the bot
    closes each ticket of `repo` still open as completed, with one
    comment. Returns 0 when every ticket of `repo` is closed or was
    already, 1 when a read or close was refused: each refused ticket
    then has one `refusal_line` in the log, and the merge stands.

    Raises `urllib.error.HTTPError` on any status other than 401, 403
    or 404, since no permission explains it.
    """
    pr = fetch(f"/repos/{repo}/pulls/{number}", token)
    pr_ref = f"{repo}#{number}"
    tickets, foreign = split_by_repository(
        closing_refs(pr.get("body"), config, repo), repo
    )
    for ticket in foreign:
        print(foreign_line(ticket, pr_ref, repo))
    if not tickets:
        return 0
    merge_ref = f"{repo}@{pr['merge_commit_sha']}"
    time.sleep(CLOSE_GRACE_SECONDS)

    issues = {}
    refused = []
    for ticket in tickets:
        try:
            issues[ticket] = fetch(issue_path(ticket), token)
        except urllib.error.HTTPError as error:
            if error.code not in REFUSED:
                raise
            refused.append((ticket, error.code))
            continue
        if issues[ticket]["state"] != "open":
            print(f"{ticket} is already closed — left alone.")

    for ticket in open_tickets(issues):
        path = issue_path(ticket)
        # DECISION:IRREV — the bot closes tickets of its own repository
        # as the release bot. The close comes before the comment, so a
        # refused close never leaves a comment that claims a close.
        try:
            patch_json(path, {"state": "closed", "state_reason": "completed"}, token)
            post_json(
                f"{path}/comments", {"body": closing_comment(pr_ref, merge_ref)}, token
            )
        except urllib.error.HTTPError as error:
            if error.code not in REFUSED:
                raise
            refused.append((ticket, error.code))
            continue
        print(f"Closed {ticket}, which {pr_ref} closes.")

    for ticket, status in sorted(refused):
        print(refusal_line(ticket, pr_ref, status))
    return 1 if refused else 0


def run_merge():
    """Merge the pull request of the CI gate run GATE_RUN_ID once that
    run's `ci-ok` job succeeded at the pull request's head.

    Judges the run once. Returns 0 on every orderly path: a red `ci-ok`
    is the gate's verdict, not this job's failure, and a run still in
    flight is judged again when it completes. Returns 1 when a read, the
    merge or a ticket's close was refused for a missing permission; the
    log names the permission.
    """
    token = os.environ["GH_TOKEN"]
    repo = os.environ["GITHUB_REPOSITORY"]
    run_id = os.environ["GATE_RUN_ID"]
    reason = eligibility(os.environ.get("REPO_PRIVATE", ""), os.environ.get(SWITCH, ""))
    if reason:
        print(f"Not merging: {reason}.")
        return 0
    # DECISION:IFACE — the merge verb now requires REFERENCE_KEYWORDS.
    # It is read before any merge: without the keyword file the bot
    # cannot tell which tickets a merge closes (#386).
    config = reference_config()

    def jobs_of(gate_run_id):
        return paginate(f"/repos/{repo}/actions/runs/{gate_run_id}/jobs", token, "jobs")

    # The run is read live, not from the event: a re-run since the
    # completion that started the bot has put it back in flight.
    try:
        run = fetch(f"/repos/{repo}/actions/runs/{run_id}", token)
        reason = gate_verdict(run, jobs_of)
    except urllib.error.HTTPError as error:
        # Reading runs and jobs needs actions: read on the app token.
        # Without it GitHub answers 403; name the permission (#280).
        if error.code != 403:
            raise
        print(
            "::error::Reading the gate run was refused — a missing "
            "permission: the release bot needs actions: read on this "
            f"repository (HTTP {error.code})."
        )
        return 1
    if reason:
        print(f"Not merging: {reason}.")
        return 0

    head = run_head(run)
    if head is None:
        print(f"Not merging: gate run {run_id} names no head branch to find its PR by.")
        return 0
    query = urllib.parse.urlencode({"head": head, "state": "open"})
    pr, reason = pull_request_of(paginate(f"/repos/{repo}/pulls?{query}", token), run)
    if reason:
        print(f"Not merging: {reason}.")
        return 0

    number = pr["number"]
    sha = run["head_sha"]
    try:
        # The sha makes GitHub refuse the merge if the head moved on
        # after the bot read it.
        status = put_json(
            f"/repos/{repo}/pulls/{number}/merge",
            {"merge_method": "merge", "sha": sha},
            token,
        )
    except urllib.error.HTTPError as error:
        # A refused merge is the bot's own failure, not the gate's
        # verdict: the token lacks a permission, or the PR changed
        # under us. The message names the permission first (#260).
        print(
            f"::error::Merge of #{number} refused — a missing permission: the "
            f"release bot needs {PERMISSIONS} on this repository "
            f"(HTTP {error.code})."
        )
        return 1
    print(f"Merged #{number} at {sha[:7]} (HTTP {status}).")
    return close_tickets(repo, number, token, config)
