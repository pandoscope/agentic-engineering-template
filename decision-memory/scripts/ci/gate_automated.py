"""The skip that lets a bot's maintenance PR past the ticket gate and the
approval gate (#137, #187), shared by both gates and the merge bot.
"""


def is_automated(pr):
    """Whether `pr` asks for the skip: a bot opened it and it carries the
    `automated` label.

    `pr` is a pull request as the REST API returns it; read are
    `user.login` and `labels`. An agent doing manual work cannot honestly
    hold either half.
    """
    labels = [label["name"] for label in pr.get("labels", [])]
    return "automated" in labels and pr["user"]["login"].endswith("[bot]")


def automated_skip(repo, pr, token):
    """Whether the skip holds for `pr`, and what ended it.

    Returns a pair. `(True, None)`: the skip holds. `(False, None)`: the
    PR never asked for it (`is_automated`).
    """
    return is_automated(pr), None
