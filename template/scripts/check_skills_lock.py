#!/usr/bin/env python3
"""Fail when a vendored skill differs from its lock entry (AET#328)."""

from __future__ import annotations

import sys
from pathlib import Path


def folder_hash(folder: Path) -> str:
    """The hash that the `skills` CLI records for a skill's folder."""
    raise NotImplementedError


def main() -> int:
    """Name each skill that differs from its lock entry on stdout."""
    raise NotImplementedError


if __name__ == "__main__":
    sys.exit(main())
