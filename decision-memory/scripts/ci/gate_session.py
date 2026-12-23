"""What a decision store's session pull request may change without an
approving review (#449).

The store's flow file (`.github/session-flow.json`) lists the commit
kinds of the session-end flow and what each kind may change; the
recorder writes its commits from the same file. This module judges a
pull request's commits against it, over plain data and without a
network: `gate_approval.py` reads the commits.
"""


def flow_violation(commits, flow):
    """The first rule of the session flow that `commits` break, or None.

    Params:
    - commits: the pull request's commits, oldest first, each
      `{"sha", "message", "files"}`; a file is as the REST API serves
      it: `filename`, `status`, and `previous_filename` on a rename.
    - flow: the parsed flow file.

    Returns None when every commit is of a listed kind and changes only
    what its kind may change, and every file whose kind needs a
    confirmation has a confirming commit with its lines filled.
    Otherwise returns one sentence that names the first commit that
    broke a rule, the path where a path broke it, and the rule.
    """
    raise NotImplementedError
