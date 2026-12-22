"""The merge bot closes the tickets of the pull request it merged (#386).

GitHub left the tickets of a bot-merged pull request's CLOSES lines
open, so the bot closes them itself: its own repository's tickets, in
any letter case, and never another repository's.
"""

import urllib.error

import pytest

from tests.gate_support import KEYWORDS, gate_merge
from tests.merge_support import wire


def issue(state="open"):
    return {"state": state}


def wire_closing(monkeypatch, tmp_path, body, issues):
    """A green head whose PR carries `body`. Returns the merges, and the
    PATCHes and POSTs that the bot sends to tickets."""
    runs = [{"id": 1, "path": ".github/workflows/ci.yml", "status": "completed"}]
    jobs = [{"name": "test", "conclusion": "success"}]
    merged, patched, posted = [], [], []
    wire(monkeypatch, tmp_path, runs, jobs, merged, body=body, issues=issues)
    monkeypatch.setattr(
        gate_merge,
        "patch_json",
        lambda path, data, token: patched.append((path, data)) or 200,
    )
    monkeypatch.setattr(
        gate_merge,
        "post_json",
        lambda path, data, token: posted.append((path, data)) or 201,
    )
    return merged, patched, posted


def test_a_merge_closes_the_tickets_its_body_names(monkeypatch, tmp_path, capsys):
    """CLOSES and FIXES close, bare or as this repository's owner/repo#n.
    ADVANCES closes nothing, so the bot never reads its ticket. Each
    ticket gets one comment that names the PR and its merge commit."""
    body = "CLOSES #5\nFIXES o/r#6\nADVANCES #7"
    issues = {
        "/repos/o/r/issues/5": issue(),
        "/repos/o/r/issues/6": issue(),
    }
    merged, patched, posted = wire_closing(monkeypatch, tmp_path, body, issues)

    assert gate_merge.run_merge() == 0
    assert [path for path, _ in merged] == ["/repos/o/r/pulls/3/merge"]
    closed = {"state": "closed", "state_reason": "completed"}
    assert patched == [
        ("/repos/o/r/issues/5", closed),
        ("/repos/o/r/issues/6", closed),
    ]
    assert [path for path, _ in posted] == [
        "/repos/o/r/issues/5/comments",
        "/repos/o/r/issues/6/comments",
    ]
    for _, data in posted:
        assert "o/r#3" in data["body"]
        assert "o/r@m3" in data["body"]
    out = capsys.readouterr().out
    assert "o/r#5" in out
    assert "o/r#6" in out


def test_a_ticket_of_another_repository_stays_open_and_the_job_green(
    monkeypatch, tmp_path, capsys
):
    """Point 7 of #386: the token is minted for this repository only, so
    the bot neither reads nor closes a ticket of another one. It writes
    one line for it, and the job stays green. Its own tickets close."""
    body = "CLOSES #5\nFIXES other/repo#6"
    issues = {"/repos/o/r/issues/5": issue()}
    merged, patched, posted = wire_closing(monkeypatch, tmp_path, body, issues)

    assert gate_merge.run_merge() == 0
    assert len(merged) == 1
    assert [path for path, _ in patched] == ["/repos/o/r/issues/5"]
    assert [path for path, _ in posted] == ["/repos/o/r/issues/5/comments"]
    lines = capsys.readouterr().out.splitlines()
    line = gate_merge.foreign_line("other/repo#6", "o/r#3", "o/r")
    assert lines.count(line) == 1
    assert not [text for text in lines if "::error::" in text]


def test_a_body_closing_only_other_repositories_waits_for_nothing(
    monkeypatch, tmp_path, capsys
):
    _, patched, _ = wire_closing(monkeypatch, tmp_path, "CLOSES other/repo#6", {})
    monkeypatch.setattr(gate_merge, "CLOSE_GRACE_SECONDS", 7)
    slept = []
    monkeypatch.setattr(gate_merge.time, "sleep", slept.append)
    assert gate_merge.run_merge() == 0
    assert slept == []
    assert patched == []
    line = gate_merge.foreign_line("other/repo#6", "o/r#3", "o/r")
    assert line in capsys.readouterr().out


def test_the_foreign_line_names_the_ticket_and_the_bots_own_repository():
    """The line warns, since a person has to close the ticket, and does
    not fail the job: the bot was never meant to close it."""
    line = gate_merge.foreign_line("other/repo#6", "o/r#3", "o/r")
    assert line.startswith("::warning::")
    assert "other/repo#6" in line
    assert "o/r#3" in line
    assert "closes tickets of its own repository o/r only" in line
    assert "\n" not in line


def test_split_by_repository_keeps_this_repositorys_tickets():
    tickets = ["other/repo#6", "o/r#5", "o/rr#1", "o/r#2"]
    assert gate_merge.split_by_repository(tickets, "o/r") == (
        ["o/r#2", "o/r#5"],
        ["o/rr#1", "other/repo#6"],
    )
    assert gate_merge.split_by_repository([], "o/r") == ([], [])


def test_a_ticket_of_this_repository_in_another_letter_case_closes(
    monkeypatch, tmp_path, capsys
):
    """#416: GitHub names repositories without regard to letter case, so
    O/R#5 is this repository's ticket 5. The bot reads and closes it as
    o/r, the spelling of GITHUB_REPOSITORY, comments once, and warns of
    no foreign ticket. A ticket named twice in two spellings closes once."""
    body = "CLOSES O/R#5\nFIXES o/R#6\nCLOSES #6"
    issues = {
        "/repos/o/r/issues/5": issue(),
        "/repos/o/r/issues/6": issue(),
    }
    merged, patched, posted = wire_closing(monkeypatch, tmp_path, body, issues)

    assert gate_merge.run_merge() == 0
    assert len(merged) == 1
    closed = {"state": "closed", "state_reason": "completed"}
    assert patched == [
        ("/repos/o/r/issues/5", closed),
        ("/repos/o/r/issues/6", closed),
    ]
    assert [path for path, _ in posted] == [
        "/repos/o/r/issues/5/comments",
        "/repos/o/r/issues/6/comments",
    ]
    for _, data in posted:
        assert "o/r#3" in data["body"]
        assert "o/r@m3" in data["body"]
    out = capsys.readouterr().out
    assert "::warning::" not in out
    assert "::error::" not in out
    assert "Closed o/r#5" in out
    assert "Closed o/r#6" in out


def test_same_repository_ignores_letter_case_only():
    assert gate_merge.same_repository("o/r", "o/r")
    assert gate_merge.same_repository(
        "Pandoscope/Agentic-Engineering-Template",
        "pandoscope/agentic-engineering-template",
    )
    assert gate_merge.same_repository("o/R", "O/r")
    assert not gate_merge.same_repository("o/rr", "o/r")
    assert not gate_merge.same_repository("other/r", "o/r")
    assert not gate_merge.same_repository("r/o", "o/r")


def test_split_by_repository_spells_this_repositorys_tickets_as_repo():
    """Own tickets come back as `repo` spells it, once each; foreign
    tickets keep the body's spelling."""
    tickets = ["O/R#5", "o/r#5", "o/R#2", "Other/Repo#6", "O/RR#1"]
    assert gate_merge.split_by_repository(tickets, "o/r") == (
        ["o/r#2", "o/r#5"],
        ["O/RR#1", "Other/Repo#6"],
    )


def test_the_tickets_come_from_the_central_closing_keywords():
    """Point 1 of #386: the parser is the ticket gate's own, so the bot
    closes exactly what the gate audited as closing."""
    body = "CLOSES #5, FIXES other/repo#6, ADVANCES #7, closes #8"
    assert gate_merge.closing_refs(body, KEYWORDS, "o/r") == [
        "o/r#5",
        "other/repo#6",
    ]


def test_a_ticket_already_closed_is_left_alone(monkeypatch, tmp_path, capsys):
    """GitHub may yet close a ticket itself. A closed ticket gets
    neither a second close nor a comment."""
    body = "CLOSES #5\nCLOSES #6"
    issues = {
        "/repos/o/r/issues/5": issue(state="closed"),
        "/repos/o/r/issues/6": issue(),
    }
    _, patched, posted = wire_closing(monkeypatch, tmp_path, body, issues)

    assert gate_merge.run_merge() == 0
    assert [path for path, _ in patched] == ["/repos/o/r/issues/6"]
    assert [path for path, _ in posted] == ["/repos/o/r/issues/6/comments"]
    assert "o/r#5" in capsys.readouterr().out


def test_open_tickets_keeps_only_the_open_ones():
    issues = {
        "o/r#6": issue(),
        "o/r#5": issue(state="closed"),
        "a/b#1": issue(),
    }
    assert gate_merge.open_tickets(issues) == ["a/b#1", "o/r#6"]
    assert gate_merge.open_tickets({}) == []


def test_a_pull_request_named_as_a_ticket_stays_open():
    """The issues API serves a PR under its number too, and a close
    there would close the PR. GitHub's closing keywords close issues
    only, so the bot does the same."""
    issues = {"o/r#6": {**issue(), "pull_request": {"url": "u"}}, "o/r#5": issue()}
    assert gate_merge.open_tickets(issues) == ["o/r#5"]


def test_the_bot_waits_before_it_reads_the_tickets(monkeypatch, tmp_path):
    """GitHub closes the tickets itself on some merges. The bot reads
    each ticket only after a grace wait, so it leaves those alone."""
    _, patched, _ = wire_closing(
        monkeypatch, tmp_path, "CLOSES #5", {"/repos/o/r/issues/5": issue()}
    )
    monkeypatch.setattr(gate_merge, "CLOSE_GRACE_SECONDS", 7)
    events = []
    monkeypatch.setattr(gate_merge.time, "sleep", lambda s: events.append(("sleep", s)))
    inner_fetch = gate_merge.fetch

    def fetch(path, token):
        if "/issues/" in path:
            events.append(("read", path))
        return inner_fetch(path, token)

    monkeypatch.setattr(gate_merge, "fetch", fetch)
    assert gate_merge.run_merge() == 0
    assert events == [("sleep", 7), ("read", "/repos/o/r/issues/5")]
    assert len(patched) == 1


def test_a_body_without_closing_tickets_waits_for_nothing(monkeypatch, tmp_path):
    wire_closing(monkeypatch, tmp_path, "ADVANCES #5", {})
    monkeypatch.setattr(gate_merge, "CLOSE_GRACE_SECONDS", 7)
    slept = []
    monkeypatch.setattr(gate_merge.time, "sleep", slept.append)
    assert gate_merge.run_merge() == 0
    assert slept == []


def test_the_refusal_line_names_ticket_pr_and_permission():
    line = gate_merge.refusal_line("other/repo#6", "o/r#3", 403)
    assert line.startswith("::error::")
    assert "other/repo#6" in line
    assert "o/r#3" in line
    assert "issues: write on other/repo" in line
    assert line.index("permission") < line.index("403")


def test_the_closing_comment_names_the_pr_and_its_merge_commit():
    text = gate_merge.closing_comment("o/r#3", "o/r@m3")
    assert "o/r#3" in text
    assert "o/r@m3" in text


@pytest.mark.parametrize("status", [401, 403, 404])
def test_a_refused_close_fails_the_job_and_the_merge_stands(
    monkeypatch, tmp_path, capsys, status
):
    """Point 3 of #386: one line per refused ticket, naming the ticket,
    the PR and the permission. The other tickets still close."""
    body = "CLOSES #5\nCLOSES #6"
    issues = {"/repos/o/r/issues/5": issue(), "/repos/o/r/issues/6": issue()}
    merged, patched, posted = wire_closing(monkeypatch, tmp_path, body, issues)

    def refused(path, data, token):
        if path == "/repos/o/r/issues/5":
            raise urllib.error.HTTPError(path, status, "Refused", {}, None)
        patched.append((path, data))
        return 200

    monkeypatch.setattr(gate_merge, "patch_json", refused)
    assert gate_merge.run_merge() == 1
    assert len(merged) == 1
    assert [path for path, _ in patched] == ["/repos/o/r/issues/6"]
    assert [path for path, _ in posted] == ["/repos/o/r/issues/6/comments"]
    errors = [
        line for line in capsys.readouterr().out.splitlines() if "::error::" in line
    ]
    assert errors == [gate_merge.refusal_line("o/r#5", "o/r#3", status)]


@pytest.mark.parametrize("status", [401, 403, 404])
def test_a_refused_read_fails_the_job_and_names_the_ticket(
    monkeypatch, tmp_path, capsys, status
):
    """A token without issues access answers the read of a ticket with
    401, 403 or 404; the line names it like a refused close."""
    body = "CLOSES #5\nFIXES #6"
    issues = {"/repos/o/r/issues/5": issue(), "/repos/o/r/issues/6": status}
    _, patched, _ = wire_closing(monkeypatch, tmp_path, body, issues)

    assert gate_merge.run_merge() == 1
    assert [path for path, _ in patched] == ["/repos/o/r/issues/5"]
    errors = [
        line for line in capsys.readouterr().out.splitlines() if "::error::" in line
    ]
    assert errors == [gate_merge.refusal_line("o/r#6", "o/r#3", status)]


def test_a_refused_comment_fails_the_job_like_a_refused_close(
    monkeypatch, tmp_path, capsys
):
    _, patched, _ = wire_closing(
        monkeypatch, tmp_path, "CLOSES #5", {"/repos/o/r/issues/5": issue()}
    )

    def refused(path, data, token):
        raise urllib.error.HTTPError(path, 403, "Forbidden", {}, None)

    monkeypatch.setattr(gate_merge, "post_json", refused)
    assert gate_merge.run_merge() == 1
    assert gate_merge.refusal_line("o/r#5", "o/r#3", 403) in capsys.readouterr().out


def test_a_server_error_on_a_ticket_propagates(monkeypatch, tmp_path):
    """Only 401, 403 and 404 name a permission. Any other failure is an
    error the bot cannot explain, so its traceback reaches the log."""
    wire_closing(monkeypatch, tmp_path, "CLOSES #5", {"/repos/o/r/issues/5": 500})
    with pytest.raises(urllib.error.HTTPError):
        gate_merge.run_merge()


def test_a_missing_keyword_file_fails_before_any_merge(monkeypatch, tmp_path):
    """The bot cannot tell which tickets a merge closes without the
    central file, so it merges nothing rather than leave them open."""
    merged, _, _ = wire_closing(monkeypatch, tmp_path, "CLOSES #5", {})
    monkeypatch.delenv("REFERENCE_KEYWORDS")
    with pytest.raises(KeyError):
        gate_merge.run_merge()
    assert merged == []
