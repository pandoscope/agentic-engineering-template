"""A shared entry labels its links as the drift check accepts them (#483).

Since pandoscope/disambiguate#91, `--drift` judges the label of a link
into the glossary: a label on the target's `_Avoid_:` line is a
`wrong-alias`. A stamped repository may not edit a shared entry, so such a
finding fails its drift hook with no fix of its own. Needs the network.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import copier
import pytest

from tests.render_support import render_answers, run_git, template_repo
from tests.test_prune_glossary import _pin

# DECISION:SCOPE — no release carries the check yet, so the tests run the
# commit that merged it, from git, instead of mirroring its rule here.
CHECK = (
    "git+https://github.com/pandoscope/disambiguate"
    "@99c1b50cc7888ebfd6db36dd9b2945eb9393dcf6"
)
ORG = Path("docs") / "glossary" / "org.md"
OWN_NAME = "[org genome](org-genome.md)"
AVOIDED = "[genome](org-genome.md)"
RAISED_PIN = "9.9.9"


def _wrong_aliases(repo: Path) -> set[Path]:
    """The files of `repo` in which the drift check reports a `wrong-alias`.

    Args:
        repo: a git work tree with a glossary and a README.md.

    Returns:
        The paths, relative to `repo`, without README.md.

    Raises:
        AssertionError: the link this adds to README.md, whose label the
            glossary avoids, gave no finding. The check did not run: the
            tool exits 1 for its own errors too.
    """
    readme = repo / "README.md"
    readme.write_text(f"{readme.read_text()}\n[genome](docs/glossary/org-genome.md)\n")
    result = subprocess.run(
        ["uvx", "--from", CHECK, "disambiguate", "--drift"],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    found = {
        Path(match["path"]).resolve().relative_to(repo.resolve())
        for match in re.finditer(
            r"^(?P<path>.+?):\d+: wrong-alias: ", result.stderr, re.MULTILINE
        )
    }
    assert Path("README.md") in found, result.stderr
    return found - {Path("README.md")}


@pytest.mark.xfail(strict=True)
def test_drift_gives_this_repository_no_wrong_alias_for_org(tmp_path: Path) -> None:
    # A copy of the work tree, so the added link stays out of the checkout.
    repo = template_repo(tmp_path)

    assert ORG not in _wrong_aliases(repo)


@pytest.mark.xfail(strict=True)
def test_drift_gives_a_fresh_render_no_wrong_alias_for_org(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    repo = render_answers(tmp_path, base_answers, "fresh")
    run_git(repo, "init", "-q")

    assert ORG not in _wrong_aliases(repo)


@pytest.mark.xfail(strict=True)
def test_the_update_that_raises_the_pin_brings_the_fixed_org_entry(
    tmp_path: Path, base_answers: dict[str, str]
) -> None:
    template = template_repo(tmp_path)
    entry = template / "template" / ORG
    current = entry.read_text()
    # The release before: the entry with the avoided label.
    entry.write_text(current.replace(OWN_NAME, AVOIDED))
    run_git(template, "commit", "-qam", "chore: before", "--allow-empty")
    run_git(template, "tag", "v1.1.0")
    # The next release: the entry as it is now, and a raised pin.
    entry.write_text(current)
    config = template / "copier.yml"
    raised = config.read_text().replace(
        f'default: "{_pin()}"', f'default: "{RAISED_PIN}"'
    )
    config.write_text(raised)
    run_git(template, "commit", "-qam", "chore: raise the disambiguate pin")
    run_git(template, "tag", "v1.2.0")

    stamped = tmp_path / "stamped"
    copier.run_copy(
        src_path=str(template),
        dst_path=stamped,
        data=base_answers,
        defaults=True,
        unsafe=True,
        skip_tasks=True,
        vcs_ref="v1.1.0",
    )
    assert AVOIDED in (stamped / ORG).read_text()
    run_git(stamped, "init", "-q")
    run_git(stamped, "add", "-A")
    run_git(stamped, "commit", "-qm", "chore: stamped", "--no-verify")
    copier.run_update(
        dst_path=stamped,
        answers_file=".copier-answers.agentic.yml",
        defaults=True,
        overwrite=True,
        unsafe=True,
        skip_tasks=True,
        vcs_ref="v1.2.0",
    )

    pin = (stamped / "scripts" / "ci" / "disambiguate-version").read_text()
    assert pin.strip() == RAISED_PIN
    assert OWN_NAME in (stamped / ORG).read_text()
    # The stamped repository's own check accepts the entry it was given.
    subprocess.run(
        [sys.executable, "scripts/check_shared_glossary.py"], cwd=stamped, check=True
    )
