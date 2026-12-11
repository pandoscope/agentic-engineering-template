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

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import validator_core  # noqa: E402  (path bootstrap above)

ID_KEY = "id"
RETIRED_KEY = "retired"
# DECISION:SCOPE — `successors` is required on every entry and empty
# when no rule took over, the way `doc` is required-but-nullable on a
# rule: a missing key stays a defect rather than an ambiguity.
RETIRED_ENTRY_KEYS = ("id", "date", "successors")
MAX_ID_LENGTH = 24
PROPOSALS_DIR = "proposals"

# A word holds lowercase letters and digits, with at least one letter:
# `utf8-only` is an id, `rule-2` is not. The digits before the first
# letter are matched apart, so a word matches one way only. The count of
# words has no limit of its own; `MAX_ID_LENGTH` bounds the id.
_WORD = r"[0-9]*[a-z][a-z0-9]*"
_ID_RE = re.compile(rf"{_WORD}(?:-{_WORD})*")
_REFERENCE_RE = re.compile(r"\[\[([^\[\]]*)\]\]")


def id_error(value: object) -> str | None:
    """Why ``value`` is not a valid rule id, or None when it is.

    Valid: one word or several words joined by hyphens, at most
    ``MAX_ID_LENGTH`` characters, each word of lowercase letters and
    digits with at least one letter. Returns the reason as a phrase that
    completes "id <value> …", or None.
    """
    if not isinstance(value, str) or not _ID_RE.fullmatch(value):
        return (
            "breaks the grammar: one word or several words joined by hyphens,"
            " each word of lowercase letters and digits, with at least one letter"
        )
    if len(value) > MAX_ID_LENGTH:
        return f"is {len(value)} characters, over the limit of {MAX_ID_LENGTH}"
    return None


def references(text: str) -> list[str]:
    """The ids ``text`` refers to (``[[id]]``), in order of appearance.

    Returns each bracketed content verbatim, valid id or not, so a
    malformed reference surfaces as an id the set does not hold.
    """
    return _REFERENCE_RE.findall(text)


def render_text(text: str) -> str:
    """Rule text as the render prints it: each ``[[id]]`` as its bare id."""
    return _REFERENCE_RE.sub(lambda match: match.group(1), text)


def _rule_name(index: int, rule: dict) -> str:
    """How an error names a rule: its index, then its id or its text."""
    rule_id = rule.get(ID_KEY)
    if isinstance(rule_id, str) and id_error(rule_id) is None:
        return f"rules[{index}] {rule_id!r}"
    return f"rules[{index}] ({rule.get('rule')!r})"


def retired_ids(data: dict) -> list[str]:
    """The ids on the retired list, in list order (shape-checked or not)."""
    entries = data.get(RETIRED_KEY, [])
    if not isinstance(entries, list):
        return []
    return [entry.get("id") for entry in entries if isinstance(entry, dict)]


def _retired_shape_errors(entries: object) -> list[str]:
    """Shape errors of the retired list: entries, ids, dates, successors."""
    if not isinstance(entries, list):
        return [f"{RETIRED_KEY!r} must be a list"]
    errors: list[str] = []
    seen: dict[str, int] = {}
    for index, entry in enumerate(entries):
        where = f"{RETIRED_KEY}[{index}]"
        if not isinstance(entry, dict) or tuple(entry) != RETIRED_ENTRY_KEYS:
            got = list(entry) if isinstance(entry, dict) else entry
            errors.append(
                f"{where}: keys must be exactly {list(RETIRED_ENTRY_KEYS)}, got {got!r}"
            )
            continue
        rule_id = entry["id"]
        problem = id_error(rule_id)
        if problem:
            errors.append(f"{where}: id {rule_id!r} {problem}")
        elif rule_id in seen:
            errors.append(
                f"{where} {rule_id!r}: retired twice (also {RETIRED_KEY}[{seen[rule_id]}])"
            )
        else:
            seen[rule_id] = index
        date = entry["date"]
        if not isinstance(date, str) or not validator_core.DATE_RE.fullmatch(date):
            errors.append(f"{where} {rule_id!r}: date={date!r} is not YYYY-MM-DD")
        successors = entry["successors"]
        if not isinstance(successors, list) or not all(
            isinstance(successor, str) for successor in successors
        ):
            errors.append(
                f"{where} {rule_id!r}: successors={successors!r} must be a list of ids"
            )
        elif rule_id in successors:
            errors.append(f"{where} {rule_id!r}: names itself as its successor")
    return errors


def _active_id_errors(rules: list[dict], retired: set[str]) -> list[str]:
    """Malformed, duplicate and retired ids of the active rules.

    A missing id is a schema error, reported before this runs.
    """
    errors: list[str] = []
    seen: dict[str, int] = {}
    for index, rule in enumerate(rules):
        rule_id = rule[ID_KEY]
        problem = id_error(rule_id)
        if problem:
            errors.append(f"{_rule_name(index, rule)}: id {rule_id!r} {problem}")
            continue
        if rule_id in seen:
            errors.append(
                f"{_rule_name(index, rule)}: id already held by rules[{seen[rule_id]}]"
                " — ids are unique in the set"
            )
            continue
        seen[rule_id] = index
        if rule_id in retired:
            errors.append(
                f"{_rule_name(index, rule)}: id is on the retired list — a "
                "retired id is never given to another rule"
            )
    return errors


def _reference_errors(
    rules: list[dict], active: set[str], retired: set[str]
) -> list[str]:
    """Self-references, dangling references and unclosed `[[` in rule text.

    A ``]]`` that closes no reference is ordinary text and no error.
    """
    errors: list[str] = []
    for index, rule in enumerate(rules):
        text = rule.get("rule")
        if not isinstance(text, str):
            continue
        name = _rule_name(index, rule)
        for target in references(text):
            if target == rule.get(ID_KEY):
                errors.append(f"{name}: refers to itself ([[{target}]])")
            elif target in retired:
                errors.append(
                    f"{name}: refers to [[{target}]], a retired id — point it at "
                    "the successor, or drop the reference"
                )
            elif target not in active:
                errors.append(
                    f"{name}: refers to [[{target}]], an id the set does not hold"
                )
        leftover = _REFERENCE_RE.sub("", text)
        if "[[" in leftover:
            errors.append(f"{name}: an opening [[ that no ]] closes in {text!r}")
    return errors


def validate_ids(data: dict) -> list[str]:
    """Id, reference and retired-list errors of a parsed source file.

    ``data`` is a source file whose rules already passed the schema
    check (each a dict). Returns error strings naming the rule — index,
    then id or text — and the offending id; empty when every rule
    carries a unique valid id, every reference in a rule's text names
    another active rule, and the retired list is well formed, disjoint
    from the active ids, and names only known successors.
    """
    rules = data.get("rules", [])
    entries = data.get(RETIRED_KEY, [])
    errors = _retired_shape_errors(entries)
    retired = {rule_id for rule_id in retired_ids(data) if isinstance(rule_id, str)}
    errors.extend(_active_id_errors(rules, retired))
    active = {rule.get(ID_KEY) for rule in rules if isinstance(rule.get(ID_KEY), str)}
    errors.extend(_reference_errors(rules, active, retired))
    # DECISION:SCOPE — the ticket lists no successor check; a successor
    # that names no rule would be the very dangling reference ids exist
    # to prevent, so it fails like one.
    if isinstance(entries, list):
        for index, entry in enumerate(entries):
            if not isinstance(entry, dict) or not isinstance(
                entry.get("successors"), list
            ):
                continue
            for successor in entry["successors"]:
                if successor not in active and successor not in retired:
                    errors.append(
                        f"{RETIRED_KEY}[{index}] {entry.get('id')!r}: successor "
                        f"{successor!r} is neither an active nor a retired id"
                    )
    return errors


def lifecycle_errors(old_data: dict, new_data: dict) -> list[str]:
    """Errors of one change to the source file's ids, old side to new.

    Both sides must already validate. The retired list only grows: an
    entry of the old side reappears unchanged on the new side. An id
    that leaves the active set lands on the retired list, so no later
    rule can take it. Returns one error per offending id; empty when
    the change keeps both promises.
    """
    errors: list[str] = []
    new_entries = new_data.get(RETIRED_KEY, [])
    for entry in old_data.get(RETIRED_KEY, []):
        if entry not in new_entries:
            errors.append(
                f"{RETIRED_KEY}: the entry for {entry['id']!r} was dropped or "
                "changed — the retired list only grows"
            )
    new_known = {rule[ID_KEY] for rule in new_data.get("rules", [])}
    new_known.update(retired_ids(new_data))
    for rule in old_data.get("rules", []):
        if rule[ID_KEY] not in new_known:
            errors.append(
                f"{rule[ID_KEY]!r} left the active set without a retired entry — "
                "retire it, naming any successors, so no other rule can take it"
            )
    return errors


def document_errors(name: str, text: str, data: dict) -> list[str]:
    """Errors of the references in one proposal or drift flag.

    ``name`` labels the document in each message, ``text`` is its
    content and ``data`` the validated source file. A document may
    cite an active or a retired id; returns one error per reference to
    any other id, empty when there is none.
    """
    known = {rule[ID_KEY] for rule in data.get("rules", [])}
    known.update(retired_ids(data))
    return [
        f"{name}: refers to [[{target}]], an id that is neither active nor retired"
        for target in references(text)
        if target not in known
    ]


def proposal_errors(root: str, data: dict) -> list[str]:
    """Errors of the references in every Markdown file under ``proposals/``.

    ``root`` is the store checkout, ``data`` its validated source file.
    A store without a ``proposals/`` directory has no proposals — the
    directory appears with its first file — so it returns no errors.
    """
    # DECISION:SCOPE — "a proposal or a drift flag" read as every `.md`
    # file directly under `proposals/`, where the extraction skill writes
    # both; nothing else under the directory is read.
    directory = os.path.join(root, PROPOSALS_DIR)
    if not os.path.isdir(directory):
        return []
    errors: list[str] = []
    for name in sorted(os.listdir(directory)):
        if not name.endswith(".md"):
            continue
        with open(os.path.join(directory, name), encoding="utf-8") as handle:
            text = handle.read()
        errors.extend(document_errors(f"{PROPOSALS_DIR}/{name}", text, data))
    return errors
