"""Rule ids of the active preference set, and the references to them.

Copier-vendored from the agentic-engineering-template decision-memory
subtemplate — change it there, pull via `copier update`.

Every rule in `preferences.json` carries a short unique `id`. A rule's
text, a proposal or a drift flag refers to another rule by writing its
id in double square brackets (`[[failure-noticed]]`); the render prints
the bare id. Ids that left the active set stay on the source file's
`retired` list, so an append-only decision record that cites one never
dangles and the id is never given to another rule.

Contract authority: docs/conventions.md § Rule ids. Stdlib only — both
the CI guard and the render import this file through
``decision_validator``.
"""

from __future__ import annotations

ID_KEY = "id"
RETIRED_KEY = "retired"
RETIRED_ENTRY_KEYS = ("id", "date", "successors")
MAX_ID_LENGTH = 24
PROPOSALS_DIR = "proposals"


def id_error(value: object) -> str | None:
    """Why ``value`` is not a valid rule id, or None when it is."""
    raise NotImplementedError


def references(text: str) -> list[str]:
    """The ids ``text`` refers to, in order of appearance."""
    raise NotImplementedError


def render_text(text: str) -> str:
    """Rule text as the render prints it: each reference as its bare id."""
    raise NotImplementedError


def validate_ids(data: dict) -> list[str]:
    """Id, reference and retired-list errors of a parsed source file."""
    raise NotImplementedError


def lifecycle_errors(old_data: dict, new_data: dict) -> list[str]:
    """Errors of one change to the source file's ids, old side to new."""
    raise NotImplementedError


def document_errors(name: str, text: str, data: dict) -> list[str]:
    """Errors of the references in one proposal or drift flag."""
    raise NotImplementedError


def proposal_errors(root: str, data: dict) -> list[str]:
    """Errors of the references in every file under ``proposals/``."""
    raise NotImplementedError
