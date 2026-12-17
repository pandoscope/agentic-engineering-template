"""Reads the release bot's token requests out of rendered workflows.

A workflow mints the bot's token with `actions/create-github-app-token`,
and names what the token may do as `permission-<name>: <level>` inputs.
GitHub spells the name with hyphens there (`permission-pull-requests`);
`org.yml` and the `agentic_release_bot_permissions` answer spell it with
underscores (`pull_requests`). Everything here speaks the answer's
spelling.
"""

from __future__ import annotations

from pathlib import Path

import yaml

TOKEN_ACTION = "actions/create-github-app-token@"
PERMISSION_INPUT = "permission-"

# A level ranks above another when it grants more: `write` includes `read`.
LEVELS = {"read": 1, "write": 2}


def token_steps(workflow: Path) -> list[tuple[str, dict[str, str]]]:
    """Every step of ``workflow`` that mints a GitHub App token.

    Args:
        workflow: path to a rendered workflow file.

    Returns:
        One ``(where, permissions)`` pair per minting step, in file
        order. ``where`` names the file, the job and the step, for error
        messages. ``permissions`` maps each permission the step names,
        in the answer's spelling, to the level the step asks for; it is
        empty when the step names none.

    Raises:
        yaml.YAMLError: the file is not YAML.
    """
    data = yaml.safe_load(workflow.read_text())
    steps: list[tuple[str, dict[str, str]]] = []
    for job_name, job in (data.get("jobs") or {}).items():
        for index, step in enumerate(job.get("steps") or []):
            if not str(step.get("uses", "")).startswith(TOKEN_ACTION):
                continue
            label = step.get("name") or step.get("id") or f"step {index}"
            where = f"{workflow.name} (job {job_name}, step {label!r})"
            inputs = step.get("with") or {}
            permissions = {
                key.removeprefix(PERMISSION_INPUT).replace("-", "_"): str(level)
                for key, level in inputs.items()
                if key.startswith(PERMISSION_INPUT)
            }
            steps.append((where, permissions))
    return steps


def _rank(level: str, where: str) -> int:
    if level not in LEVELS:
        msg = f"{where}: level {level!r} is neither of {sorted(LEVELS)}"
        raise ValueError(msg)
    return LEVELS[level]


def excess_requests(workflow: Path, answer: dict[str, str]) -> list[str]:
    """What the minting steps of ``workflow`` ask beyond ``answer``.

    Args:
        workflow: path to a rendered workflow file.
        answer: the `agentic_release_bot_permissions` answer, mapping a
            permission name to `read` or `write`.

    Returns:
        One message per finding, empty when every step fits the answer:
        a step that names no permission (its token would carry all the
        installation holds), a permission the answer lacks, and a level
        above the answer's. Each message names the workflow, the
        permission and both levels.

    Raises:
        ValueError: a step or the answer carries a level other than
            `read` or `write`.
    """
    findings: list[str] = []
    for where, permissions in token_steps(workflow):
        if not permissions:
            findings.append(f"{where} names no permission-* input")
        for name, asked in sorted(permissions.items()):
            asked_rank = _rank(asked, where)
            if name not in answer:
                findings.append(
                    f"{where} asks {name}: {asked}, the answer has no {name}"
                )
                continue
            granted = answer[name]
            if asked_rank > _rank(granted, "agentic_release_bot_permissions"):
                findings.append(
                    f"{where} asks {name}: {asked}, the answer grants {name}: {granted}"
                )
    return findings
