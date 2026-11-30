"""A stamp into an empty repo seeds a README that reaches every shared term (#256).

The consumer stamp that produced meta#150 rendered into a fresh git repo:
no README existed, the post-render prune had no root to walk from, and it
removed every vendored glossary term. The README is seeded once from the
project name and description, never overwritten later (the conventions
file's rule), and carries a glossary index linking every vendored term so
the prune's roots reach them whether or not the prune counts mentions
(pandoscope/disambiguate#84).
"""

from __future__ import annotations

from pathlib import Path
import re
import shlex
import shutil
import subprocess

import copier
import pytest
import yaml

from tests.render_support import PROJECT_ROOT, check_file_contents, render_answers
from tests.test_shared_glossary import SHARED_TERMS

PRUNE = PROJECT_ROOT / "template" / "scripts" / "ci" / "prune_glossary.sh"
ANSWERS = ".copier-answers.agentic.yml"
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
GIT += ["-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false"]


def _terms(repo: Path) -> set[str]:
    return {p.stem for p in (repo / "docs" / "glossary").glob("*.md")}


def _git(repo: Path, *args: str) -> None:
    subprocess.run([*GIT, *args], cwd=repo, check=True, capture_output=True)


def _template_repo(tmp_path: Path) -> Path:
    """This checkout's working tree as a template repo of its own.

    `copier update` needs two tagged versions; tagging this clone would
    leak into every render that resolves the latest tag, so the tags
    live in a throwaway copy of the files as they are, edits included.
    """
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=PROJECT_ROOT,
        check=True,
        capture_output=True,
    ).stdout.decode()
    repo = tmp_path / "template-repo"
    for name in filter(None, listed.split("\0")):
        src = PROJECT_ROOT / name
        if not src.is_file() or src.is_symlink():
            continue
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, repo / name)
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "chore: template")
    _git(repo, "tag", "v1.0.0")
    return repo


def test_an_empty_target_gets_a_readme_with_name_description_and_index(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    dst = render_answers(tmp_path, base_answers, "empty")

    readme = dst / "README.md"
    check_file_contents(
        readme,
        ["# Snake Farm", "A sample Snake farming project.", "## Glossary"],
    )
    text = readme.read_text(encoding="utf-8")
    for term in sorted(SHARED_TERMS | {"snake-farm"}):
        assert f"(docs/glossary/{term}.md)" in text, f"index misses {term}"


def test_the_index_lists_the_shared_terms_by_slug(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    """By slug, so "Org" comes before "Org genome": sorted by file name,
    the `-` of `org-genome.md` would sort before the `.` of `org.md`."""
    dst = render_answers(tmp_path, base_answers, "empty")

    text = (dst / "README.md").read_text(encoding="utf-8")
    slugs = re.findall(r"^- \[[^]]+\]\(docs/glossary/([a-z0-9-]+)\.md\)$", text, re.M)
    shared = slugs[1:]
    assert slugs[0] == "snake-farm", "the project's own term comes first"
    assert shared == sorted(shared), shared


def test_the_prose_links_template_stamp_where_it_names_it(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    """The sentence above the index says "template stamp": linked there,
    trimming the term's index line cannot leave an unlinked mention for
    the drift check."""
    dst = render_answers(tmp_path, base_answers, "empty")

    text = (dst / "README.md").read_text(encoding="utf-8")
    prose = text.split("## Glossary", 1)[1].split("\n- [", 1)[0]
    assert "[template stamp](docs/glossary/template-stamp.md)" in prose, prose


def test_an_existing_readme_is_left_untouched(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    dst = tmp_path / "owned"
    dst.mkdir()
    own = "# The consumer's own README\n\nHand-written, never stamped over.\n"
    (dst / "README.md").write_text(own, encoding="utf-8")

    render_answers(tmp_path, base_answers, "owned")

    assert (dst / "README.md").read_text(encoding="utf-8") == own


def test_a_stamp_into_an_empty_git_repo_keeps_every_term_through_the_prune(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    if shutil.which("uvx") is None:
        pytest.skip("the prune runs disambiguate through uvx")
    dst = tmp_path / "fresh"
    dst.mkdir()
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*git, "init", "-q"], cwd=dst, check=True)

    render_answers(tmp_path, base_answers, "fresh")
    subprocess.run([*git, "add", "-A"], cwd=dst, check=True)
    subprocess.run([*git, "commit", "-q", "-m", "chore: stamp"], cwd=dst, check=True)
    before = _terms(dst)
    assert SHARED_TERMS <= before, "fixture: the stamp delivers every shared term"

    result = subprocess.run(
        ["bash", str(dst / "scripts" / "ci" / "prune_glossary.sh")],
        cwd=dst,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    assert _terms(dst) == before, f"prune removed {sorted(before - _terms(dst))}"


def test_an_update_leaves_a_trimmed_readme_alone(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    """The README is a seed: a release that changes the shared term set
    never touches an index its owner trimmed.

    The trim goes with a removed term file, as the prune leaves it: a
    stamped file the repo deleted is what turned the README into a merge
    on update, `_skip_if_exists` notwithstanding (review of #342).
    """
    template = _template_repo(tmp_path)
    dst = tmp_path / "consumer"
    dst.mkdir()
    _git(dst, "init", "-q", "-b", "main")
    copier.run_copy(
        src_path=str(template),
        dst_path=dst,
        data=base_answers,
        defaults=True,
        unsafe=True,
        skip_tasks=True,
        vcs_ref="v1.0.0",
    )
    _git(dst, "add", "-A")
    _git(dst, "commit", "-q", "-m", "chore: stamp")

    readme = dst / "README.md"
    trimmed = "".join(
        line
        for line in readme.read_text(encoding="utf-8").splitlines(keepends=True)
        if "(docs/glossary/reinset.md)" not in line
        and "(docs/glossary/template-stamp.md)" not in line
    )
    readme.write_text(trimmed, encoding="utf-8")
    _git(dst, "rm", "-q", "docs/glossary/reinset.md")
    _git(dst, "commit", "-q", "-am", "docs: trim the glossary index")

    term = template / "template" / "docs" / "glossary" / "zz-new-term.md"
    term.write_text(
        "# Zz new term\n\n<!-- d10e: auto-prune -->\n\nA term a later release adds.\n",
        encoding="utf-8",
    )
    _git(template, "add", "-A")
    _git(template, "commit", "-q", "-m", "feat: a new shared term")
    _git(template, "tag", "v1.1.0")

    copier.run_update(
        dst_path=dst,
        answers_file=ANSWERS,
        defaults=True,
        unsafe=True,
        skip_tasks=True,
        overwrite=True,
        conflict="inline",
        vcs_ref="v1.1.0",
    )

    assert (dst / "docs" / "glossary" / "zz-new-term.md").is_file(), (
        "fixture: the update delivers the new term"
    )
    status = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=dst,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    assert "README.md" not in status, status
    assert readme.read_text(encoding="utf-8") == trimmed


def test_a_fresh_stamp_passes_its_own_glossary_hooks(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    """The claim of #256 itself: a stamp into a new, empty repo passes
    the `disambiguate --lint` and `--drift` hooks it ships.

    The hooks' own entries run, at the pin the stamp renders, after the
    prune the copy task runs. No drift baseline is seeded, so a finding
    fails here instead of being grandfathered.
    """
    if shutil.which("uvx") is None:
        pytest.skip("the hooks run disambiguate through uvx")
    dst = tmp_path / "fresh"
    dst.mkdir()
    _git(dst, "init", "-q", "-b", "main")
    render_answers(tmp_path, base_answers, "fresh")
    subprocess.run(
        ["bash", "scripts/ci/prune_glossary.sh"],
        cwd=dst,
        check=True,
        capture_output=True,
    )

    pin = (dst / "scripts" / "ci" / "disambiguate-version").read_text().strip()
    config = yaml.safe_load((dst / ".pre-commit-config.yaml").read_text())
    entries = {
        hook["id"]: hook["entry"]
        for repo in config["repos"]
        for hook in repo.get("hooks", [])
        if hook["id"] in {"disambiguate-lint", "disambiguate-drift"}
    }
    assert set(entries) == {"disambiguate-lint", "disambiguate-drift"}
    for hook_id, entry in sorted(entries.items()):
        assert f"disambiguate=={pin} " in entry, f"{hook_id} runs the pin: {entry}"
        result = subprocess.run(
            shlex.split(entry), cwd=dst, capture_output=True, text=True
        )
        assert result.returncode == 0, f"{hook_id}:\n{result.stdout}{result.stderr}"
