"""The rendered workflows cache what they install, per repository (#407)."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

import yaml

from tests.render_support import PROJECT_ROOT, render_answers

CACHE_ACTION = "actions/cache@"
UV_ACTION = "astral-sh/setup-uv@"
STORES = ("decision-memory", "evidence-memory", "session-memory")
JOB_TEMP = "${{ runner.temp }}/"


def _steps(dst_path: Path, workflow: str, job: str) -> list[dict]:
    path = dst_path / ".github" / "workflows" / workflow
    return yaml.safe_load(path.read_text())["jobs"][job]["steps"]


def _rendered_jobs(
    tmp_path: Path, base_answers: dict[str, str]
) -> Iterator[tuple[str, str, str, list[dict]]]:
    """Every job of every workflow the template renders, in a consumer
    repository and in each store.

    Params:
        tmp_path: an empty directory the renders go into.
        base_answers: the answers of the consumer repository.

    Returns: an iterator of (repository, workflow file, job, steps).

    Errors: AssertionError when a render has no workflow.
    """
    renders = {"consumer": render_answers(tmp_path, base_answers, "consumer")}
    for store in STORES:
        answers = {
            "agentic_subtemplate": store,
            "agentic_merge_approvers": "actions-user",
        }
        renders[store] = render_answers(tmp_path, answers, store)
    for repository, dst_path in renders.items():
        workflows = sorted((dst_path / ".github" / "workflows").glob("*.yml"))
        assert workflows, f"{repository} rendered no workflow"
        for workflow in workflows:
            jobs = yaml.safe_load(workflow.read_text())["jobs"]
            for job, spec in jobs.items():
                yield repository, workflow.name, job, spec.get("steps", [])


def _install_dirs(step: dict) -> dict[str, str | None]:
    """The directories a step puts caches, tools and builds into.

    Params:
        step: one step of a rendered job.

    Returns: a map from the input or variable that names a directory to
        its value, None where the step leaves the tool's own default.
        Empty for a step that installs nothing.

    Errors: none.
    """
    uses = step.get("uses", "")
    env = step.get("env", {})
    run = step.get("run", "")
    if uses.startswith(UV_ACTION):
        inputs = step.get("with", {})
        return {
            "cache-local-path": inputs.get("cache-local-path"),
            "tool-dir": inputs.get("tool-dir"),
            "UV_PYTHON_INSTALL_DIR": env.get("UV_PYTHON_INSTALL_DIR"),
        }
    if uses.startswith(CACHE_ACTION):
        return {"path": step["with"]["path"]}
    if "prek run" in run:
        names = ("PREK_HOME", "GOCACHE", "GOMODCACHE")
        return {name: env.get(name) for name in names}
    if "npm install" in run:
        return {"npm_config_cache": env.get("npm_config_cache")}
    return {}


def _cache_step(steps: list[dict]) -> dict:
    found = [step for step in steps if step.get("uses", "").startswith(CACHE_ACTION)]
    assert len(found) == 1, f"expected one {CACHE_ACTION} step in {steps}"
    return found[0]


def _run_step(steps: list[dict], command: str) -> dict:
    found = [step for step in steps if command in step.get("run", "")]
    assert len(found) == 1, f"expected one step running {command!r} in {steps}"
    return found[0]


def test_the_prek_job_restores_and_saves_the_prek_home(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """prek builds every hook environment on a run that finds none.
    A cache of prek's directory, keyed on the runner's system and on
    both hook configurations, brings them back.
    """
    dst_path = render_answers(tmp_path, base_answers, "prek-cache")
    steps = _steps(dst_path, "lint.yml", "prek")

    cache = _cache_step(steps)
    run = _run_step(steps, "prek run")

    assert re.fullmatch(rf"{CACHE_ACTION}[0-9a-f]{{40}}", cache["uses"])
    assert steps.index(cache) < steps.index(run)
    assert cache["with"]["path"] == run["env"]["PREK_HOME"]
    key = cache["with"]["key"]
    assert "${{ runner.os }}" in key
    assert "${{ runner.arch }}" in key
    hashed = "hashFiles('.pre-commit-config.yaml', '.pre-commit-config.local.yaml')"
    assert "${{ " + hashed + " }}" in key
    # A restore key would answer a changed configuration with an old cache.
    assert "restore-keys" not in cache["with"]


def test_every_setup_uv_step_turns_the_cache_on(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """The action's `enable-cache` defaults to `auto`, which caches on
    GitHub-hosted runners alone. The default dependency glob of the
    pinned action names `**/uv.lock`, so the key follows a lock.
    """
    repositories = set()
    for repository, workflow, job, steps in _rendered_jobs(tmp_path, base_answers):
        for step in steps:
            if not step.get("uses", "").startswith(UV_ACTION):
                continue
            where = f"{repository}: {workflow}, job {job}"
            inputs = step.get("with", {})
            assert inputs.get("enable-cache") is True, where
            glob = inputs.get("cache-dependency-glob")
            assert glob is None or "**/uv.lock" in glob, where
            repositories.add(repository)
    assert repositories == {"consumer", *STORES}


def test_the_commitlint_job_caches_the_npm_downloads_of_its_install(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """The key names every package spec the install names, so a new
    major gives a new key.
    """
    keys = {}
    for major in ("20", "21"):
        answers = {**base_answers, "agentic_commitlint_major": major}
        dst_path = render_answers(tmp_path, answers, f"commitlint-cache-{major}")
        steps = _steps(dst_path, "lint.yml", "commitlint")

        cache = _cache_step(steps)
        run = _run_step(steps, "npm install")

        assert re.fullmatch(rf"{CACHE_ACTION}[0-9a-f]{{40}}", cache["uses"])
        assert steps.index(cache) < steps.index(run)
        assert cache["with"]["path"] == run["env"]["npm_config_cache"]
        install = next(
            line for line in run["run"].splitlines() if line.startswith("npm install")
        )
        packages = [word for word in install.split() if word.startswith("@")]
        assert len(packages) == 2
        key = cache["with"]["key"]
        for package in packages:
            assert package.endswith(f"@{major}")
            assert package in key
        assert "${{ runner.os }}" in key
        assert "restore-keys" not in cache["with"]
        keys[major] = key
    assert keys["20"] != keys["21"]


def test_no_step_installs_into_a_directory_shared_between_repositories(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """A self-hosted runner's HOME serves every repository that runs on
    it, so one job's tool could reach another's. Each directory that
    receives packages, tools or builds is under the job's own temporary
    directory.
    """
    checked = set()
    for repository, workflow, job, steps in _rendered_jobs(tmp_path, base_answers):
        for step in steps:
            where = f"{repository}: {workflow}, job {job}"
            for name, directory in _install_dirs(step).items():
                assert directory is not None, f"{where}: {name} is the default"
                assert directory.startswith(JOB_TEMP), f"{where}: {name}"
                checked.add(name)
            if "prek run" in step.get("run", ""):
                # Go writes its module cache read-only, and the runner
                # could not empty the temporary directory afterwards.
                assert step["env"].get("GOFLAGS") == "-modcacherw", where
    assert {"cache-local-path", "path", "PREK_HOME", "npm_config_cache"} <= checked


def test_the_labels_job_installs_into_a_venv_of_the_jobs_own(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """`pip install` into the `setup-python` interpreter puts `labels`
    into the runner's tool cache, which repositories on one runner share,
    and the step then runs it with `LABELS_TOKEN`. pip's download cache
    is in HOME by default.
    """
    repositories = set()
    for repository, workflow, _job, steps in _rendered_jobs(tmp_path, base_answers):
        if workflow != "labels.yml":
            continue
        step = _run_step(steps, "pip install")
        venv = "$RUNNER_TEMP/labels-venv"
        lines = [line.strip() for line in step["run"].splitlines()]
        assert f'python -m venv "{venv}"' in lines, repository
        assert f'"{venv}/bin/pip" install labels' in lines, repository
        syncs = [line for line in lines if "-f .github/labels.toml" in line]
        assert len(syncs) == 1, repository
        assert any(line.startswith(f'"{venv}/bin/labels" ') for line in lines)
        assert step["env"]["PIP_CACHE_DIR"].startswith(JOB_TEMP), repository
        repositories.add(repository)
    assert repositories == {"consumer", "evidence-memory"}


def test_the_session_store_runs_the_recorder_from_the_jobs_own_clone(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """The store's workflows clone the thread-ledger skill and run it
    with `node`. A clone in the host's /tmp could be rewritten by
    another repository's job before it runs.
    """
    target = '"$RUNNER_TEMP/skills"'
    cloning = set()
    for repository, workflow, _job, steps in _rendered_jobs(tmp_path, base_answers):
        if repository != "session-memory":
            continue
        runs = "\n".join(step.get("run", "") for step in steps)
        commands = runs.replace("\\\n", " ").splitlines()
        clones = [line.split()[-1] for line in commands if "git clone" in line]
        if not clones:
            continue
        cloning.add(workflow)
        assert clones == [target], workflow
        recorders = re.findall(r"\S*/original/thread-ledger/ledger\.mjs\S*", runs)
        assert recorders, workflow
        for recorder in recorders:
            assert recorder.startswith(target[:-1] + "/"), f"{workflow}: {recorder}"
    assert cloning == {"close-loop.yml", "ledger-guard.yml", "render-ledger.yml"}


def test_the_readme_names_the_hosts_of_the_cache_service() -> None:
    """A self-hosted runner behind an egress allow-list restores and
    saves nothing without them.
    """
    readme = (PROJECT_ROOT / "README.md").read_text()

    assert "- `results-receiver.actions.githubusercontent.com`\n" in readme
    assert "- `*.blob.core.windows.net`\n" in readme
