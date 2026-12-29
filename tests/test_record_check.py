"""`record.py check` judges a store as its guards do.

The active set is held to the token budget `store.config.json` names
(#413), and `proposals/` to the rule ids it may cite (#478). Exercised
against a real store checkout.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.conftest import load_module
from tests.recorder_support import VALIDATOR, make_store, rule

SMALL_SET = [rule("machine-checks", "Prefers machine checks over model checks.")]
# Renders over the default budget.
LARGE_SET = [
    rule(
        f"option{number}",
        f"Prefers option {number}: "
        + "the simplest shape that solves it; " * 5
        + "yes.",
    )
    for number in range(50)
]


def render_tokens(rules: list[dict]) -> int:
    """The token estimate of the rendered set, as the budget counts it."""
    return VALIDATOR.estimate_tokens(VALIDATOR.render_preferences({"rules": rules}))


def run_check(tmp_path: Path, store: Path) -> int:
    """Run `check` with the recorder of `store`.

    Returns the verb's exit code. Raises SystemExit as the verb does.
    """
    recorder = load_module(
        f"check_recorder_{tmp_path.name}", store / "tools" / "record.py"
    )
    return recorder.main(["check"])


def make_store_with_proposal(tmp_path: Path, proposal: str) -> Path:
    """A store holding `proposal` under `proposals/`.

    Its active set is `SMALL_SET`, and `model-checks` is a retired id.
    """
    store = make_store(tmp_path, SMALL_SET)
    retired = {
        "id": "model-checks",
        "date": "2026-11-01",
        "successors": ["machine-checks"],
    }
    data = {"rules": SMALL_SET, "retired": [retired]}
    (store / "preferences.json").write_text(VALIDATOR.serialize_preferences(data))
    (store / "proposals").mkdir()
    (store / "proposals" / "2026-12-01-reuse.md").write_text(proposal)
    return store


def check(tmp_path: Path, rules: list[dict], budget_tokens: int) -> int:
    """Run `check` on a store of `rules` with `budget_tokens` as its budget.

    Returns the verb's exit code. Raises SystemExit as the verb does.
    """
    store = make_store(tmp_path, rules)
    config_path = store / "store.config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["budget_tokens"] = budget_tokens
    config_path.write_text(json.dumps(config), encoding="utf-8")
    return run_check(tmp_path, store)


def test_check_passes_a_set_within_the_stores_raised_budget(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert render_tokens(LARGE_SET) > VALIDATOR.PREFERENCES_TOKEN_BUDGET

    assert check(tmp_path, LARGE_SET, budget_tokens=5000) == 0
    assert "budget OK" in capsys.readouterr().out


def test_check_refuses_a_set_over_the_stores_lowered_budget(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    budget = render_tokens(SMALL_SET) - 1

    assert check(tmp_path, SMALL_SET, budget_tokens=budget) == 1
    assert f"exceeds the {budget} budget" in capsys.readouterr().err


def test_check_refuses_an_invalid_store_config(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as refusal:
        check(tmp_path, SMALL_SET, budget_tokens=0)

    assert "budget_tokens: must be a positive integer, got 0" in str(refusal.value)


def test_check_passes_a_proposal_whose_citations_resolve(tmp_path: Path) -> None:
    store = make_store_with_proposal(
        tmp_path, "Sharpens [[machine-checks]], which replaced [[model-checks]].\n"
    )

    assert run_check(tmp_path, store) == 0


@pytest.mark.xfail(strict=True)
def test_check_refuses_a_dangling_citation_as_the_guard_does(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = make_store_with_proposal(tmp_path, "Sharpens [[no-such-rule]].\n")
    guards = load_module(
        f"check_guards_{tmp_path.name}", store / ".github" / "guards" / "guards.py"
    )
    message = (
        "proposals/2026-12-01-reuse.md: refers to [[no-such-rule]], "
        "an id that is neither active nor retired"
    )
    assert guards.check_corpus(str(store)) == [message]

    assert run_check(tmp_path, store) == 1
    assert capsys.readouterr().err == f"CHECK FAIL: {message}\n"
