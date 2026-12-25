"""The prose half of the session flow (#449): the store's conventions say
what a session pull request may change without a review and what a
session does when the check blocks it, and the extraction skill closes
its pass with the recorder's verb.
"""

from __future__ import annotations

import json
from pathlib import Path


from tests.recorder_support import FLOW_PATH, STORE_SOURCE

CONVENTIONS = STORE_SOURCE / "docs" / "conventions.md"
AGENTS = STORE_SOURCE / "AGENTS.md"
SKILL = STORE_SOURCE / ".agents" / "skills" / "extract-preferences" / "SKILL.md"


def flat(path: Path) -> str:
    """The file's text with its line breaks folded."""
    return " ".join(path.read_text(encoding="utf-8").split())


def session_flow_section() -> str:
    """The text of the conventions' section on the session flow."""
    text = CONVENTIONS.read_text(encoding="utf-8")
    section = text.split("\n## The session flow\n")[1].split("\n## ")[0]
    return " ".join(section.split())


def test_the_conventions_name_the_flow_file_and_repeat_no_table_of_it() -> None:
    section = session_flow_section()
    assert str(FLOW_PATH) in section
    assert "needs the approving review" in section
    assert '"may"' not in section


def test_the_conventions_say_that_a_merge_commit_and_the_net_diff_count() -> None:
    section = session_flow_section()
    assert "no commit is a merge commit" in section
    assert "every path the pull request changes as a whole" in section


def test_the_conventions_say_what_the_check_answers_to_a_merge_commit() -> None:
    section = session_flow_section()
    assert "For a commit of no listed kind with one parent it names every path" in (
        section
    )
    assert "For a merge commit it names no path" in section


def test_the_conventions_say_what_a_blocked_session_does() -> None:
    section = session_flow_section()
    assert "changes nothing" in section
    assert "tells the principal which commit and path blocked, and waits" in section
    assert "never drops or rewrites a commit to get past the check" in section


def test_the_conventions_say_how_a_prediction_is_confirmed() -> None:
    section = session_flow_section()
    assert "record.py confirm-prediction" in section
    assert "One commit confirms one prediction" in section


def test_the_conventions_list_every_kind_of_the_flow_file() -> None:
    flow = json.loads((STORE_SOURCE / FLOW_PATH).read_text(encoding="utf-8"))
    types = CONVENTIONS.read_text(encoding="utf-8").split("\n## Commit types\n")[1]
    listed = [line for line in types.split("\n## ")[0].splitlines() if "- `" in line]
    for kind in flow["kinds"]:
        assert any(line.startswith(f"- `{kind}") for line in listed), kind


def test_the_agent_rules_link_the_session_flow() -> None:
    text = flat(AGENTS)
    assert "docs/conventions.md#the-session-flow" in text
    assert "`pred-confirm`" in text


def test_the_extraction_skill_closes_the_pass_with_the_verb() -> None:
    text = flat(SKILL)
    assert "python tools/record.py extract --summary" in text
    assert "git commit --allow-empty" not in text


def test_the_extraction_skill_confirms_a_rule_with_the_verb() -> None:
    text = flat(SKILL)
    assert "python tools/record.py confirm-rule --id" in text
    assert "Bump counter and date in `preferences.json`" not in text


def test_the_extraction_skill_flags_drift_with_the_verb() -> None:
    assert "python tools/record.py drift --id" in flat(SKILL)


def test_the_conventions_put_drift_flags_inside_the_flow() -> None:
    outside = session_flow_section().split("is outside the flow")[0].rsplit(". ", 1)[1]
    assert "`pref-compact`" in outside and "`pref-drift`" not in outside


def test_the_extraction_skill_writes_every_proposal_with_the_verb() -> None:
    """A new rule, added evidence and a reorder each show the command."""
    text = SKILL.read_text(encoding="utf-8")
    new_rule = text.split("**c) Genuinely new")[1].split("**d) ")[0]
    reorder = text.split("**d) ")[1].split("\n### ")[0]
    for part in (new_rule, reorder):
        assert "python tools/record.py propose --rule" in part
        assert "--from" in part
    assert "--proposal proposals/" in new_rule
    assert "```text" not in new_rule + reorder


def test_the_conventions_name_the_verb_for_every_proposal() -> None:
    text = flat(CONVENTIONS)
    assert "`python tools/record.py propose` writes `pref-proposal`" in text
