"""What a decision store's session pull request may change without an
approving review (#449).

The store's flow file (`.github/session-flow.json`) lists the commit
kinds of the session-end flow and what each kind may change; the
recorder writes its commits from the same file. This module judges a
pull request's commits, and its diff as a whole, against it, over plain
data and without a network: `gate_approval.py` reads both.
"""

import re

# How the flow file spells what a commit did to a file, per status of
# the REST API. A rename is judged as a deletion and an addition; a
# status not listed here is allowed to no kind.
ACTIONS = {
    "added": "add",
    "copied": "add",
    "modified": "change",
    "changed": "change",
    "removed": "delete",
}


def subject_of(commit):
    """The first line of the commit's message, "" for an empty message."""
    return commit["message"].partition("\n")[0]


def kind_of(subject, kinds):
    """The kind in `kinds` that `subject` is written as, or None.

    A subject is of a kind when it starts with the kind's name, with a
    scope in parentheses exactly where the kind's subject has one, then
    a colon, a space and some text.
    """
    match = re.match(r"([a-z-]+)(\(.+?\))?: \S", subject)
    if not match or match[1] not in kinds:
        return None
    scoped = kinds[match[1]]["subject"].startswith(f"{match[1]}(")
    return match[1] if scoped == bool(match[2]) else None


def path_values(pattern, path):
    """The placeholder values with which `path` fits `pattern`, or None.

    A placeholder such as `{id}` stands for one name without a slash.
    """
    literal = re.split(r"\{(\w+)\}", pattern)
    regex = "".join(
        f"(?P<{part}>[^/]+)" if index % 2 else re.escape(part)
        for index, part in enumerate(literal)
    )
    match = re.fullmatch(regex, path)
    return match.groupdict() if match else None


def file_actions(files):
    """The `(action, path)` pairs of a commit's files, in order."""
    actions = []
    for file in files:
        status = file["status"]
        if status == "renamed":
            actions.append(("delete", file["previous_filename"]))
            actions.append(("add", file["filename"]))
        else:
            actions.append((ACTIONS.get(status, status), file["filename"]))
    return actions


def is_filled(message, name):
    """Whether the first `<name>:` line of the message's body holds text.

    Quotation marks alone are no text.
    """
    for line in message.splitlines()[1:]:
        if line.startswith(f"{name}:"):
            return bool(line.removeprefix(f"{name}:").strip(" \t\"'"))
    return False


def confirming_subjects(commits, kinds):
    """The subjects of the commits whose required lines are all filled."""
    subjects = set()
    for commit in commits:
        kind = kind_of(subject_of(commit), kinds)
        lines = kinds[kind].get("filled_lines", []) if kind else []
        if lines and all(is_filled(commit["message"], line) for line in lines):
            subjects.add(subject_of(commit))
    return subjects


def commit_violation(commit, kinds, confirmed):
    """The first rule `commit` breaks, as one sentence, or None.

    `confirmed` holds the subjects of the pull request's confirming
    commits, as `confirming_subjects` returns them.
    """
    subject = subject_of(commit)
    where = f"commit {commit['sha'][:7]} ({subject!r})"
    # The API lists a merge commit's files against its first parent only,
    # so what the merge took from, or undid of, another parent is not seen.
    # For a plain merge of `main` they are all that `main` gained: the
    # message names the remedy instead of them.
    if len(commit["parents"]) > 1:
        return (
            f"{where} is a merge commit, which is of no kind of the session "
            "flow whatever its subject; rebase the branch onto `main` "
            "instead of merging"
        )
    kind = kind_of(subject, kinds)
    actions = file_actions(commit["files"])
    if kind is None:
        paths = ", ".join(path for _, path in actions) or "no file"
        return (
            f"{where} is of no kind of the session flow ({', '.join(kinds)}); "
            f"it changes {paths}"
        )

    counts = {}
    for action, path in actions:
        rule = None
        for candidate in kinds[kind]["changes"]:
            values = path_values(candidate["path"], path)
            if values is not None and action in candidate["may"]:
                rule = candidate
                break
        if rule is None:
            return f"{where}: a `{kind}` commit may not {action} {path}"

        pattern = rule["path"]
        counts[pattern] = counts.get(pattern, 0) + 1
        if counts[pattern] > rule.get("at_most", counts[pattern]):
            return (
                f"{where}: {path} is one file too many, a `{kind}` commit may "
                f"touch at most {rule['at_most']} of {pattern}"
            )

        confirmer = rule.get("confirmed_by")
        if confirmer is None:
            continue
        needed = kinds[confirmer]["subject"].format(**values)
        if needed not in confirmed:
            lines = " and ".join(f"`{n}:`" for n in kinds[confirmer]["filled_lines"])
            return (
                f"{where}: {path} is not confirmed, no commit `{needed}` with "
                f"its {lines} lines filled is on this pull request"
            )
    return None


def flow_violation(commits, flow):
    """The first rule of the session flow that `commits` break, or None.

    Params:
    - commits: the pull request's commits, oldest first, each
      `{"sha", "message", "parents", "files"}`; `parents` has one item
      per parent, and a file is as the REST API serves it: `filename`,
      `status`, and `previous_filename` on a rename.
    - flow: the parsed flow file.

    Returns None when no commit is a merge commit, every commit is of a
    listed kind and changes only what its kind may change, and
    every file whose kind needs a confirmation has a confirming commit
    with its lines filled.
    Otherwise returns one sentence that names the first commit that
    broke a rule, the path that broke it, and the rule; for a commit of
    no listed kind with one parent, every path it changed; for a merge
    commit, no path but the remedy, a rebase onto `main`.
    """
    kinds = flow["kinds"]
    confirmed = confirming_subjects(commits, kinds)
    for commit in commits:
        problem = commit_violation(commit, kinds, confirmed)
        if problem:
            return problem
    return None


def diff_violation(files, flow):
    """Why the pull request's diff as a whole leaves the flow, or None.

    Params:
    - files: the files of the pull request's diff to its base branch, as
      the REST API serves them (see `flow_violation`).
    - flow: the parsed flow file.

    Returns None when some kind of the flow may change each path.
    Otherwise returns one sentence that names every other path, the old
    path of a rename included.
    """
    patterns = [
        change["path"] for kind in flow["kinds"].values() for change in kind["changes"]
    ]
    outside = [
        path
        for _, path in file_actions(files)
        if all(path_values(pattern, path) is None for pattern in patterns)
    ]
    if not outside:
        return None
    return (
        f"the pull request as a whole changes {', '.join(outside)}, which no "
        "kind of the session flow may change"
    )
