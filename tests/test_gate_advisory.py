"""Advisory jobs (agentic-engineering-template#415): jobs that run and
show their result on the pull request, but that no gate waits for.

The list lives in one file per repository, `.github/advisory-jobs.json`,
named to the gate by the ADVISORY_JOBS variable. `aggregate` (ci-ok)
and `merge` (bot-merge) both skip a job it names, whatever the job's
conclusion, and name each skipped job with that conclusion.
"""

import json

import pytest
import yaml

from tests.gate_support import ROOT, gate_aggregate

CI = ".github/workflows/ci.yml"
MAC = "Template: 3.13 - macOS-latest"
ADVISORY = {CI: frozenset({MAC})}


def judge(status, jobs, advisory=ADVISORY):
    runs = {CI: {"id": 1, "status": status}}
    return gate_aggregate.aggregate_verdict([CI], runs, lambda i: jobs, advisory)


def job(name, conclusion, status="completed"):
    return {"name": name, "status": status, "conclusion": conclusion}


@pytest.mark.parametrize("conclusion", ["cancelled", "failure", "skipped", "success"])
def test_an_advisory_job_is_skipped_whatever_its_conclusion(conclusion):
    pending, failures, skipped = judge(
        "completed",
        [job("Template: 3.13 - ubuntu-latest", "success"), job(MAC, conclusion)],
    )
    assert pending == [] and failures == []
    assert skipped == [f"{CI}: advisory job '{MAC}' concluded {conclusion}"]


def test_a_failed_job_the_list_does_not_name_still_fails():
    pending, failures, skipped = judge(
        "completed",
        [job("Template: 3.13 - ubuntu-latest", "failure"), job(MAC, "cancelled")],
    )
    assert pending == []
    assert failures == [f"{CI}: job 'Template: 3.13 - ubuntu-latest' concluded failure"]
    assert skipped == [f"{CI}: advisory job '{MAC}' concluded cancelled"]


def test_the_list_is_per_workflow_so_a_namesake_elsewhere_still_counts():
    runs = {"wf/other.yml": {"id": 2, "status": "completed"}}
    pending, failures, skipped = gate_aggregate.aggregate_verdict(
        ["wf/other.yml"], runs, lambda i: [job(MAC, "cancelled")], ADVISORY
    )
    assert failures == [f"wf/other.yml: job '{MAC}' concluded cancelled"]
    assert skipped == []


def test_a_queued_advisory_job_is_not_awaited():
    """The incident: no hosted runner acquires the macOS job, so its run
    stays in flight. Every required job is green, and no gate waits."""
    pending, failures, skipped = judge(
        "in_progress",
        [
            job("Template: 3.13 - ubuntu-latest", "success"),
            job(MAC, None, status="queued"),
        ],
    )
    assert pending == [] and failures == []
    assert skipped == [f"{CI}: advisory job '{MAC}' is queued"]


def test_an_unfinished_required_job_beside_an_advisory_one_is_awaited():
    pending, failures, _ = judge(
        "in_progress",
        [
            job("Template: 3.13 - ubuntu-latest", None, status="in_progress"),
            job(MAC, None, status="queued"),
        ],
    )
    assert pending == [f"{CI}: job 'Template: 3.13 - ubuntu-latest' is in_progress"]
    assert failures == []


def test_a_run_in_flight_with_no_required_job_listed_yet_is_awaited():
    pending, failures, _ = judge("queued", [job(MAC, None, status="queued")])
    assert pending == [f"{CI}: run 1 is queued, no required job listed yet"]
    assert failures == []


def test_own_run_skips_its_advisory_jobs_too():
    jobs = [
        job("ci-ok", None, status="in_progress"),
        job("ticket reference", "success"),
        job("slow probe", None, status="queued"),
    ]
    pending, failures, skipped = gate_aggregate.own_verdict(
        jobs, frozenset({"slow probe"})
    )
    assert pending == [] and failures == []
    assert skipped == ["own run: advisory job 'slow probe' is queued"]


def write_list(tmp_path, data):
    path = tmp_path / "advisory-jobs.json"
    path.write_text(json.dumps(data))
    return str(path)


def test_the_list_loads_per_workflow():
    data = {"comment": "c", "advisory_jobs": {CI: [MAC]}}
    advisory = gate_aggregate.parse_advisory(data, "f.json", {CI: "jobs: {}\n"})
    assert advisory == {CI: frozenset({MAC})}


def test_load_advisory_reads_the_file(tmp_path):
    path = write_list(tmp_path, {"advisory_jobs": {CI: [MAC]}})
    assert gate_aggregate.load_advisory(path, {}) == {CI: frozenset({MAC})}


def test_a_missing_list_fails_loudly(tmp_path):
    with pytest.raises(FileNotFoundError):
        gate_aggregate.load_advisory(str(tmp_path / "absent.json"), {})


@pytest.mark.parametrize(
    "data",
    [
        [],
        {},
        {"advisory_jobs": [MAC]},
        {"advisory_jobs": {CI: MAC}},
        {"advisory_jobs": {CI: [1]}},
    ],
)
def test_a_misshapen_list_is_refused_with_the_file_named(data):
    with pytest.raises(ValueError, match="f.json"):
        gate_aggregate.parse_advisory(data, "f.json", {})


def test_a_workflow_with_dependent_jobs_cannot_carry_advisory_jobs():
    """A run in flight is judged by the jobs it lists. A job that waits
    on `needs` is not listed until its dependency ends, so a run whose
    listed jobs are all green could still grow a red one."""
    text = "jobs:\n  a: {}\n  b:\n    needs: a\n"
    data = {"advisory_jobs": {CI: [MAC]}}
    with pytest.raises(ValueError, match="needs"):
        gate_aggregate.parse_advisory(data, "f.json", {CI: text})


def test_this_repos_list_names_the_macos_jobs_of_ci_yml():
    workflow = yaml.safe_load((ROOT / CI).read_text())
    matrix = workflow["jobs"]["test"]["strategy"]["matrix"]
    macos = {
        f"Template: {version} - {os_name}"
        for version in matrix["python-version"]
        for os_name in matrix["os"]
        if os_name.lower().startswith("macos")
    }
    assert macos
    listed = gate_aggregate.load_advisory(
        str(ROOT / ".github" / "advisory-jobs.json"), {CI: (ROOT / CI).read_text()}
    )
    assert listed == {CI: frozenset(macos)}


GITHUB = "{% if agentic_forge == 'github' %}.github{% endif %}"
LIST_SOURCES = (
    ROOT / "template" / GITHUB / "advisory-jobs.json",
    ROOT / "decision-memory" / ".github" / "advisory-jobs.json",
    ROOT / "evidence-memory" / ".github" / "advisory-jobs.json",
)


def test_a_stamped_repo_starts_with_an_empty_list_it_then_owns():
    """Each repository owns its list: the template seeds it empty, and
    copier never stamps over it."""
    for source in LIST_SOURCES:
        data = json.loads(source.read_text())
        assert gate_aggregate.parse_advisory(data, str(source), {}) == {}, source
        assert source.read_bytes() == LIST_SOURCES[0].read_bytes(), source
    config = yaml.safe_load((ROOT / "copier.yml").read_text())
    assert ".github/advisory-jobs.json" in config["_skip_if_exists"]


@pytest.mark.parametrize(
    "workflow",
    [
        ROOT / ".github" / "workflows" / "ci-ok.yml",
        ROOT / ".github" / "workflows" / "bot-merge.yml",
        ROOT / "template" / GITHUB / "workflows" / "ci-ok.yml.jinja",
        ROOT / "template" / GITHUB / "workflows" / "bot-merge.yml.jinja",
        ROOT / "decision-memory" / ".github" / "workflows" / "ci-ok.yml.jinja",
        ROOT / "decision-memory" / ".github" / "workflows" / "bot-merge.yml.jinja",
        ROOT / "evidence-memory" / ".github" / "workflows" / "ci-ok.yml.jinja",
        ROOT / "evidence-memory" / ".github" / "workflows" / "bot-merge.yml.jinja",
    ],
)
def test_both_gates_read_the_one_list(workflow):
    assert "ADVISORY_JOBS: .github/advisory-jobs.json" in workflow.read_text()


def wire_aggregate(monkeypatch, tmp_path, ci_jobs):
    """A checkout with ci.yml and the gate's own workflow, a list naming
    the macOS job, and an API that answers with `ci_jobs` for ci.yml's
    completed run and a green sibling for the gate's own run."""
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "ci.yml").write_text("on:\n  pull_request:\njobs: {}\n")
    (workflows / "ci-ok.yml").write_text("on:\n  pull_request:\njobs: {}\n")
    (tmp_path / ".github" / "advisory-jobs.json").write_text(
        json.dumps({"advisory_jobs": {CI: [MAC]}})
    )
    monkeypatch.chdir(tmp_path)
    for key, value in {
        "GH_TOKEN": "t",
        "GITHUB_REPOSITORY": "o/r",
        "HEAD_SHA": "abc",
        "GITHUB_RUN_ID": "9",
        "GITHUB_WORKFLOW_REF": "o/r/.github/workflows/ci-ok.yml@refs/pull/1/merge",
        "CI_OK_TIMEOUT": "0",
        "ADVISORY_JOBS": ".github/advisory-jobs.json",
    }.items():
        monkeypatch.setenv(key, value)
    own_jobs = [job("ci-ok", None, status="in_progress"), job("leaks", "success")]

    def paginate(path, token, key=None):
        if "actions/runs?" in path:
            return [{"id": 1, "path": CI, "status": "completed"}]
        return ci_jobs if "/runs/1/" in path else own_jobs

    monkeypatch.setattr(gate_aggregate, "paginate", paginate)


def test_ci_ok_passes_with_the_macos_job_cancelled_and_names_it(
    monkeypatch, tmp_path, capsys
):
    wire_aggregate(
        monkeypatch,
        tmp_path,
        [job("Template: 3.13 - ubuntu-latest", "success"), job(MAC, "cancelled")],
    )
    assert gate_aggregate.run_aggregate() == 0
    assert f"advisory job '{MAC}' concluded cancelled" in capsys.readouterr().out


def test_ci_ok_fails_on_a_failed_job_the_list_does_not_name(
    monkeypatch, tmp_path, capsys
):
    wire_aggregate(
        monkeypatch,
        tmp_path,
        [job("Template: 3.13 - ubuntu-latest", "failure"), job(MAC, "failure")],
    )
    assert gate_aggregate.run_aggregate() == 1
    out = capsys.readouterr().out
    assert "::error::" + f"{CI}: job 'Template: 3.13 - ubuntu-latest'" in out
    assert f"advisory job '{MAC}' concluded failure" in out


def test_ci_ok_without_the_list_variable_fails(monkeypatch, tmp_path):
    wire_aggregate(monkeypatch, tmp_path, [])
    monkeypatch.delenv("ADVISORY_JOBS")
    with pytest.raises(KeyError, match="ADVISORY_JOBS"):
        gate_aggregate.run_aggregate()
