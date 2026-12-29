"""What the tracker CLI answer renders (#68).

`none` binds the repository to no tracker CLI. The answers that name a
CLI keep their renders: `test_self_application` pins the `ghx` render to
this repository's root files, and this module pins `gh` and `tea` to the
`ghx` render.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.render_support import render_answers

# The paragraph only the `ghx` answer renders.
GHX_ONLY_PARAGRAPH = re.compile(r"`ghx` exposes a curated subset[^\n]*\n\n")
SHIM_DIR = Path("scripts") / "agent-shims"


def _render_cli(tmp_path: Path, answers: dict[str, str], cli: str) -> Path:
    """Render the template with `cli` as the tracker CLI answer."""
    return render_answers(
        tmp_path, {**answers, "agentic_tracker_cli": cli}, f"cli-{cli}"
    )


def _agents_md_for(cli: str, ghx_agents_md: str) -> str:
    """Return the AGENTS.md of the `cli` answer, derived from the `ghx` one.

    Args:
        cli: `gh` or `tea`.
        ghx_agents_md: the AGENTS.md the `ghx` answer renders.

    Returns:
        The text without the paragraph about `ghx` itself, naming `cli`
        where it named `ghx`, and naming the other CLIs as the disabled
        ones.
    """
    others = [other for other in ("ghx", "gh", "tea") if other != cli]
    text = GHX_ONLY_PARAGRAPH.sub("", ghx_agents_md)
    text = text.replace("`gh` and `tea` are disabled", "OTHER_CLIS are disabled")
    text = re.sub(r"\bghx\b", cli, text)
    return text.replace("OTHER_CLIS", f"`{others[0]}` and `{others[1]}`")


def _files(root: Path) -> set[str]:
    """Return the paths of the files under `root`, relative to it."""
    return {
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file() and not path.is_symlink()
    }


@pytest.mark.parametrize("cli", ["gh", "tea"])
def test_gh_and_tea_renders_differ_from_ghx_only_where_the_cli_is_named(
    tmp_path: Path,
    base_answers: dict[str, str],
    cli: str,
) -> None:
    """Every file of the `gh` and `tea` renders is the `ghx` file, the CLI
    name swapped."""
    ghx = _render_cli(tmp_path, base_answers, "ghx")
    other = _render_cli(tmp_path, base_answers, cli)

    shim_names = [name for name in ("ghx", "gh", "tea") if name != cli]
    shim_paths = {(SHIM_DIR / name).as_posix() for name in shim_names}
    assert _files(other) - shim_paths == _files(ghx) - {
        (SHIM_DIR / "gh").as_posix(),
        (SHIM_DIR / "tea").as_posix(),
    }

    assert (other / "AGENTS.md").read_text() == _agents_md_for(
        cli, (ghx / "AGENTS.md").read_text()
    )

    ghx_shim = (ghx / SHIM_DIR / "gh").read_text()
    for name in shim_names:
        expected = ghx_shim.replace("gh: disabled", f"{name}: disabled")
        expected = expected.replace("use ghx", f"use {cli}")
        assert (other / SHIM_DIR / name).read_text() == expected

    # doctor.sh already requires gh, so only the other CLIs get a warning.
    ghx_doctor = (ghx / "scripts" / "doctor.sh").read_text()
    if cli == "gh":
        expected_doctor = re.sub(r"(?m)^warn_tool ghx .*\n", "", ghx_doctor)
    else:
        expected_doctor = re.sub(
            r"(?m)^warn_tool ghx .*$",
            lambda line: line.group(0).replace("ghx", cli),
            ghx_doctor,
        )
    assert (other / "scripts" / "doctor.sh").read_text() == expected_doctor

    derived = {
        "AGENTS.md",
        "scripts/doctor.sh",
        ".copier-answers.agentic.yml",
        *shim_paths,
    }
    for name in sorted(_files(other) - derived):
        assert (other / name).read_bytes() == (ghx / name).read_bytes(), name


# A tracker CLI, or a verb or flag of one.
CLI_WORDS = re.compile(
    r"\b(?:ghx|gh|tea)\b|\b(?:issue (?:create|view|list|comment|edit)|"
    r"pr (?:create|view|list|comment|edit|review|checks|status)|run (?:list|view))\b|"
    r"--code-comment|--json|Available .* verbs|agent-shims"
)


@pytest.mark.xfail(strict=True, reason="#68: AGENTS.md still names a CLI under none")
@pytest.mark.parametrize("kind", ["code", "docs"])
def test_none_renders_agents_md_with_no_cli_and_no_verb_list(
    tmp_path: Path,
    base_answers: dict[str, str],
    kind: str,
) -> None:
    """The workflow names actions, and leaves the tooling to the environment."""
    answers = {**base_answers, "agentic_project_kind": kind}
    agents_md = (_render_cli(tmp_path, answers, "none") / "AGENTS.md").read_text()

    assert CLI_WORDS.findall(agents_md) == []
    paragraph = " ".join(agents_md.split())
    assert "tracker tooling your environment provides" in paragraph
    assert "actions, not commands" in paragraph
    assert "- Write an issue\n" in agents_md
    assert "- Set issue metadata (labels/assignees/milestone)\n" in agents_md
