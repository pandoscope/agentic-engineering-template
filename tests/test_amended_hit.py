"""An amended hit is neither a plain hit nor a miss (#368).

The decider picks the prediction slot and changes what it entails. The
grilling skill records it as `outcome: "hit"` with an `amendment`.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.conftest import load_module
from tests.test_decision_validator import dv, valid_record

PROJECT_ROOT = Path(__file__).parent.parent
STORE = PROJECT_ROOT / "decision-memory"
CONVENTIONS = STORE / "docs" / "conventions.md"
EXTRACTION_PROMPT = STORE / "docs" / "extraction-prompt.md"

record_confirm = load_module(
    "amended_record_confirm", STORE / "tools" / "record_confirm.py"
)


def pick(outcome: str = "hit", **fields: object) -> dict:
    """The record of the ticket's failing example, without its amendment."""
    return {
        "id": "20261225T050000Z-small-diffs",
        "prediction_stream": "preference-driven",
        "outcome": outcome,
        "chosen_slot": 1,
        "options": [
            {"slot": 1, "role": "prediction", "rules_cited": ["prefer small diffs"]}
        ],
        **fields,
    }


def bullet(path: Path, start: str) -> str:
    """The one bullet of `path` that opens with `start`, on a single line.

    Raises ValueError when not exactly one bullet opens so.
    """
    text = path.read_text(encoding="utf-8")
    (rest,) = text.split(f"\n- {start}")[1:]
    return " ".join(rest.split("\n- ")[0].split())


def test_the_validator_passes_a_hit_with_an_amendment() -> None:
    record = valid_record()
    record["chosen_slot"] = 1
    record["chosen"] = "read-only deploy key, but use --patch"
    record["operative_reason"] = None
    record["outcome"] = "hit"
    record["amendment"] = "use --patch"
    assert dv.validate_record(record) == []


def test_an_amended_hit_counts_beside_the_other_outcomes() -> None:
    streams = record_confirm.session_hit_rates([pick(amendment="use --patch")])
    assert streams["preference-driven"] == {
        "hit": 0,
        "miss": 0,
        "near-tie": 0,
        "refined": 0,
        "amended": 1,
    }


@pytest.mark.parametrize("fields", [{}, {"amendment": None}, {"amendment": ""}])
def test_a_hit_without_an_amendment_counts_as_a_plain_hit(fields: dict) -> None:
    streams = record_confirm.session_hit_rates([pick(**fields)])
    assert streams["preference-driven"]["hit"] == 1


@pytest.mark.parametrize("outcome", ["miss", "near-tie", "refined"])
def test_an_amendment_changes_no_outcome_but_a_hit(outcome: str) -> None:
    streams = record_confirm.session_hit_rates([pick(outcome, amendment="use --patch")])
    assert streams["preference-driven"][outcome] == 1


def test_an_amended_hit_confirms_none_of_the_predictions_rules() -> None:
    confirmations, skipped = record_confirm.confirmations_for(
        pick(amendment="use --patch")
    )
    assert confirmations == []
    assert skipped == [("prefer small diffs", "amended")]


def test_a_hit_without_an_amendment_confirms_the_predictions_rules() -> None:
    assert record_confirm.confirmations_for(pick()) == (
        [("prefer small diffs", False)],
        [],
    )


def test_an_amended_miss_still_confirms_the_chosen_options_rule() -> None:
    record = pick("miss", amendment="use --patch", chosen_slot=2)
    record["options"].append({"slot": 2, "rules_cited": ["other rule"]})
    assert record_confirm.confirmations_for(record) == ([("other rule", True)], [])


def test_the_pr_body_shows_amended_hits_apart_from_hits_and_misses() -> None:
    records = [
        pick(),
        pick("miss"),
        pick("refined"),
        pick(amendment="use --patch"),
        pick(amendment="use --patch", prediction_stream="cold"),
    ]
    streams = record_confirm.session_hit_rates(records)
    body = record_confirm.build_pr_body(records, streams)
    assert "- preference-driven: 1/2 hits, plus 1 amended (1 refined)\n" in body
    assert "- cold (control): no scored, plus 1 amended\n" in body


def test_the_pr_body_names_no_amended_hits_when_there_are_none() -> None:
    records = [pick(), pick("near-tie")]
    streams = record_confirm.session_hit_rates(records)
    body = record_confirm.build_pr_body(records, streams)
    assert "- preference-driven: 1/1 hits (1 near-tie)\n" in body
    assert "amended" not in body


def test_the_conventions_say_how_an_amended_hit_is_recorded_and_counted() -> None:
    amendment = bullet(CONVENTIONS, "`amendment`:")
    assert "`outcome` stays `hit`" in amendment
    assert "neither among the hits nor among the misses" in amendment
    assert "confirms no rule" in amendment


def test_the_counter_updates_credit_no_rule_on_an_amended_hit() -> None:
    crediting = bullet(CONVENTIONS, "`submit` counts two kinds of confirmation")
    assert "A `hit` without an `amendment` credits the rules" in crediting


def test_the_extraction_prompt_mirrors_the_amendment_field() -> None:
    amendment = bullet(EXTRACTION_PROMPT, "amendment:")
    assert 'keep outcome "hit"' in amendment
