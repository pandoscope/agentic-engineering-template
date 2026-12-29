"""Copier Jinja extensions for agentic-template dynamic defaults."""

from __future__ import annotations

import hashlib
import json
import re
import shlex
import subprocess
from pathlib import Path

import yaml
from jinja2.ext import Extension

# The literal template-side dirname: resolved by copier at render time,
# opaque to the filesystem, so the path is spelled as it sits on disk.
_GITHUB_DIR = "{% if agentic_forge == 'github' %}.github{% endif %}"


def reference_keywords() -> dict:
    """The central ticket-reference config, parsed from the template.

    One source of truth (AET#137/#144): the gate script reads this file
    from the rendered repo at run time, and AGENTS.md renders its rules
    from the same bytes at generation time — injected here so the two
    can never drift.
    """
    path = (
        Path(__file__).resolve().parent.parent
        / "template"
        / _GITHUB_DIR
        / "reference-keywords.json"
    )
    return json.loads(path.read_text(encoding="utf-8"))


_GLOSSARY_DIR = (
    Path(__file__).resolve().parent.parent / "template" / "docs" / "glossary"
)


def shared_glossary_terms() -> list[tuple[str, str]]:
    """The vendored glossary terms as ``(slug, display name)``, sorted by slug.

    One source of truth (#256): the seeded README indexes every shared
    term so the post-stamp prune reaches them, and the index is read from
    the glossary directory at render time rather than kept as a second
    list that would drift the moment a term is added or renamed. The
    display name is the term file's first heading; the project's own
    term is a jinja file and is linked by the template directly.
    """
    terms: list[tuple[str, str]] = []
    for path in sorted(_GLOSSARY_DIR.glob("*.md"), key=lambda p: p.stem):
        heading = path.read_text(encoding="utf-8").splitlines()[0]
        terms.append((path.stem, heading.lstrip("#").strip()))
    return terms


def shared_glossary_manifest() -> str:
    """The content of scripts/shared-glossary.json, which the check reads.

    Rendered from the glossary directory (#427), so a stamp's check knows
    the terms and texts of the release that stamped it, with no second
    list to keep.

    Returns:
        JSON with `template`, the repository that owns the terms, and
        `terms`, a map from slug to the term's `name` and the `sha256` of
        its file. Copier copies a plain `.md` verbatim, so the hash of the
        source is the hash of the stamped file.
    """
    terms = {
        slug: {
            "name": name,
            "sha256": hashlib.sha256(
                (_GLOSSARY_DIR / f"{slug}.md").read_bytes()
            ).hexdigest(),
        }
        for slug, name in shared_glossary_terms()
    }
    manifest = {"template": "pandoscope/agentic-engineering-template", "terms": terms}
    return json.dumps(manifest, indent=2)


# Regex metacharacters a lint root may contain; a glob's `*` and `?`
# are translated, not escaped. Only these are escaped because prek
# compiles `files` with Rust's regex, which refuses some escapes Python's
# re.escape emits.
_REGEX_SPECIAL = frozenset(".^$+()[]{}|\\")


def _glob_regex(glob: str) -> str:
    out: list[str] = []
    i = 0
    while i < len(glob):
        if glob.startswith("**", i):
            out.append(".*")
            i += 2
            continue
        char = glob[i]
        if char == "*":
            out.append("[^/]*")
        elif char == "?":
            out.append("[^/]")
        elif char in _REGEX_SPECIAL:
            out.append("\\" + char)
        else:
            out.append(char)
        i += 1
    return "".join(out)


# The stamped documents that link shared terms. The prune keeps a term
# that any file links, so the lint has to start from these as well, or
# it reports the kept terms as orphans in a repo whose README links none.
_STAMPED_ROOTS = ("AGENTS.md", "CLAUDE.md")


def disambiguate_lint_args(roots: str) -> str:
    """The arguments of the glossary lint hook after `--lint` (#457).

    Only the lint gets the stamped documents as roots. As drift roots
    they would put their own prose, which the repo cannot edit, under
    the repo's drift check.

    Args:
        roots: the agentic_disambiguate_roots answer.

    Returns:
        The answer with the stamped documents put first among the
        `--roots` values. An answer without `--roots` gets the option at
        its end, with README.md, disambiguate's default root, as well.
    """
    stamped = " ".join(_STAMPED_ROOTS)
    joined, count = re.subn(r"(?<!\S)--roots[\s=]+", f"--roots {stamped} ", roots)
    if count:
        return joined
    return f"{roots} --roots README.md {stamped}".lstrip()


def drop_absent_stamped_roots() -> str:
    """The shell prefix of the glossary lint hook (#457).

    disambiguate fails on a root that does not exist, and a repo may
    drop a stamped document. The hook decides this when it runs: at
    render time copier cannot tell, since an update renders into a
    temporary directory instead of the repo.

    Returns:
        A command that takes the lint command as its arguments and runs
        it without the stamped documents missing from the working
        directory. Every other root stays, so a wrong path in the roots
        answer still fails the lint.
    """
    stamped = "|".join(_STAMPED_ROOTS)
    return (
        "bash -c 'for arg; do shift; "
        f'case "$arg" in {stamped}) [ -f "$arg" ] || continue;; esac; '
        'set -- "$@" "$arg"; done; exec "$@"\' --'
    )


def disambiguate_lint_files(roots: str) -> str:
    """The `files` filter of the glossary lint hook: the glossary and its roots.

    The lint judges reachability from its roots, so an edit to a root
    can orphan a term as surely as an edit to the glossary (#256). Every
    path in the roots answer counts (the `--roots` values, a `--glossary`
    directory, a bare path). The stamped documents always count, and so
    does README.md: it is disambiguate's default root and the seeded
    README keeps the shared terms reachable; a spurious run costs one lint. A path ending in `/`
    matches what lies under it, a glob matches as disambiguate expands
    it, anything else matches exactly.
    """
    try:
        tokens = shlex.split(roots or "")
    except ValueError:
        tokens = (roots or "").split()
    paths = ["docs/glossary/", "README.md", *_STAMPED_ROOTS]
    for token in tokens:
        if token.startswith("-"):
            token = token.partition("=")[2]
        token = token.removeprefix("./")
        if token and token not in paths:
            paths.append(token)
    alternatives = [
        _glob_regex(path) + ("" if path.endswith("/") else "$") for path in paths
    ]
    return "^(" + "|".join(alternatives) + ")"


# The word scripts/ci/disambiguate-version holds in place of a version
# when the stamp runs the tool from its own checkout (#357). This is the
# authoritative side; template/scripts/ci/drift_baseline.sh and
# prune_glossary.sh mirror the word, so change all three together.
DISAMBIGUATE_SOURCE_PIN = "source"


def disambiguate_command(from_source: bool, version: str) -> str:
    """The command that runs the glossary tool in a stamp.

    One home for the hook entries and the AGENTS.md commands, so the
    docs show what the hooks run (#357).

    Args:
        from_source: the agentic_disambiguate_from_source answer; true
            only in the repository that builds disambiguate.
        version: the agentic_disambiguate_version pin.

    Returns:
        `uv run disambiguate` when from_source is true, the checked-out
        code; `uvx disambiguate==<version>` otherwise, the release.
    """
    if from_source:
        return "uv run disambiguate"
    return f"uvx disambiguate=={version}"


def disambiguate_pin(from_source: bool, version: str) -> str:
    """The content of scripts/ci/disambiguate-version, which the scripts read.

    Args:
        from_source: the agentic_disambiguate_from_source answer.
        version: the agentic_disambiguate_version pin.

    Returns:
        DISAMBIGUATE_SOURCE_PIN when from_source is true, so the drift
        seed and the prune run the checkout as the hooks do; the
        version otherwise.
    """
    if from_source:
        return DISAMBIGUATE_SOURCE_PIN
    return version


# The labels actionlint accepts with no config entry, in lowercase.
# DECISION:ARCH — a copy of the lists in actionlint's rule_runner_label.go,
# at the rev the stamped .pre-commit-config.yaml pins.
# actionlint is the authoritative side, so a bump of that rev updates this set.
# tests/test_actionlint_config.py fails on a label here that the hook rejects.
# DECISION:SCOPE — #293 exempts "GitHub's own labels".
# Those are the labels this rev knows:
# a newer GitHub label gets an entry, which the hook needs.
ACTIONLINT_KNOWN_LABELS = frozenset(
    {
        # GitHub-hosted runners.
        "windows-latest",
        "windows-latest-8-cores",
        "windows-2025",
        "windows-2022",
        "windows-2019",
        "ubuntu-latest",
        "ubuntu-latest-4-cores",
        "ubuntu-latest-8-cores",
        "ubuntu-latest-16-cores",
        "ubuntu-24.04",
        "ubuntu-24.04-arm",
        "ubuntu-22.04",
        "ubuntu-22.04-arm",
        "ubuntu-20.04",
        "macos-latest",
        "macos-latest-xl",
        "macos-latest-xlarge",
        "macos-latest-large",
        "macos-15-xlarge",
        "macos-15-large",
        "macos-15",
        "macos-14-xl",
        "macos-14-xlarge",
        "macos-14-large",
        "macos-14",
        "macos-13-xl",
        "macos-13-xlarge",
        "macos-13-large",
        "macos-13",
        # The labels GitHub gives a self-hosted runner.
        "self-hosted",
        "linux",
        "macos",
        "windows",
        "x64",
        "arm",
        "arm64",
    }
)


class _RunnerLoader(yaml.BaseLoader):
    """BaseLoader, except that an unquoted YAML null is None.

    BaseLoader keeps every label the string it was written as:
    the safe loader reads a label such as `on` or `1` as a bool or an int.
    A null is no label: in `runs-on:` it names no runner.
    """


_NULL_TAG = "tag:yaml.org,2002:null"
_RunnerLoader.add_implicit_resolver(
    _NULL_TAG, re.compile(r"^(?:~|null|Null|NULL|)$"), ["~", "n", "N", ""]
)
_RunnerLoader.add_constructor(_NULL_TAG, yaml.SafeLoader.construct_yaml_null)


def parse_runner(runner: str) -> str | list[str]:
    """What an `agentic_actions_runner` answer names.

    Args:
        runner: the answer: one label, or a YAML list of labels written as
            a string.

    Returns:
        The label, or the list of labels.

    Raises:
        ValueError: the answer is neither one label nor a list of labels.
    """
    parsed = yaml.load(runner, Loader=_RunnerLoader)
    labels = parsed if isinstance(parsed, list) else [parsed]
    # DECISION:SCOPE — #293 names one label or a list of labels.
    # Any other answer fails the stamp, the `group:` mapping of runs-on included.
    if not labels or not all(isinstance(label, str) and label for label in labels):
        raise ValueError(
            "agentic_actions_runner is neither one label nor a list of labels: "
            f"{runner!r}"
        )
    return parsed


def actionlint_labels(runner: str) -> list[str]:
    """The labels `.github/actionlint.yaml` declares for a runner answer.

    copier.yml's agentic_actionlint_labels calls it for every stamp,
    so its ValueError is the check on the answer, stores included.

    Args:
        runner: the agentic_actions_runner answer, as `parse_runner` takes it.

    Returns:
        The answer's labels that actionlint does not know by itself,
        in the answer's order; empty when it knows them all.

    Raises:
        ValueError: the answer is neither one label nor a list of labels.
    """
    parsed = parse_runner(runner)
    labels = parsed if isinstance(parsed, list) else [parsed]
    return [label for label in labels if label.lower() not in ACTIONLINT_KNOWN_LABELS]


def runs_on(runner: str) -> str:
    """The `runs-on:` value of every rendered job.

    GitHub evaluates it for each job: the runner that the Actions variable
    AGENTIC_RUNNER names as JSON, else the answer's.

    Args:
        runner: the agentic_actions_runner answer, as `parse_runner` takes it.

    Returns:
        A GitHub Actions expression.

    Raises:
        ValueError: the answer is neither one label nor a list of labels.
    """
    # DECISION:FALLBACK — missing: the variable AGENTIC_RUNNER,
    # as in every public repository (#411).
    # In its place: the runner answer.
    # GitHub shows the labels a job asked for on the job's page.
    # Test: tests/test_actions_runner.py,
    # test_every_job_reads_the_variable_and_falls_back_to_the_answer.
    # An expression writes an apostrophe inside a string literal as two.
    literal = json.dumps(parse_runner(runner)).replace("'", "''")
    return (
        "${{ vars.AGENTIC_RUNNER && fromJSON(vars.AGENTIC_RUNNER)"
        f" || fromJSON('{literal}') }}}}"
    )


def _git_remote_url() -> str | None:
    try:
        result = subprocess.run(
            ["git", "remote", "get-url", "origin"],
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def detect_forge() -> str | None:
    """Return ``github`` when ``origin`` points at github.com."""
    url = _git_remote_url()
    if url and "github.com" in url:
        return "github"
    return None


def resolve_repo_owner() -> str:
    """Resolve repo owner from ``gh api user`` or ``git config github.user``."""
    try:
        result = subprocess.run(
            ["gh", "api", "user", "-q", ".login"],
            capture_output=True,
            text=True,
            check=True,
        )
        owner = result.stdout.strip()
        if owner:
            return owner
    except (OSError, subprocess.CalledProcessError):
        pass

    try:
        result = subprocess.run(
            ["git", "config", "github.user"],
            capture_output=True,
            text=True,
            check=True,
        )
        owner = result.stdout.strip()
        if owner:
            return owner
    except (OSError, subprocess.CalledProcessError):
        pass

    return ""


class AgenticExtension(Extension):
    """Expose forge/owner helpers to Copier Jinja templates."""

    def __init__(self, environment) -> None:
        super().__init__(environment)
        environment.globals["detect_forge"] = detect_forge
        environment.globals["resolve_repo_owner"] = resolve_repo_owner
        environment.globals["reference_keywords"] = reference_keywords
        environment.globals["shared_glossary_terms"] = shared_glossary_terms
        environment.globals["shared_glossary_manifest"] = shared_glossary_manifest
        environment.globals["disambiguate_lint_args"] = disambiguate_lint_args
        environment.globals["drop_absent_stamped_roots"] = drop_absent_stamped_roots
        environment.globals["disambiguate_lint_files"] = disambiguate_lint_files
        environment.globals["disambiguate_command"] = disambiguate_command
        environment.globals["disambiguate_pin"] = disambiguate_pin
        environment.globals["actionlint_labels"] = actionlint_labels
        environment.globals["runs_on"] = runs_on
