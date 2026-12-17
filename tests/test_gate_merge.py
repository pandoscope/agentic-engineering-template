"""The `merge` subcommand (#260): the bot merges a private repo's green
PR. It merges nothing on a public repo, with the switch unset, for a
draft, or at a red head.
"""

import urllib.error

import jinja2
import pytest
import yaml

from tests.gate_support import ROOT, gate_merge
from tests.merge_support import pr, wire


def test_public_repo_and_unset_switch_are_named_not_silent():
    assert "public" in gate_merge.eligibility("false", "true")
    assert "BOT_MERGE_ENABLED" in gate_merge.eligibility("true", "")
    assert "BOT_MERGE_ENABLED" in gate_merge.eligibility("true", "false")
    assert gate_merge.eligibility("true", "true") is None
    assert gate_merge.eligibility(True, "TRUE") is None


def test_candidates_are_open_non_draft_prs_at_this_head_oldest_first():
    pulls = [
        pr(7),
        pr(3),
        pr(4, draft=True),
        pr(5, state="closed"),
        pr(6, sha="moved"),
    ]
    assert [p["number"] for p in gate_merge.merge_candidates(pulls, "abc")] == [3, 7]


def test_run_merges_only_a_green_head(monkeypatch, tmp_path, capsys):
    """The bot takes the aggregate's own verdict. A red `merge approval`
    holds the merge, and the log names it. A green board merges every
    candidate once, by head SHA."""
    runs = [{"id": 1, "path": ".github/workflows/ci.yml", "status": "completed"}]
    jobs = [{"name": "merge approval", "status": "completed", "conclusion": "success"}]
    merged = []
    wire(monkeypatch, tmp_path, runs, jobs, merged)

    assert gate_merge.run_merge() == 0
    assert merged == [
        ("/repos/o/r/pulls/3/merge", {"merge_method": "merge", "sha": "abc"})
    ]

    merged.clear()
    jobs[0]["conclusion"] = "failure"
    assert gate_merge.run_merge() == 0
    assert merged == []
    assert "merge approval" in capsys.readouterr().out


def test_the_newest_run_per_workflow_is_judged_whatever_its_event(
    monkeypatch, tmp_path
):
    """An approval re-runs the gate under pull_request_review, and the
    push's run stays red forever. The bot judges the live run, so it
    merges a PR approved after its last push."""
    runs = [
        {
            "id": 1,
            "path": ".github/workflows/ci.yml",
            "status": "completed",
            "event": "pull_request",
        },
        {
            "id": 2,
            "path": ".github/workflows/ci.yml",
            "status": "completed",
            "event": "pull_request_review",
        },
    ]
    jobs_by_run = {
        1: [{"name": "merge approval", "conclusion": "failure"}],
        2: [{"name": "merge approval", "conclusion": "success"}],
    }
    merged = []
    wire(monkeypatch, tmp_path, runs, [], merged)
    monkeypatch.setattr(
        gate_merge,
        "paginate",
        lambda path, token, key=None: (
            runs
            if "actions/runs?" in path
            else jobs_by_run[int(path.split("/runs/")[1].split("/")[0])]
        ),
    )
    assert gate_merge.run_merge() == 0
    assert [p for p, _ in merged] == ["/repos/o/r/pulls/3/merge"]


def test_expected_workflows_come_from_the_head_not_the_checkout(monkeypatch, tmp_path):
    """workflow_run checks out the default branch. The bot must not
    await a workflow that the head removed, and must await one that the
    head added."""
    checkout = tmp_path / ".github" / "workflows"
    checkout.mkdir(parents=True)
    (checkout / "gone.yml").write_text("on:\n  pull_request:\njobs: {}\n")
    runs = [{"id": 1, "path": ".github/workflows/ci.yml", "status": "completed"}]
    jobs = [{"name": "test", "conclusion": "success"}]
    merged = []
    wire(monkeypatch, tmp_path, runs, jobs, merged)
    assert gate_merge.run_merge() == 0
    assert len(merged) == 1


def test_a_refused_merge_names_the_missing_permission(monkeypatch, tmp_path, capsys):
    """The bot's token may lack contents:write or pull_requests:write.
    GitHub then answers the merge with HTTP 403. The failure names the
    permission first."""
    runs = [{"id": 1, "path": ".github/workflows/ci.yml", "status": "completed"}]
    jobs = [{"name": "test", "conclusion": "success"}]
    wire(monkeypatch, tmp_path, runs, jobs, [])

    def refused(path, body, token):
        raise urllib.error.HTTPError(path, 403, "Forbidden", {}, None)

    monkeypatch.setattr(gate_merge, "put_json", refused)
    assert gate_merge.run_merge() == 1
    out = capsys.readouterr().out
    assert "contents: write" in out
    assert "pull_requests: write" in out
    assert out.index("permission") < out.index("403")


def test_run_is_inert_on_a_public_repo(monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "t")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("HEAD_SHA", "abc")
    monkeypatch.setenv("REPO_PRIVATE", "false")
    monkeypatch.setenv("BOT_MERGE_ENABLED", "true")
    calls = []
    monkeypatch.setattr(gate_merge, "fetch", lambda *a: calls.append(a))
    assert gate_merge.run_merge() == 0
    assert calls == []


def test_a_refused_run_listing_names_the_missing_permission(
    monkeypatch, tmp_path, capsys
):
    """Listing the runs at the head needs actions: read on the app
    token. Without it GitHub answers 403, and the bot died on an
    unnamed traceback (#280). The failure names the permission first."""
    wire(monkeypatch, tmp_path, [], [], [])

    def refused(path, token, key=None):
        raise urllib.error.HTTPError(path, 403, "Forbidden", {}, None)

    monkeypatch.setattr(gate_merge, "paginate", refused)
    assert gate_merge.run_merge() == 1
    out = capsys.readouterr().out
    assert "actions: read" in out
    assert out.index("permission") < out.index("403")


MAC = "Template: 3.13 - macOS-latest"
MAC_LIST = {".github/workflows/ci.yml": [MAC]}


def test_the_bot_merges_past_a_cancelled_advisory_job_and_names_it(
    monkeypatch, tmp_path, capsys
):
    """#415: the macOS job no hosted runner acquired ends cancelled.
    Every other job is green, so the bot merges, and says what it
    skipped."""
    runs = [{"id": 1, "path": ".github/workflows/ci.yml", "status": "completed"}]
    jobs = [
        {"name": "merge approval", "status": "completed", "conclusion": "success"},
        {"name": MAC, "status": "completed", "conclusion": "cancelled"},
    ]
    merged = []
    wire(monkeypatch, tmp_path, runs, jobs, merged, advisory=MAC_LIST)
    assert gate_merge.run_merge() == 0
    assert [p for p, _ in merged] == ["/repos/o/r/pulls/3/merge"]
    assert f"advisory job '{MAC}' concluded cancelled" in capsys.readouterr().out


def test_the_bot_does_not_merge_past_a_failed_job_the_list_does_not_name(
    monkeypatch, tmp_path, capsys
):
    runs = [{"id": 1, "path": ".github/workflows/ci.yml", "status": "completed"}]
    jobs = [
        {"name": "lint", "status": "completed", "conclusion": "failure"},
        {"name": MAC, "status": "completed", "conclusion": "failure"},
    ]
    merged = []
    wire(monkeypatch, tmp_path, runs, jobs, merged, advisory=MAC_LIST)
    assert gate_merge.run_merge() == 0
    assert merged == []
    out = capsys.readouterr().out
    assert "Not merging: .github/workflows/ci.yml: job 'lint' concluded failure" in out
    assert f"advisory job '{MAC}' concluded failure" in out


def test_the_bot_does_not_wait_for_a_queued_advisory_job(monkeypatch, tmp_path):
    runs = [{"id": 1, "path": ".github/workflows/ci.yml", "status": "in_progress"}]
    jobs = [
        {"name": "merge approval", "status": "completed", "conclusion": "success"},
        {"name": MAC, "status": "queued", "conclusion": None},
    ]
    merged = []
    wire(monkeypatch, tmp_path, runs, jobs, merged, advisory=MAC_LIST)
    assert gate_merge.run_merge() == 0
    assert [p for p, _ in merged] == ["/repos/o/r/pulls/3/merge"]


BOT_MERGE = [
    ROOT / ".github" / "workflows" / "bot-merge.yml",
    ROOT
    / "template"
    / "{% if agentic_forge == 'github' %}.github{% endif %}"
    / "workflows"
    / "bot-merge.yml.jinja",
    ROOT / "decision-memory" / ".github" / "workflows" / "bot-merge.yml.jinja",
    ROOT / "evidence-memory" / ".github" / "workflows" / "bot-merge.yml.jinja",
]
DEFAULT_BRANCH = "${{ github.event.repository.default_branch }}"


def bot_merge_workflow(path):
    text = path.read_text()
    if path.suffix == ".jinja":
        text = jinja2.Template(text).render(agentic_actions_runner="ubuntu-latest")
    return yaml.safe_load(text)


@pytest.mark.parametrize("path", BOT_MERGE, ids=lambda p: str(p.relative_to(ROOT)))
def test_a_pull_request_cannot_list_its_own_red_job(monkeypatch, tmp_path, path):
    """Review of #419, finding 0: the bot reads the advisory list from
    its checkout. On `pull_request_review`, `actions/checkout` with no
    `ref` takes the pull request's merge ref, a tree whose list the pull
    request wrote. So the workflow checks out the default branch on
    every trigger, and a job the pull request lists still counts."""
    workflow = bot_merge_workflow(path)
    assert "pull_request_review" in workflow[True]  # YAML reads `on` as True
    (checkout,) = [
        step
        for step in workflow["jobs"]["merge"]["steps"]
        if "actions/checkout" in str(step.get("uses", ""))
    ]
    ref = (checkout.get("with") or {}).get("ref")
    default_branch_list = {}
    pull_request_list = {".github/workflows/ci.yml": ["lint"]}
    checked_out = default_branch_list if ref == DEFAULT_BRANCH else pull_request_list

    runs = [{"id": 1, "path": ".github/workflows/ci.yml", "status": "completed"}]
    jobs = [
        {"name": "merge approval", "status": "completed", "conclusion": "success"},
        {"name": "lint", "status": "completed", "conclusion": "failure"},
    ]
    merged = []
    wire(monkeypatch, tmp_path, runs, jobs, merged, advisory=checked_out)
    assert gate_merge.run_merge() == 0
    assert merged == []
