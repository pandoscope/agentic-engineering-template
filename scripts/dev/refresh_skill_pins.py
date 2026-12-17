#!/usr/bin/env python3
"""Refresh the commit pins of the skills lock (#439).

Every entry of the skills lock names a source, a full commit SHA as its
`ref`, and the `computedHash` the installer computes for that commit.
The install task restores the lock frozen, so a hash that does not
match its commit fails the render instead of rewriting the lock.

This script moves the pins of one source, or of all sources, to a
commit: the source's default-branch head unless `--ref` names one. It
installs each skill at that commit into a scratch directory, with the
installer version that `copier.yml` pins, and writes `ref` and
`computedHash` together into the template's lock and the root's.
The result is an ordinary diff for a pull request
(docs/conventions.md - Skills Lock Pins).

usage: uv run scripts/dev/refresh_skill_pins.py [--source OWNER/REPO [--ref SHA]]
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

TEMPLATE_LOCK = Path("template/skills-lock.json.jinja")
ROOT_LOCK = Path("skills-lock.json")
COPIER_YML = Path("copier.yml")


class Pin(NamedTuple):
    """One skill's pin: the commit and the hash the installer computes there."""

    ref: str
    computed_hash: str


Resolve = Callable[[str], str]
Install = Callable[[dict[str, dict[str, str]], str], dict[str, str]]


def require_full_sha(ref: str, source: str) -> str:
    """Return `ref` when it is a full commit SHA, else raise ValueError."""
    raise NotImplementedError


def installer_version(copier_yml: str) -> str:
    """Return the `skills` version the install task in `copier.yml` pins."""
    raise NotImplementedError


def template_lock_skills(text: str) -> dict[str, dict[str, str]]:
    """Return every entry of the template's lock, conditional ones included."""
    raise NotImplementedError


def resolve_head(source: str) -> str:
    """Return the commit SHA of the default-branch head of a GitHub source."""
    raise NotImplementedError


def install_hashes(entries: dict[str, dict[str, str]], version: str) -> dict[str, str]:
    """Install `entries` into a scratch directory and return each skill's hash."""
    raise NotImplementedError


def pin_json_lock(text: str, pins: dict[str, Pin]) -> str:
    """Return the root lock `text` with `pins` written into its entries."""
    raise NotImplementedError


def pin_template_lock(text: str, pins: dict[str, Pin]) -> str:
    """Return the template lock `text` with `pins` written into its entries."""
    raise NotImplementedError


def refresh(
    repo_root: Path,
    source: str | None,
    ref: str | None,
    *,
    resolve: Resolve = resolve_head,
    install: Install = install_hashes,
) -> dict[str, Pin]:
    """Move the pins of `source` (every source when None) and write both locks."""
    raise NotImplementedError


def main(argv: list[str] | None = None) -> int:
    """Parse the command line, refresh, and print each pin written."""
    raise NotImplementedError


if __name__ == "__main__":
    raise SystemExit(main())
