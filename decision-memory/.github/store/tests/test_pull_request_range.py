"""The range a guard judges is the pull request's own commits.

Copier-vendored from the agentic-engineering-template guard
subtemplate — change it there, pull via `copier update`.

CI checks out the merge ref: its first parent is the base branch's tip,
its second the pull request's head. The event's `base.sha` is the base
branch as it was when the pull request last moved, so on a branch that
is behind, a range starting there holds the base branch's own commits
too. These suites build that history in a throwaway store and run both
guards the way the workflows do.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest

from store_support import (
    decision_validator,
    guard,
    guards,
    make_preferences,
    make_rule,
)

LABELLED_REWRITE = "pref-compact: 2 rules -> 1"
UNLABELLED_MESSAGE = "without the 'preferences-carve-out' label"
FOREIGN_SUBJECT = "feat: a subject no store commit may carry"


class PullRequestRangeTests(unittest.TestCase):
    """A store whose `main` moved on after the branch point."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        # Both guards run git in the working directory, as in CI.
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.root)
        self._git("init", "-q", "--initial-branch=main")
        self._git("config", "user.email", "t@example.invalid")
        self._git("config", "user.name", "t")
        self._git("config", "commit.gpgsign", "false")
        os.makedirs("decisions")
        self._write("decisions/.gitkeep", "")
        self._write("store.config.json", json.dumps({"budget_tokens": 2000}))
        self._write_preferences(
            make_rule(text="first rule."), make_rule(text="second rule.")
        )
        self.branch_point = self._commit("chore: initialize repository")
        self._git("branch", "feature")

    def _git(self, *args):
        result = subprocess.run(
            ["git", *args], check=True, capture_output=True, text=True
        )
        return result.stdout.strip()

    def _write(self, name, text):
        with open(name, "w", encoding="utf-8") as handle:
            handle.write(text)

    def _write_preferences(self, *rules):
        data = make_preferences(*rules)
        self._write("preferences.json", decision_validator.serialize_preferences(data))
        self._write("preferences.txt", decision_validator.render_preferences(data))

    def _commit(self, subject):
        self._git("add", "-A")
        self._git("commit", "-q", "-m", subject)
        return self._git("rev-parse", "HEAD")

    def _rewrite_rules(self, subject=LABELLED_REWRITE):
        """A commit that folds the two rules into one."""
        self._write_preferences(make_rule(text="merged rule."))
        return self._commit(subject)

    def _unrelated_commit(self, subject="chore: an unrelated note"):
        self._write("notes.md", f"{subject}\n")
        return self._commit(subject)

    def _check_out_merge_ref(self):
        """Detach onto the merge of `feature` into `main`, as CI does."""
        self._git("checkout", "-q", "--detach", "main")
        self._git("merge", "-q", "--no-ff", "-m", "Merge feature into main", "feature")

    def _run(self, main, argv):
        """Return ``(exit code, output)`` of one guard run."""
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = main(argv)
        return code, output.getvalue()

    # --- the preference guard ------------------------------------------

    def test_a_rewrite_on_main_is_not_the_pull_requests_own(self):
        """`main` gained a labelled rewrite; the branch touches no rule."""
        self._rewrite_rules()
        self._git("checkout", "-q", "feature")
        self._unrelated_commit()
        self._check_out_merge_ref()
        code, output = self._run(guard.main, ["--labels", ""])
        self.assertEqual(code, 0, output)
        self.assertNotIn(UNLABELLED_MESSAGE, output)

    def test_the_pull_requests_own_rewrite_still_needs_the_label(self):
        self._unrelated_commit("chore: main moved on")
        self._git("checkout", "-q", "feature")
        self._rewrite_rules()
        self._check_out_merge_ref()
        code, output = self._run(guard.main, ["--labels", ""])
        self.assertEqual(code, 1, output)
        self.assertIn(UNLABELLED_MESSAGE, output)

    def test_a_rewrite_on_main_does_not_count_as_touching_the_set(self):
        """An over-budget set blocks only a pull request that touches it."""
        self._write("store.config.json", json.dumps({"budget_tokens": 1}))
        self._rewrite_rules()
        self._git("checkout", "-q", "feature")
        self._unrelated_commit()
        self._check_out_merge_ref()
        code, output = self._run(guard.main, ["--labels", ""])
        self.assertEqual(code, 0, output)
        self.assertIn("does not touch the preference set", output)

    def test_base_names_the_range_of_a_local_run(self):
        """Off the merge ref, `--base` says where the branch starts."""
        self._git("checkout", "-q", "feature")
        self._rewrite_rules()
        code, output = self._run(
            guard.main, ["--base", self.branch_point, "--labels", ""]
        )
        self.assertEqual(code, 1, output)
        self.assertIn(UNLABELLED_MESSAGE, output)

    def test_a_given_base_wins_over_the_merge_refs_parents(self):
        self._rewrite_rules()
        self._git("checkout", "-q", "feature")
        self._unrelated_commit()
        self._check_out_merge_ref()
        code, output = self._run(
            guard.main, ["--base", self.branch_point, "--labels", ""]
        )
        self.assertEqual(code, 1, output)
        self.assertIn(UNLABELLED_MESSAGE, output)

    def test_no_base_off_the_merge_ref_fails_and_names_the_commit(self):
        self._git("checkout", "-q", "feature")
        head = self._unrelated_commit()
        for main in (guard.main, guards.main):
            with self.subTest(main=main.__module__):
                with self.assertRaises(guards.NoMergeRefError) as raised:
                    self._run(main, [])
                self.assertIn(head, str(raised.exception))
                self.assertIn("--base", str(raised.exception))

    # --- the record guard ----------------------------------------------

    def test_a_commit_on_main_is_not_linted_as_the_pull_requests_own(self):
        self._write("main.md", "x\n")
        self._commit(FOREIGN_SUBJECT)
        self._git("checkout", "-q", "feature")
        self._unrelated_commit()
        self._check_out_merge_ref()
        code, output = self._run(guards.main, [])
        self.assertEqual(code, 0, output)

    def test_the_pull_requests_own_commit_is_still_linted(self):
        self._unrelated_commit("chore: main moved on")
        self._git("checkout", "-q", "feature")
        self._write("other.md", "x\n")
        bad = self._commit(FOREIGN_SUBJECT)
        self._check_out_merge_ref()
        code, output = self._run(guards.main, [])
        self.assertEqual(code, 1, output)
        self.assertIn(bad[:9], output)

    def test_the_record_guard_keeps_base_for_a_local_run(self):
        self._git("checkout", "-q", "feature")
        self._write("other.md", "x\n")
        bad = self._commit(FOREIGN_SUBJECT)
        code, output = self._run(guards.main, ["--base", self.branch_point])
        self.assertEqual(code, 1, output)
        self.assertIn(bad[:9], output)


if __name__ == "__main__":
    unittest.main()
