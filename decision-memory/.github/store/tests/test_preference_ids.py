"""Rule ids: the grammar, references between rules, the retired list,
and the checks the render and the guards share.

Copier-vendored from the agentic-engineering-template guard
subtemplate — change it there, pull via `copier update`. Run the whole
layer from the repo root:

    python -m unittest discover --start-directory .github/store/tests
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest

from store_support import (
    decision_validator,
    guards,
    make_preferences,
    make_rule,
    preference_ids,
    render_preferences,
    replay_cases,
    retired_entry,
)

FAILURE_NOTICED = make_rule(
    text="Never lets an unhandled failure go unnoticed.",
    rule_id="failure-noticed",
)
LOOP_LIMIT = make_rule(
    text=(
        "Stops a loop that does not converge at a small fixed limit and "
        "treats the stop as a failure ([[failure-noticed]])."
    ),
    rule_id="loop-limit",
)


def errors_of(data):
    return decision_validator.validate_preferences(data)


class IdGrammarTests(unittest.TestCase):
    """One word or several words joined by hyphens, at most 24 chars; a
    word holds lowercase letters and digits, with at least one letter.
    The count of words has no limit of its own."""

    def test_two_and_three_words_are_valid(self):
        for value in ("loop-limit", "failure-noticed", "one-two-three"):
            with self.subTest(value=value):
                self.assertIsNone(preference_ids.id_error(value))

    def test_four_words_are_valid(self):
        for value in (
            "one-home-per-fact",
            "no-error-no-evidence",
            "one-name-per-thing",
        ):
            with self.subTest(value=value):
                self.assertIsNone(preference_ids.id_error(value))

    def test_one_word_is_valid(self):
        self.assertIsNone(preference_ids.id_error("idempotency"))

    def test_the_validation_accepts_a_set_of_such_ids(self):
        ids = (
            "one-home-per-fact",
            "no-error-no-evidence",
            "one-name-per-thing",
            "idempotency",
        )
        data = make_preferences(
            *(make_rule(text=f"Rule {rule_id}.", rule_id=rule_id) for rule_id in ids)
        )
        self.assertEqual(errors_of(data), [])

    def test_a_word_may_hold_digits_beside_a_letter(self):
        for value in ("utf8-only", "only-utf8", "4k-screen", "a1-b2-c3", "utf8"):
            with self.subTest(value=value):
                self.assertIsNone(preference_ids.id_error(value))

    def test_a_word_of_digits_alone_is_refused(self):
        for value in ("rule-2", "2024-only", "loop-42-limit", "42"):
            with self.subTest(value=value):
                self.assertIsNotNone(preference_ids.id_error(value))

    def test_an_empty_word_is_refused(self):
        for value in ("loop-limit-", "-loop-limit", "loop--limit", "-", ""):
            with self.subTest(value=value):
                self.assertIsNotNone(preference_ids.id_error(value))

    def test_twenty_four_characters_is_the_limit(self):
        self.assertIsNone(preference_ids.id_error("abcdefghijk-lmnopqrstuvw"))
        self.assertIsNone(preference_ids.id_error("a-b-c-d-e-f-g-h-i-j-k-lm"))
        self.assertIsNone(preference_ids.id_error("abcdefghijklmnopqrstuvwx"))

    def test_twenty_five_characters_is_refused(self):
        for value in (
            "abcdefghijkl-mnopqrstuvwx",
            "a-b-c-d-e-f-g-h-i-j-k-l-m",
            "abcdefghijklmnopqrstuvwxy",
        ):
            with self.subTest(value=value):
                self.assertEqual(len(value), 25)
                self.assertIsNotNone(preference_ids.id_error(value))

    def test_ids_breaking_the_grammar_are_refused(self):
        for value in (
            "Loop-limit",
            "loop_limit",
            "Utf8-only",
            "loop limit",
            7,
            None,
        ):
            with self.subTest(value=value):
                self.assertIsNotNone(preference_ids.id_error(value))

    def test_the_grammar_error_states_the_grammar(self):
        for value in ("loop--limit", "rule-2", "Loop-limit", None):
            with self.subTest(value=value):
                message = preference_ids.id_error(value)
                self.assertIn("one word or several words joined by hyphens", message)
                self.assertIn(
                    "lowercase letters and digits, with at least one letter", message
                )
                self.assertNotIn("two or three", message)


class ReferenceTests(unittest.TestCase):
    def test_references_are_listed_in_order(self):
        self.assertEqual(
            preference_ids.references("see [[loop-limit]] and [[failure-noticed]]."),
            ["loop-limit", "failure-noticed"],
        )

    def test_text_without_references_lists_none(self):
        self.assertEqual(preference_ids.references("a plain rule."), [])

    def test_the_render_prints_a_reference_as_its_bare_id(self):
        self.assertEqual(
            preference_ids.render_text("as before ([[failure-noticed]])."),
            "as before (failure-noticed).",
        )


class RenderLabelTests(unittest.TestCase):
    def test_each_line_is_labelled_with_its_id(self):
        rendered = decision_validator.render_preferences(
            make_preferences(FAILURE_NOTICED, LOOP_LIMIT)
        )
        self.assertEqual(
            rendered,
            "failure-noticed: Never lets an unhandled failure go unnoticed.\n"
            "loop-limit: Stops a loop that does not converge at a small fixed "
            "limit and treats the stop as a failure (failure-noticed).\n",
        )

    def test_a_valid_set_with_references_and_retired_ids_has_no_errors(self):
        data = make_preferences(
            FAILURE_NOTICED,
            LOOP_LIMIT,
            retired=[retired_entry("loop-cap", successors=["loop-limit"])],
        )
        self.assertEqual(errors_of(data), [])

    def test_the_rendered_file_matches_a_fresh_render(self):
        with tempfile.TemporaryDirectory() as root:
            data = make_preferences(FAILURE_NOTICED, LOOP_LIMIT)
            _write(
                root, "preferences.json", decision_validator.serialize_preferences(data)
            )
            self.assertEqual(render_preferences.main(["render", "--root", root]), 0)
            self.assertEqual(render_preferences.main(["check", "--root", root]), 0)
            self.assertEqual(guards.check_corpus(root), [])
            with open(
                os.path.join(root, "preferences.txt"), encoding="utf-8"
            ) as handle:
                lines = handle.read().splitlines()
            self.assertEqual(
                [line.split(": ", 1)[0] for line in lines],
                ["failure-noticed", "loop-limit"],
            )


def _without_id():
    rule = make_rule(text="A rule nobody named.")
    del rule["id"]
    return make_preferences(rule)


def _bad_grammar():
    return make_preferences(make_rule(text="A rule.", rule_id="Bad_Id"))


def _duplicate_id():
    return make_preferences(
        make_rule(text="One rule.", rule_id="same-name"),
        make_rule(text="Another rule.", rule_id="same-name"),
    )


def _dangling_reference():
    return make_preferences(
        make_rule(text="Leans on [[ghost-rule]].", rule_id="leaning-rule")
    )


def _reference_to_a_retired_id():
    return make_preferences(
        make_rule(text="Leans on [[old-rule]].", rule_id="leaning-rule"),
        retired=[retired_entry("old-rule")],
    )


def _self_reference():
    return make_preferences(
        make_rule(text="Holds as [[circular-rule]] says.", rule_id="circular-rule")
    )


def _unclosed_opening():
    return make_preferences(
        make_rule(text="Marks an unfinished note as [[draft.", rule_id="draft-marker")
    )


def _retired_id_given_to_a_rule():
    return make_preferences(
        make_rule(text="A new rule under an old name.", rule_id="old-rule"),
        retired=[retired_entry("old-rule")],
    )


# Each error of the shared validation: the fixture, then the strings the
# message must carry — the rule (its index or its text) and the id.
SET_ERRORS = {
    "a rule without an id": (_without_id, ["rules[0]", "A rule nobody named.", "id"]),
    "an id that breaks the grammar": (_bad_grammar, ["rules[0]", "'Bad_Id'"]),
    "two rules with one id": (_duplicate_id, ["rules[1]", "rules[0]", "'same-name'"]),
    "a reference to an id the set does not hold": (
        _dangling_reference,
        ["rules[0]", "'leaning-rule'", "ghost-rule"],
    ),
    "a reference to a retired id": (
        _reference_to_a_retired_id,
        ["rules[0]", "'leaning-rule'", "old-rule"],
    ),
    "an opening [[ that no ]] closes": (
        _unclosed_opening,
        ["rules[0]", "'draft-marker'", "[["],
    ),
    "a rule that refers to itself": (_self_reference, ["rules[0]", "'circular-rule'"]),
    "a rule whose id is on the retired list": (
        _retired_id_given_to_a_rule,
        ["rules[0]", "'old-rule'", "retired"],
    ),
}


class SharedValidationTests(unittest.TestCase):
    """Every error fails the validation with a message naming rule and id."""

    def test_each_error_names_the_rule_and_the_id(self):
        for name, (fixture, needles) in SET_ERRORS.items():
            with self.subTest(error=name):
                errors = errors_of(fixture())
                self.assertTrue(errors, name)
                joined = "\n".join(errors)
                for needle in needles:
                    self.assertIn(needle, joined)

    def test_each_error_fails_the_render(self):
        for name, (fixture, needles) in SET_ERRORS.items():
            with self.subTest(error=name), tempfile.TemporaryDirectory() as root:
                _write(root, "preferences.json", json.dumps(fixture()))
                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr):
                    status = render_preferences.main(["render", "--root", root])
                self.assertEqual(status, 1)
                self.assertFalse(os.path.exists(os.path.join(root, "preferences.txt")))
                for needle in needles:
                    self.assertIn(needle, stderr.getvalue())

    def test_each_error_fails_the_guards(self):
        for name, (fixture, needles) in SET_ERRORS.items():
            with self.subTest(error=name), tempfile.TemporaryDirectory() as root:
                _write(root, "preferences.json", json.dumps(fixture()))
                _write(root, "preferences.txt", "")
                errors = guards.check_corpus(root)
                self.assertTrue(errors)
                for needle in needles:
                    self.assertIn(needle, "\n".join(errors))


class StrayClosingBracketTests(unittest.TestCase):
    """A `]]` that closes no reference is ordinary text and no error."""

    def test_a_closing_pair_without_an_opening_is_no_error(self):
        data = make_preferences(
            make_rule(
                text="Writes nested indexing as a[b[0]] with no spaces.",
                rule_id="index-style",
            )
        )
        self.assertEqual(errors_of(data), [])

    def test_a_closing_pair_after_a_reference_is_no_error(self):
        data = make_preferences(
            FAILURE_NOTICED,
            make_rule(
                text="Cites [[failure-noticed]] and indexes as a[b[0]].",
                rule_id="index-style",
            ),
        )
        self.assertEqual(errors_of(data), [])


class RetiredListShapeTests(unittest.TestCase):
    def test_an_entry_holds_exactly_id_date_and_successors(self):
        entry = retired_entry("old-rule")
        entry["why"] = "renamed"
        self.assertTrue(errors_of(make_preferences(retired=[entry])))

    def test_an_entry_needs_a_date(self):
        entry = retired_entry("old-rule", date="last week")
        self.assertTrue(errors_of(make_preferences(retired=[entry])))

    def test_a_retired_id_follows_the_grammar(self):
        self.assertTrue(errors_of(make_preferences(retired=[retired_entry("Old")])))

    def test_an_id_is_retired_once(self):
        data = make_preferences(retired=[retired_entry("old-rule")] * 2)
        self.assertTrue(errors_of(data))

    def test_a_successor_is_an_id_the_set_holds_or_retired(self):
        data = make_preferences(
            retired=[retired_entry("old-rule", successors=["ghost-rule"])]
        )
        errors = errors_of(data)
        self.assertTrue(any("old-rule" in e and "ghost-rule" in e for e in errors))

    def test_the_list_is_optional(self):
        self.assertEqual(errors_of(make_preferences(FAILURE_NOTICED)), [])


class ProposalReferenceTests(unittest.TestCase):
    """A proposal or drift flag may cite an active or a retired id."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        data = make_preferences(FAILURE_NOTICED, retired=[retired_entry("old-rule")])
        _write(
            self.root,
            "preferences.json",
            decision_validator.serialize_preferences(data),
        )
        _write(
            self.root, "preferences.txt", decision_validator.render_preferences(data)
        )
        os.makedirs(os.path.join(self.root, "proposals"))

    def test_active_and_retired_ids_may_be_cited(self):
        _write(
            self.root,
            "proposals/2026-12-10-drift-x.md",
            "Contradicts [[failure-noticed]]; replaces [[old-rule]].\n",
        )
        self.assertEqual(guards.check_corpus(self.root), [])
        self.assertEqual(render_preferences.main(["check", "--root", self.root]), 0)

    def test_an_unknown_id_fails_the_guards_and_the_render(self):
        _write(
            self.root,
            "proposals/2026-12-10-drift-x.md",
            "Contradicts [[ghost-rule]].\n",
        )
        errors = guards.check_corpus(self.root)
        self.assertTrue(
            any("2026-12-10-drift-x.md" in e and "ghost-rule" in e for e in errors)
        )
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            self.assertEqual(
                render_preferences.main(["render", "--root", self.root]), 1
            )
        self.assertIn("ghost-rule", stderr.getvalue())

    def test_document_errors_name_the_file_and_the_id(self):
        data = make_preferences(FAILURE_NOTICED)
        errors = preference_ids.document_errors("x.md", "see [[ghost-rule]]", data)
        self.assertEqual(len(errors), 1)
        self.assertIn("x.md", errors[0])
        self.assertIn("ghost-rule", errors[0])


def _source(*rules, retired=None):
    return decision_validator.serialize_preferences(
        make_preferences(*rules, retired=retired)
    )


class IdLifecycleTests(unittest.TestCase):
    """What a commit may do to ids: one classifier feeds both guards."""

    def classify(self, old, new, subject="pref-compact: rework the set"):
        return guards.classify_preferences_change(old, new, subject)

    def test_a_rename_retires_the_old_id_and_names_its_successor(self):
        old = _source(make_rule(text="Caps loops.", rule_id="loop-cap", confirmed=4))
        new = _source(
            make_rule(text="Caps loops.", rule_id="loop-limit", confirmed=4),
            retired=[retired_entry("loop-cap", successors=["loop-limit"])],
        )
        self.assertEqual(self.classify(old, new), ("rewrite", []))

    def test_a_reword_keeps_its_id_and_counters(self):
        old = _source(make_rule(text="Caps loops.", rule_id="loop-limit", confirmed=4))
        new = _source(
            make_rule(text="Caps every loop.", rule_id="loop-limit", confirmed=4)
        )
        self.assertEqual(self.classify(old, new), ("rewrite", []))

    def test_a_split_starts_each_successor_with_the_old_counters(self):
        old = _source(
            make_rule(
                text="Caps loops and retries.",
                rule_id="loop-cap",
                confirmed=4,
                independent=2,
            )
        )
        new = _source(
            make_rule(
                text="Caps loops.", rule_id="loop-limit", confirmed=4, independent=2
            ),
            make_rule(
                text="Caps retries.", rule_id="retry-limit", confirmed=4, independent=2
            ),
            retired=[
                retired_entry("loop-cap", successors=["loop-limit", "retry-limit"])
            ],
        )
        self.assertEqual(self.classify(old, new), ("rewrite", []))

    def test_a_retired_id_is_never_given_to_another_rule(self):
        old = _source(
            make_rule(text="Caps loops.", rule_id="loop-limit"),
            retired=[retired_entry("loop-cap", successors=["loop-limit"])],
        )
        new = _source(
            make_rule(text="Caps loops.", rule_id="loop-limit"),
            make_rule(text="Caps something else.", rule_id="loop-cap"),
            retired=[retired_entry("loop-cap", successors=["loop-limit"])],
        )
        kind, errors = self.classify(old, new, "pref-promote: loop cap")
        self.assertEqual(kind, "invalid")
        self.assertTrue(any("loop-cap" in e and "retired" in e for e in errors))

    def test_an_id_dropped_from_the_retired_list_is_refused(self):
        old = _source(
            make_rule(text="Caps loops.", rule_id="loop-limit"),
            retired=[retired_entry("loop-cap", successors=["loop-limit"])],
        )
        new = _source(make_rule(text="Caps loops.", rule_id="loop-limit"))
        kind, errors = self.classify(old, new)
        self.assertEqual(kind, "rewrite")
        self.assertTrue(any("loop-cap" in e for e in errors))

    def test_a_removed_rule_must_retire_its_id(self):
        old = _source(
            make_rule(text="Caps loops.", rule_id="loop-limit"),
            make_rule(text="Dead rule.", rule_id="dead-rule"),
        )
        new = _source(make_rule(text="Caps loops.", rule_id="loop-limit"))
        kind, errors = self.classify(old, new)
        self.assertEqual(kind, "rewrite")
        self.assertTrue(any("dead-rule" in e and "retired" in e for e in errors))

    def test_a_removal_that_retires_its_id_is_accepted(self):
        old = _source(
            make_rule(text="Caps loops.", rule_id="loop-limit"),
            make_rule(text="Dead rule.", rule_id="dead-rule"),
        )
        new = _source(
            make_rule(text="Caps loops.", rule_id="loop-limit"),
            retired=[retired_entry("dead-rule")],
        )
        self.assertEqual(self.classify(old, new), ("rewrite", []))

    def test_a_counter_bump_may_not_change_an_id(self):
        old = _source(make_rule(text="Caps loops.", rule_id="loop-cap", confirmed=3))
        new = _source(
            make_rule(text="Caps loops.", rule_id="loop-limit", confirmed=4),
            retired=[retired_entry("loop-cap", successors=["loop-limit"])],
        )
        kind, errors = self.classify(old, new, "pref-confirm: Caps loops. (n=4)")
        self.assertEqual(kind, "rewrite")
        self.assertTrue(any("loop-cap" in e and "loop-limit" in e for e in errors))


class CitationInstructionTests(unittest.TestCase):
    def test_the_replay_cases_ask_for_rule_ids(self):
        instructions = replay_cases.build_cases([], 10)["instructions"]
        self.assertIn("rule ids", instructions)
        self.assertNotIn("verbatim", instructions)


def _write(root, name, text):
    with open(os.path.join(root, name), "w", encoding="utf-8") as handle:
        handle.write(text)


if __name__ == "__main__":
    unittest.main()
