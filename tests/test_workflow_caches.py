"""The rendered workflows cache what they install, per repository (#407)."""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Iterator
from pathlib import Path

import yaml

from tests.render_support import PROJECT_ROOT, render_answers

CACHE_ACTION = "actions/cache@"
UV_ACTION = "astral-sh/setup-uv@"
PYTHON_ACTION = "actions/setup-python@"
STORES = ("decision-memory", "evidence-memory", "session-memory")
JOB_TEMP = "${{ runner.temp }}/"
# The same directory as a run script spells it.
JOB_TEMP_IN_SHELL = '"$RUNNER_TEMP/'
# Actions that put no program, package or cache on the runner. Any
# other action has to say in `_install_dirs` where it puts them.
NOTHING_INSTALLED = (
    "actions/add-to-project@",
    "actions/checkout@",
    "actions/create-github-app-token@",
)
# The host's temporary directories and HOME, as a run script names them.
SHARED_PATH = re.compile(r"/tmp\b|~/|\$\{?HOME\b")
PIP_INSTALL = re.compile(r'(\S*\bpip3?"?) install\b')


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


def _commands(run: str) -> list[str]:
    """The lines of a run script as the shell reads them: continued
    lines joined, comment lines left out.

    Params:
        run: the script of a step.

    Returns: one string per command line.

    Errors: none.
    """
    lines = run.replace("\\\n", " ").splitlines()
    return [line.strip() for line in lines if not line.lstrip().startswith("#")]


def _install_dirs(step: dict) -> dict[str, str | None]:
    """The directories a step puts caches, tools, packages and builds
    into.

    Params:
        step: one step of a rendered job.

    Returns: a map from the input, variable or command that names a
        directory to its value, None where the step leaves the tool's
        own default. Empty for a step that installs nothing.

    Errors: none.
    """
    uses = step.get("uses", "")
    env = step.get("env", {})
    commands = _commands(step.get("run", ""))
    run = "\n".join(commands)
    if uses.startswith(UV_ACTION):
        inputs = step.get("with", {})
        return {
            "cache-local-path": inputs.get("cache-local-path"),
            "tool-dir": inputs.get("tool-dir"),
            "tool-bin-dir": inputs.get("tool-bin-dir"),
            "UV_PYTHON_INSTALL_DIR": env.get("UV_PYTHON_INSTALL_DIR"),
        }
    if uses.startswith(PYTHON_ACTION):
        return {"AGENT_TOOLSDIRECTORY": env.get("AGENT_TOOLSDIRECTORY")}
    if uses.startswith(CACHE_ACTION):
        return {"path": step["with"]["path"]}
    if "prek run" in run:
        names = ("PREK_HOME", "GOCACHE", "GOMODCACHE")
        return {name: env.get(name) for name in names}
    if "npm install" in run:
        return {"npm_config_cache": env.get("npm_config_cache")}
    directories = {}
    pips = PIP_INSTALL.findall(run)
    if pips:
        directories["PIP_CACHE_DIR"] = env.get("PIP_CACHE_DIR")
        # The pip that runs says which environment receives the package.
        for pip in pips:
            directories[f"pip {pip}"] = pip
    for command in commands:
        if "git clone" in command:
            directories[f"git clone {command.split()[-1]}"] = command.split()[-1]
    return directories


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


def test_no_step_reads_or_writes_a_directory_shared_between_repositories(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """A self-hosted runner's HOME, its tool cache and the host's /tmp
    serve every repository that runs on it, so one job's file or tool
    could reach another's. Each directory that receives packages, tools
    or builds is under the job's own temporary directory, and no script
    names a shared one.
    """
    checked = set()
    for repository, workflow, job, steps in _rendered_jobs(tmp_path, base_answers):
        for step in steps:
            where = f"{repository}: {workflow}, job {job}"
            for command in _commands(step.get("run", "")):
                assert not SHARED_PATH.search(command), f"{where}: {command}"
            directories = _install_dirs(step)
            uses = step.get("uses", "")
            if uses and not uses.startswith(NOTHING_INSTALLED):
                assert directories, f"{where}: where does {uses} install?"
            for name, directory in directories.items():
                assert directory is not None, f"{where}: {name} is the default"
                in_job = directory.startswith((JOB_TEMP, JOB_TEMP_IN_SHELL))
                assert in_job, f"{where}: {name}"
                checked.add(name.split()[0])
            if "prek run" in step.get("run", ""):
                # Go writes its module cache read-only, and the runner
                # could not empty the temporary directory afterwards.
                assert step["env"].get("GOFLAGS") == "-modcacherw", where
    assert {
        "AGENT_TOOLSDIRECTORY",
        "PIP_CACHE_DIR",
        "PREK_HOME",
        "cache-local-path",
        "git",
        "npm_config_cache",
        "path",
        "pip",
        "tool-bin-dir",
    } <= checked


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


def _tool_cache_in_node(node_options: str, runner_temp: Path) -> str:
    """The tool cache a Node action finds under these NODE_OPTIONS.

    Params:
        node_options: the value a step gives NODE_OPTIONS, or "".
        runner_temp: the job's temporary directory.

    Returns: RUNNER_TOOL_CACHE as the `node` process reads it, started
        with the runner's own, shared value, which the runner sets on
        every step over whatever the step's `env` says.

    Errors: CalledProcessError when `node` refuses the options;
        FileNotFoundError when there is no `node`.
    """
    env = {
        "PATH": os.environ["PATH"],
        "RUNNER_TOOL_CACHE": "/opt/hostedtoolcache",
        "RUNNER_TEMP": str(runner_temp),
        "NODE_OPTIONS": node_options,
    }
    script = "process.stdout.write(process.env.RUNNER_TOOL_CACHE)"
    result = subprocess.run(
        ["node", "-e", script], env=env, capture_output=True, text=True, check=True
    )
    return result.stdout


def test_setup_uv_and_setup_python_take_their_programs_from_the_jobs_own_directory(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """Both actions run a program they find in the runner's tool cache,
    which repositories on a self-hosted runner share. `setup-python`
    reads AGENT_TOOLSDIRECTORY for another one. `setup-uv` has no input
    for it, and the runner overwrites a step's RUNNER_TOOL_CACHE, so
    Node sets the variable before the action runs.
    """
    job_temp = tmp_path / "job-temp"
    covered = set()
    for repository, workflow, job, steps in _rendered_jobs(tmp_path, base_answers):
        for step in steps:
            uses = step.get("uses", "")
            env = step.get("env", {})
            where = f"{repository}: {workflow}, job {job}"
            if uses.startswith(PYTHON_ACTION):
                directory = env.get("AGENT_TOOLSDIRECTORY")
                assert directory == f"{JOB_TEMP}tool-cache", where
                covered.add((repository, PYTHON_ACTION))
            if uses.startswith(UV_ACTION):
                tool_cache = _tool_cache_in_node(env.get("NODE_OPTIONS", ""), job_temp)
                assert tool_cache == f"{job_temp}/tool-cache", where
                # Unset, the action puts ~/.local/bin on PATH.
                tool_bin = step.get("with", {}).get("tool-bin-dir", "")
                assert tool_bin.startswith(JOB_TEMP), where
                covered.add((repository, UV_ACTION))
    assert covered == {
        *((repository, UV_ACTION) for repository in ("consumer", *STORES)),
        *(
            (repository, PYTHON_ACTION)
            for repository in ("consumer", "decision-memory", "evidence-memory")
        ),
    }


def test_the_update_job_writes_its_files_in_the_jobs_own_directory(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """Jobs on one self-hosted host share /tmp. Under fixed names there,
    one repository's update job can overwrite the files another one is
    about to commit.
    """
    names = ("additions.json", "deletions.json", "graphql.json", "pr-body.md")
    repositories = set()
    for repository, workflow, job, steps in _rendered_jobs(tmp_path, base_answers):
        if (workflow, job) != ("template-update.yml", "update"):
            continue
        runs = "\n".join(step.get("run", "") for step in steps)
        assert "/tmp/" not in runs, repository
        for name in names:
            assert f'"$RUNNER_TEMP/{name}"' in runs, f"{repository}: {name}"
        repositories.add(repository)
    assert repositories == {"consumer", *STORES}


def test_the_readme_names_the_hosts_of_the_cache_service() -> None:
    """A self-hosted runner behind an egress allow-list restores and
    saves nothing without them.
    """
    readme = (PROJECT_ROOT / "README.md").read_text()

    assert "- `results-receiver.actions.githubusercontent.com`\n" in readme
    assert "- `*.blob.core.windows.net`\n" in readme
