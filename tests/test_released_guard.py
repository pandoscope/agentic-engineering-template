"""A subject the newest release's store guard refuses says how to repair it (#83)."""

from __future__ import annotations

import pytest

from tests.released_guard import unsignposted_refusals

UNKNOWN = "commit subject 'pref-fixture: x' matches none of the repo's types"


@pytest.mark.xfail(strict=True)
def test_accepted_subjects_and_refusals_naming_the_remedy_pass() -> None:
    answers = {
        "chore: accepted": None,
        "pref-fixture: x": f"{UNKNOWN}: run `copier update --trust`",
    }

    assert unsignposted_refusals(answers, "v1.2.3") == []


@pytest.mark.xfail(strict=True)
def test_a_refusal_naming_no_remedy_fails_with_the_subject_and_the_tag() -> None:
    answers = {"chore: accepted": None, "pref-fixture: x": UNKNOWN}

    [failure] = unsignposted_refusals(answers, "v1.2.3")

    assert "'pref-fixture: x'" in failure
    assert "v1.2.3" in failure
