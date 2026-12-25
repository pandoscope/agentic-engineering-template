"""An update brings the shared glossary terms to the template's texts (#427).

Copier merges a term file the repository changed and never restores one
the repository removed. The migration that runs
`scripts/dev/deliver_shared_glossary.py` closes both gaps, so a release
leaves one text per shared term and no link to a missing one.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import copier
import pytest

PROJECT_ROOT = Path(__file__).parent.parent
SCRIPT = PROJECT_ROOT / "scripts" / "dev" / "deliver_shared_glossary.py"
GLOSSARY = Path("docs") / "glossary"


def _git(cwd: Path, *args: str) -> str:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    return subprocess.run(
        ["git", *identity, *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout


def _commit(repo: Path) -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "--no-verify", "-m", "fixture")


@pytest.fixture
def source(tmp_path: Path) -> Path:
    """A template glossary: alpha links beta, beta links gamma."""
    folder = tmp_path / "source"
    folder.mkdir()
    (folder / "alpha.md").write_text("## Alpha\n\nBuilt on [beta](beta.md).\n")
    (folder / "beta.md").write_text("## Beta\n\nBuilt on [gamma](gamma.md#top).\n")
    (folder / "gamma.md").write_text("## Gamma\n\nThe base.\n")
    (folder / "delta.md").write_text("## Delta\n\nAlone.\n")
    return folder


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    folder = tmp_path / "repo"
    (folder / GLOSSARY).mkdir(parents=True)
    _git(folder, "init", "-q")
    return folder


def _deliver(repo: Path, source: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--source", str(source)],
        cwd=repo,
        capture_output=True,
        text=True,
    )


def _terms(repo: Path) -> set[str]:
    return {path.stem for path in (repo / GLOSSARY).glob("*.md")}


@pytest.mark.parametrize(
    ("document", "link"),
    [
        ("README.md", "See [alpha](docs/glossary/alpha.md)."),
        ("docs/guide.md", "See [alpha](./glossary/alpha.md#alpha)."),
        ("docs/glossary/own.md", "## Own\n\nSee [alpha](alpha.md)."),
        ("README.md", "See [alpha][a].\n\n[a]: docs/glossary/alpha.md"),
        ("docs/guide.md", "See [alpha](/docs/glossary/alpha.md)."),
    ],
)
def test_a_linked_term_comes_back_with_every_term_it_builds_on(
    repo: Path, source: Path, document: str, link: str
) -> None:
    (repo / document).write_text(f"{link}\n")

    result = _deliver(repo, source)

    assert result.returncode == 0, result.stderr
    assert _terms(repo) - {"own"} == {"alpha", "beta", "gamma"}
    for term in ("alpha", "beta", "gamma"):
        copy = repo / GLOSSARY / f"{term}.md"
        assert copy.read_bytes() == (source / f"{term}.md").read_bytes()
        assert f"docs/glossary/{term}.md" in result.stdout


def test_an_unlinked_term_stays_removed(repo: Path, source: Path) -> None:
    (repo / "README.md").write_text(
        "No link: delta.md, [other](other/delta.md), "
        "[web](https://example.com/docs/glossary/delta.md), "
        "[host](//docs/glossary/delta.md).\n"
    )

    result = _deliver(repo, source)

    assert result.returncode == 0, result.stderr
    assert _terms(repo) == set()
    assert result.stdout == ""


def test_an_own_text_takes_the_templates_and_is_named(repo: Path, source: Path) -> None:
    (repo / GLOSSARY / "delta.md").write_text("## Delta\n\nOur own text.\n")
    (repo / GLOSSARY / "gamma.md").write_bytes((source / "gamma.md").read_bytes())
    (repo / GLOSSARY / "own.md").write_text("## Own\n\nOurs.\n")

    result = _deliver(repo, source)

    assert result.returncode == 0, result.stderr
    delta = (repo / GLOSSARY / "delta.md").read_bytes()
    assert delta == (source / "delta.md").read_bytes()
    assert (repo / GLOSSARY / "own.md").read_text() == "## Own\n\nOurs.\n"
    assert "docs/glossary/delta.md" in result.stdout
    assert "gamma" not in result.stdout


def test_a_source_without_terms_fails(repo: Path, tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()

    result = _deliver(repo, empty)

    assert result.returncode == 1
    assert str(empty) in result.stderr


def test_outside_a_git_work_tree_it_fails(tmp_path: Path, source: Path) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()

    result = _deliver(plain, source)

    assert result.returncode != 0
    assert "CalledProcessError" in result.stderr


def _release(template: Path, tag: str) -> None:
    _commit(template)
    _git(template, "tag", tag)


def test_an_update_without_tasks_leaves_one_text_and_no_missing_link(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    """The template-update workflow's path: `copier update --skip-tasks`.

    The repository changed `org` and removed `disposition-file` and
    `grilling`. The next release rewrites `org` and links
    `disposition-file` from it; nothing links `grilling`.
    """
    template = tmp_path / "template"
    shutil.copytree(
        PROJECT_ROOT,
        template,
        symlinks=True,
        ignore=shutil.ignore_patterns(".git", ".venv", "node_modules", "__pycache__"),
    )
    _git(template, "init", "-q")
    _release(template, "v100.0.0")
    consumer = tmp_path / "consumer"
    copier.run_copy(
        str(template),
        consumer,
        data=base_answers,
        defaults=True,
        unsafe=True,
        skip_tasks=True,
        vcs_ref="v100.0.0",
    )
    _git(consumer, "init", "-q")
    org = consumer / GLOSSARY / "org.md"
    org.write_text(org.read_text().replace("A forge organization", "Our own group"))
    (consumer / GLOSSARY / "disposition-file.md").unlink()
    (consumer / GLOSSARY / "grilling.md").unlink()
    (consumer / "README.md").unlink()
    _commit(consumer)

    new_org = template / "template" / GLOSSARY / "org.md"
    new_org.write_text(
        new_org.read_text().replace(
            "A forge organization", "A new text on a [file](disposition-file.md) and"
        )
    )
    _release(template, "v101.0.0")
    copier.run_update(
        consumer,
        data=base_answers,
        answers_file=".copier-answers.agentic.yml",
        defaults=True,
        overwrite=True,
        unsafe=True,
        skip_tasks=True,
        vcs_ref="v101.0.0",
    )

    assert org.read_bytes() == new_org.read_bytes()
    restored = consumer / GLOSSARY / "disposition-file.md"
    assert restored.read_bytes() == (new_org.parent / restored.name).read_bytes()
    assert not (consumer / GLOSSARY / "grilling.md").exists()
    assert _git(consumer, "ls-files", "-u") == ""
