"""The store layer under test, and the record factories every suite uses.

Copier-vendored from the agentic-engineering-template guard
subtemplate — change it there, pull via `copier update`.

The store's modules are plain files, not a package: this puts their two
directories on `sys.path` once, so every suite beside it imports them by
bare name the way the scripts themselves do.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

STORE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUARDS_DIR = os.path.join(os.path.dirname(STORE_DIR), "guards")
sys.path.insert(0, STORE_DIR)
sys.path.insert(0, GUARDS_DIR)

import budget as store_budget  # noqa: E402,F401
import config as store_config  # noqa: E402,F401
import decision_validator  # noqa: E402,F401
import extraction  # noqa: E402,F401
import guards  # noqa: E402,F401
import preference_ids  # noqa: E402,F401
import preferences_guard as guard  # noqa: E402,F401
import promotion_mark  # noqa: E402,F401
import render_preferences  # noqa: E402,F401
import replay  # noqa: E402,F401
import replay_cases  # noqa: E402,F401
import similarity  # noqa: E402,F401
import similarity_measure  # noqa: E402,F401


def make_record(record_id, chosen_slot, stream="cold", options=None):
    return {
        "v": 1,
        "type": "decision",
        "id": record_id,
        "date": "2026-07-15",
        "project": "factory",
        "question": "q?",
        "context": "ctx",
        "options": options
        or [
            {
                "slot": 1,
                "label": "a",
                "role": "prediction+recommendation",
                "rules_cited": [],
                "reasoning": "because the old rule said so",
            },
            {"slot": 2, "label": "b", "if_clause": "if x"},
        ],
        "prediction_stream": stream,
        "artifact_ref": None,
        "chosen_slot": chosen_slot,
        "chosen": "a",
        "rejections": [],
        "outcome": "hit",
    }


def make_prediction(record_id, slot, rules=()):
    return {"id": record_id, "predicted_slot": slot, "rules_cited": list(rules)}


def id_for(text):
    """A valid rule id derived from ``text``: its first letter-only words.

    Two or three words, at most 24 characters; a one-word text gets a
    ``rule-`` prefix. Fixtures stay readable without naming every id.
    """
    words = re.findall(r"[a-z]+", text.lower())
    if len(words) < 2:
        words = ["rule", *words]
    chosen = words[:2]
    if len(words) > 2 and len("-".join(words[:3])) <= 24:
        chosen = words[:3]
    return "-".join(chosen)


def make_rule(
    text="a short rule.",
    confirmed=1,
    independent=0,
    last="2026-07-15",
    doc=None,
    rule_id=None,
):
    return {
        "id": rule_id if rule_id is not None else id_for(text),
        "rule": text,
        "confirmed": confirmed,
        "independent": independent,
        "last": last,
        "doc": doc,
    }


def make_preferences(*rules, retired=None):
    data = {"rules": list(rules)}
    if retired is not None:
        data["retired"] = list(retired)
    return data


def retired_entry(rule_id, successors=(), date="2026-12-10"):
    return {"id": rule_id, "date": date, "successors": list(successors)}


def source_text(*rules):
    return json.dumps(make_preferences(*rules))


def contest_record(record_id, chosen_slot, slot_rules):
    """A record whose options cite rules — a decided contest fixture.

    ``slot_rules`` maps slot -> list of cited rule texts.
    """
    options = [
        {"slot": slot, "label": f"option {slot}", "rules_cited": list(rules)}
        for slot, rules in sorted(slot_rules.items())
    ]
    options[0]["role"] = "prediction"
    return dict(make_record(record_id, chosen_slot), options=options)


class StoreRepoCase(unittest.TestCase):
    """A throwaway git repository with an empty `decisions/`, per test."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        os.makedirs(os.path.join(self.root, "decisions"))
        self._git("init", "-q")
        self._git("config", "user.email", "t@e.st")
        self._git("config", "user.name", "test")
        self._commit("chore: initialize repository", allow_empty=True)

    def _git(self, *args):
        subprocess.run(["git", "-C", self.root, *args], check=True, capture_output=True)

    def _commit(self, subject, allow_empty=False):
        self._git("add", "-A")
        args = ["commit", "-qm", subject]
        if allow_empty:
            args.insert(1, "--allow-empty")
        self._git(*args)
        return subprocess.run(
            ["git", "-C", self.root, "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    def _add_record(self, suffix, **fields):
        record = make_record(f"202607{suffix}T143205Z-case", 1)
        record.update(fields)
        path = os.path.join(self.root, "decisions", f"{record['id']}.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(record, handle)
        self._commit(f"decision(f): case-{suffix} — a")
        return record["id"]
