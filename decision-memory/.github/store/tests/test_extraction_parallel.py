"""Extraction: the scope after session branches merged in parallel, each
with or without a pass of its own.

Copier-vendored from the agentic-engineering-template guard
subtemplate — change it there, pull via `copier update`.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import unittest

from store_support import StoreRepoCase, extraction


class ParallelPassTests(StoreRepoCase):
    """Session branches off one commit, merged into the default branch."""

    def setUp(self):
        super().setUp()
        self._git("branch", "-M", "main")

    def _close_pass(self):
        return self._commit(f"{extraction.EXTRACTION_PREFIX} pass", allow_empty=True)

    def _session(self, name, suffix, start="main", close=True):
        """Branch `name` with one record; returns its ID and its pass."""
        self._git("checkout", "-qb", name, start)
        # git drops the directory when it checks out a commit without records.
        os.makedirs(os.path.join(self.root, "decisions"), exist_ok=True)
        record = self._add_record(suffix)
        sha = self._close_pass() if close else None
        return record, sha

    def _merge(self, *names):
        self._git("checkout", "-q", "main")
        for name in names:
            self._git("merge", "-q", "--no-ff", "-m", f"Merge {name}", name)

    def _two_sessions(self):
        """Two branches off one commit, each closed by its own pass."""
        self._git("branch", "fork", "main")
        _, first = self._session("a", "01", "fork")
        _, second = self._session("b", "02", "fork")
        return first, second

    def _run(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(extraction.main(["--root", self.root, *args]), 0)
        return out.getvalue()

    def _assert_third_session_scopes_its_own(self, *merge_order):
        self._two_sessions()
        self._merge(*merge_order)
        own, _ = self._session("c", "03", close=False)
        self.assertEqual(extraction.scope_ids(self.root)[0], {own})

    def test_a_third_branch_scopes_only_its_own_records(self):
        self._assert_third_session_scopes_its_own("a", "b")

    def test_the_merge_order_does_not_change_the_scope(self):
        self._assert_third_session_scopes_its_own("b", "a")

    def test_a_branch_merged_without_a_pass_lands_in_the_next_scope(self):
        self._two_sessions()
        missed, _ = self._session("c", "03", "fork", close=False)
        self._merge("a", "c", "b")
        self.assertEqual(extraction.scope_ids(self.root)[0], {missed})

    def test_passes_on_a_single_line_keep_the_scope_since_the_newest(self):
        for name, suffix in (("a", "01"), ("b", "02")):
            self._session(name, suffix)
            self._merge(name)
        newest = extraction.last_extraction_commit("HEAD", self.root)
        later, _ = self._session("c", "03", close=False)
        self.assertEqual(extraction.added_since(newest, self.root), {later})
        self.assertEqual(extraction.scope_ids(self.root)[0], {later})

    @unittest.expectedFailure
    def test_batch_names_every_pass_that_bounds_the_scope(self):
        passes = self._two_sessions()
        self._merge("a", "b")
        self.assertCountEqual(json.loads(self._run("batch"))["watermarks"], passes)

    @unittest.expectedFailure
    def test_status_names_every_pass_that_bounds_the_scope(self):
        passes = self._two_sessions()
        self._merge("a", "b")
        status = self._run("status")
        self.assertEqual([sha for sha in passes if sha[:9] not in status], [])

    @unittest.expectedFailure
    def test_a_pass_after_the_merges_bounds_the_scope_alone(self):
        self._two_sessions()
        self._merge("a", "b")
        _, newest = self._session("c", "03")
        self.assertEqual(json.loads(self._run("batch"))["watermarks"], [newest])
        self.assertIn(f"since {newest[:9]},", self._run("status"))

    @unittest.expectedFailure
    def test_a_corpus_without_a_pass_names_none(self):
        self._session("a", "01", close=False)
        self.assertEqual(json.loads(self._run("batch"))["watermarks"], [])
        self.assertIn("since the beginning of the corpus", self._run("status"))


if __name__ == "__main__":
    unittest.main()
