"""Extraction: the scope after session branches merged in parallel, each
with or without a pass of its own.

Copier-vendored from the agentic-engineering-template guard
subtemplate — change it there, pull via `copier update`.
"""

from __future__ import annotations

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

    def test_passes_on_a_single_line_keep_the_scope_since_the_newest(self):
        for name, suffix in (("a", "01"), ("b", "02")):
            self._session(name, suffix)
            self._merge(name)
        newest = extraction.last_extraction_commit("HEAD", self.root)
        later, _ = self._session("c", "03", close=False)
        self.assertEqual(extraction.added_since(newest, self.root), {later})
        self.assertEqual(extraction.scope_ids(self.root)[0], {later})


if __name__ == "__main__":
    unittest.main()
