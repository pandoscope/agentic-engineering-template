"""`record.py check` holds the active set to the store's token budget (#413).

Exercised against a real store checkout: the budget is the one the
store's `store.config.json` names, which its guards enforce too.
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


def check(tmp_path: Path, rules: list[dict], budget_tokens: int) -> int:
    """Run `check` on a store of `rules` with `budget_tokens` as its budget.

    Returns the verb's exit code. Raises SystemExit as the verb does.
    """
    store = make_store(tmp_path, rules)
    config_path = store / "store.config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["budget_tokens"] = budget_tokens
    config_path.write_text(json.dumps(config), encoding="utf-8")
    recorder = load_module(
        f"check_recorder_{tmp_path.name}", store / "tools" / "record.py"
    )
    return recorder.main(["check"])


@pytest.mark.xfail(strict=True, reason="#413")
def test_check_passes_a_set_within_the_stores_raised_budget(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert render_tokens(LARGE_SET) > VALIDATOR.PREFERENCES_TOKEN_BUDGET

    assert check(tmp_path, LARGE_SET, budget_tokens=5000) == 0
    assert "budget OK" in capsys.readouterr().out


@pytest.mark.xfail(strict=True, reason="#413")
def test_check_refuses_a_set_over_the_stores_lowered_budget(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    budget = render_tokens(SMALL_SET) - 1

    assert check(tmp_path, SMALL_SET, budget_tokens=budget) == 1
    assert f"exceeds the {budget} budget" in capsys.readouterr().err


@pytest.mark.xfail(strict=True, reason="#413")
def test_check_refuses_an_invalid_store_config(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as refusal:
        check(tmp_path, SMALL_SET, budget_tokens=0)

    assert "budget_tokens: must be a positive integer, got 0" in str(refusal.value)
