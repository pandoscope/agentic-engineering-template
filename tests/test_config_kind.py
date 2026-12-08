"""The `config` kind: an org's config repository carries the reconcilers.

`pandoscope apply org` stamps the org's config repository and then runs
the reconcilers it holds, so a config stamp must carry them, their
libraries, the confs they read and the ruleset bodies those name. Every
other kind renders exactly as before.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

import copier

from tests.test_e2e import EXPECTED_WITH_PREK, _assert_tree

# The confs: the org's declarations, seeded once with its name.
CONFIG_CONFS = frozenset(
    {
        "scripts/repo-settings.conf",
        "scripts/repo-rulesets.conf",
        "scripts/repo-collaborators.conf",
    }
)

# The reconcilers, their libraries and the ruleset bodies: template-owned.
CONFIG_VENDORED = frozenset(
    {
        "scripts/sync-gh-repo-settings.sh",
        "scripts/sync-gh-repo-rulesets.sh",
        "scripts/sync-gh-repo-collaborators.sh",
        "scripts/sync-gh-actions-credentials.sh",
        "scripts/lib/report.sh",
        "scripts/lib/gh-read.sh",
        "scripts/lib/private-repos.sh",
        "scripts/lib/scope.sh",
        "scripts/lib/gh-credentials-live.sh",
        "scripts/lib/gh-credentials-seed.sh",
        "scripts/lib/gh-credentials-org.sh",
        "scripts/lib/gh-credentials-repos.sh",
        "scripts/rulesets/protect-main.json",
        "scripts/rulesets/protect-release-tags.json",
        "scripts/rulesets/require-ci-ok.json",
        "scripts/rulesets/verified-signatures.json",
    }
)

# Seeded once and the org's from then on: the confs, and the
# .gitignore that keeps the reconcilers' secret material out of git.
CONFIG_SEEDS = CONFIG_CONFS | {".gitignore"}

CONFIG_FILES = CONFIG_SEEDS | CONFIG_VENDORED

# What names one org or one tracker's ticket: a config stamp is public
# template output, so neither may reach it.
TICKET_REFERENCE = re.compile(r"[\w.-]*#\d+")
ORG_PATH = re.compile(r"pandoscope/")


def _recopy(dst_path: Path) -> None:
    copier.run_recopy(
        dst_path=dst_path,
        answers_file=".copier-answers.agentic.yml",
        defaults=True,
        unsafe=True,
        skip_tasks=True,
        overwrite=True,
        vcs_ref="HEAD",
    )


def test_config_kind_renders_the_docs_tree_plus_the_reconcilers(
    render_project: Callable[..., Path],
) -> None:
    """A config stamp is a docs stamp with the reconcilers added."""
    dst_path = render_project(agentic_project_kind="config")

    expected = (EXPECTED_WITH_PREK - {"docs/architecture.md"}) | CONFIG_FILES
    _assert_tree(dst_path, frozenset(expected))


def test_the_reconcilers_stay_executable(
    render_project: Callable[..., Path],
) -> None:
    """The org and pandoscope run the reconcilers as commands."""
    dst_path = render_project(agentic_project_kind="config")

    for relpath in sorted(CONFIG_FILES):
        if relpath.startswith("scripts/sync-gh-"):
            assert (dst_path / relpath).stat().st_mode & 0o111, relpath


def test_each_conf_names_the_org_from_its_answer(
    render_project: Callable[..., Path],
) -> None:
    """The org's name comes from `agentic_repo_owner`, never a literal."""
    dst_path = render_project(agentic_project_kind="config", agentic_repo_owner="acme")

    for relpath in sorted(CONFIG_CONFS):
        org_lines = [
            line
            for line in (dst_path / relpath).read_text().splitlines()
            if line.startswith("ORG=")
        ]
        assert org_lines == ['ORG="acme"'], relpath


def test_the_config_stamp_names_no_org_and_no_ticket(
    render_project: Callable[..., Path],
) -> None:
    """The reasons for a default are stated in place, not by reference."""
    dst_path = render_project(agentic_project_kind="config")

    for relpath in sorted(CONFIG_FILES):
        text = (dst_path / relpath).read_text()
        assert not TICKET_REFERENCE.findall(text), relpath
        assert not ORG_PATH.findall(text), relpath


def test_the_seeds_are_seeded_once(
    render_project: Callable[..., Path],
) -> None:
    """The org's declarations survive every template update."""
    dst_path = render_project(agentic_project_kind="config")
    org_owned = "# kept by the org\n"
    for relpath in CONFIG_SEEDS:
        (dst_path / relpath).write_text(org_owned)

    _recopy(dst_path)

    for relpath in sorted(CONFIG_SEEDS):
        assert (dst_path / relpath).read_text() == org_owned, relpath


def test_the_reconcilers_are_vendored(
    render_project: Callable[..., Path],
) -> None:
    """A reconciler edited in the stamp is replaced on the next update."""
    dst_path = render_project(agentic_project_kind="config")
    rendered = {
        relpath: (dst_path / relpath).read_text() for relpath in CONFIG_VENDORED
    }
    for relpath in CONFIG_VENDORED:
        (dst_path / relpath).write_text("edited in the stamp\n")

    _recopy(dst_path)

    for relpath in sorted(CONFIG_VENDORED):
        assert (dst_path / relpath).read_text() == rendered[relpath], relpath


def test_the_secret_material_stays_out_of_git(
    render_project: Callable[..., Path],
) -> None:
    """The credentials sync writes key material under .secrets/."""
    dst_path = render_project(agentic_project_kind="config")

    assert ".secrets/" in (dst_path / ".gitignore").read_text().splitlines()
