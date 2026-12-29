"""Every rendered job takes its runner from AGENTIC_RUNNER, or from the answer.

The variable is #411, the answer `agentic_actions_runner` #172 and #400.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

from tests.render_support import render_answers

SUBTEMPLATES = ["template", "session-memory", "decision-memory", "evidence-memory"]
RUNNERS = [
    pytest.param("own-runner-label", "own-runner-label", id="label"),
    pytest.param("[self-hosted, my-label]", ["self-hosted", "my-label"], id="list"),
    # An apostrophe ends an expression's string literal,
    # and YAML reads a bare `on` or `1` as a bool or an int.
    pytest.param("[it's, on, 1]", ["it's", "on", "1"], id="quoting"),
]
# The one form of `runs-on:`: a non-empty variable wins, else the answer.
# A string literal of a GitHub expression doubles each quote inside it.
RUNS_ON = re.compile(
    r"\$\{\{ vars\.AGENTIC_RUNNER && fromJSON\(vars\.AGENTIC_RUNNER\)"
    r" \|\| fromJSON\('((?:[^']|'')*)'\) \}\}"
)


def fallback_runners(stamp: Path) -> dict[tuple[str, str], str | list[str]]:
    """The runner of each job of a stamp where AGENTIC_RUNNER is not set.

    Args:
        stamp: root of a rendered project or store.

    Returns:
        The label or the label list, by workflow file name and job name.

    Raises:
        AssertionError: the stamp has no job, or a job does not take its
            runner from the variable first.
    """
    runners = {}
    for path in sorted((stamp / ".github" / "workflows").glob("*.yml")):
        for name, job in yaml.safe_load(path.read_text()).get("jobs", {}).items():
            if "uses" in job:  # a reusable-workflow call has no runner
                continue
            expression = RUNS_ON.fullmatch(str(job.get("runs-on")))
            assert expression, (path.name, name, job.get("runs-on"))
            literal = expression.group(1).replace("''", "'")
            runners[path.name, name] = json.loads(literal)
    assert runners, f"no rendered jobs found in {stamp}"
    return runners


@pytest.mark.xfail(strict=True)
@pytest.mark.parametrize("subtemplate", SUBTEMPLATES)
@pytest.mark.parametrize(("answer", "runner"), RUNNERS)
def test_every_job_reads_the_variable_and_falls_back_to_the_answer(
    tmp_path: Path,
    base_answers: dict[str, str],
    subtemplate: str,
    answer: str,
    runner: str | list[str],
) -> None:
    """A workflow copied verbatim keeps `ubuntu-latest` whatever the
    answer says: gate-rerun.yml did, while its siblings rendered the
    answer. Checking every job of every rendered workflow catches the
    next one.
    """
    answers = {
        **base_answers,
        "agentic_subtemplate": subtemplate,
        "agentic_actions_runner": answer,
    }
    stamp = render_answers(tmp_path, answers, "stamp")

    for job, fallback in fallback_runners(stamp).items():
        assert fallback == runner, job
