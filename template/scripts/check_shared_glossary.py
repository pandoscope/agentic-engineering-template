#!/usr/bin/env python3
"""Fail when a repository carries its own text for a term the template owns."""

from __future__ import annotations

import sys


def main() -> int:
    """Check docs/glossary/ of the current directory.

    Returns:
        0 when the repository defines no term the template owns, 1 otherwise.
    """
    raise NotImplementedError


if __name__ == "__main__":
    sys.exit(main())
