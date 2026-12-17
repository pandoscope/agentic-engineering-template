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

import argparse
import json
import re
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

TEMPLATE_LOCK = Path("template/skills-lock.json.jinja")
ROOT_LOCK = Path("skills-lock.json")
COPIER_YML = Path("copier.yml")
REPO_ROOT = Path(__file__).resolve().parents[2]

# The installer reads a full commit SHA as a commit; anything else it
# treats as a branch or tag name, which moves.
FULL_SHA = re.compile(r"[0-9a-f]{40}")
INSTALL_TASK = re.compile(r"npx skills@(\d+\.\d+\.\d+) experimental_install")
ENTRY_START = re.compile(r'^ {4}"(?P<name>[^"]+)": \{$')
SOURCE_LINE = re.compile(r'^(?P<indent>\s*)"source": ')
REF_LINE = re.compile(r'^\s*"ref": ')
HASH_LINE = re.compile(r'^(?P<indent>\s*)"computedHash": "[^"]*"(?P<rest>.*)$')
JINJA_TAG_LINE = re.compile(r"^\s*\{%.*%\}\s*$")


class Pin(NamedTuple):
    """One skill's pin: the commit and the hash the installer computes there."""

    ref: str
    computed_hash: str


Resolve = Callable[[str], str]
Install = Callable[[dict[str, dict[str, str]], str], dict[str, str]]


def require_full_sha(ref: str, source: str) -> str:
    """Return `ref` when it is a full commit SHA.

    Args:
        ref: the ref to pin `source` to.
        source: the lock source the ref belongs to, for the message.

    Returns:
        `ref` unchanged.

    Raises:
        ValueError: `ref` is not forty lowercase hex digits.
    """
    if not FULL_SHA.fullmatch(ref):
        raise ValueError(
            f"source={source!r}: ref={ref!r} is not a full commit SHA "
            "(40 lowercase hex digits); a branch, a tag or a short SHA moves"
        )
    return ref


def installer_version(copier_yml: str) -> str:
    """Return the `skills` version the install task in `copier.yml` pins.

    Args:
        copier_yml: the text of `copier.yml`.

    Returns:
        The version, e.g. "1.7.6".

    Raises:
        ValueError: no task runs `npx skills@<version> experimental_install`.
    """
    match = INSTALL_TASK.search(copier_yml)
    if match is None:
        raise ValueError(
            f"{COPIER_YML} has no task `npx skills@<version> experimental_install`"
        )
    return match.group(1)


def template_lock_skills(text: str) -> dict[str, dict[str, str]]:
    """Return every entry of the template's lock, conditional ones included.

    The template wraps some entries in Jinja conditionals, each on a line
    of its own; dropping those lines leaves the lock of every skill.

    Args:
        text: the text of the template's lock.

    Returns:
        The `skills` mapping, skill name to lock entry.

    Raises:
        json.JSONDecodeError: the text is not JSON once the tag lines are gone.
    """
    lines = [line for line in text.splitlines() if not JINJA_TAG_LINE.match(line)]
    return json.loads("\n".join(lines))["skills"]


def resolve_head(source: str) -> str:
    """Return the commit SHA of the default-branch head of a GitHub source.

    Raises:
        subprocess.CalledProcessError: `git ls-remote` failed.
        ValueError: the remote reported no HEAD.
    """
    url = f"https://github.com/{source}"
    listing = subprocess.run(
        ["git", "ls-remote", url, "HEAD"], check=True, capture_output=True, text=True
    ).stdout
    if not listing.strip():
        raise ValueError(f"git ls-remote {url} HEAD reported no HEAD")
    return listing.split()[0]


def install_hashes(entries: dict[str, dict[str, str]], version: str) -> dict[str, str]:
    """Install `entries` into a scratch directory and return each skill's hash.

    The scratch lock carries each entry with its `ref` and a blank hash;
    the installer, run unfrozen, writes the hash of what it fetched.

    Args:
        entries: skill name to lock entry, each with the `ref` to install.
        version: the `skills` version to run.

    Returns:
        Skill name to the `computedHash` the installer wrote, for every
        skill the installer wrote back.

    Raises:
        subprocess.CalledProcessError: the installer failed.
        ValueError: the installer wrote another ref than the one asked for.
    """
    with tempfile.TemporaryDirectory(prefix="skill-pins-") as scratch:
        lock_path = Path(scratch) / "skills-lock.json"
        blank = {name: {**entry, "computedHash": ""} for name, entry in entries.items()}
        lock_path.write_text(json.dumps({"version": 1, "skills": blank}, indent=2))
        subprocess.run(
            [
                "npx",
                "--yes",
                f"skills@{version}",
                "experimental_install",
                "--no-frozen-lockfile",
            ],
            cwd=scratch,
            check=True,
        )
        written = json.loads(lock_path.read_text())["skills"]
    hashes = {}
    for name, entry in written.items():
        if name not in entries:
            continue
        if entry.get("ref") != entries[name]["ref"]:
            raise ValueError(
                f"{name}: asked for ref={entries[name]['ref']!r}, "
                f"the installer wrote ref={entry.get('ref')!r}"
            )
        hashes[name] = entry.get("computedHash", "")
    return hashes


def _pinned_entry(entry: dict[str, str], pin: Pin) -> dict[str, str]:
    """Return `entry` with `pin`, in the key order the installer writes."""
    rest = {
        key: value
        for key, value in entry.items()
        if key not in ("source", "ref", "computedHash")
    }
    return {
        "source": entry["source"],
        "ref": pin.ref,
        **rest,
        "computedHash": pin.computed_hash,
    }


def pin_json_lock(text: str, pins: dict[str, Pin]) -> str:
    """Return the root lock `text` with `pins` written into its entries.

    Raises:
        ValueError: a pinned skill is not in the lock.
    """
    lock = json.loads(text)
    missing = sorted(set(pins) - set(lock["skills"]))
    if missing:
        raise ValueError(f"{ROOT_LOCK} has no entry for {missing}")
    for name, pin in pins.items():
        lock["skills"][name] = _pinned_entry(lock["skills"][name], pin)
    return json.dumps(lock, indent=2) + "\n"


def pin_template_lock(text: str, pins: dict[str, Pin]) -> str:
    """Return the template lock `text` with `pins` written into its entries.

    The template is Jinja, so it is edited line by line: within a pinned
    entry the `ref` line follows the `source` line and the hash is
    replaced; every other line stays as it is.

    Raises:
        ValueError: a pinned skill is not in the template, or its entry
            has no `source` or no `computedHash` line.
    """
    out: list[str] = []
    current: str | None = None
    done: set[str] = set()
    for line in text.splitlines(keepends=True):
        start = ENTRY_START.match(line.rstrip("\n"))
        if start:
            current = start["name"] if start["name"] in pins else None
        if current is None:
            out.append(line)
            continue
        source = SOURCE_LINE.match(line)
        computed = HASH_LINE.match(line.rstrip("\n"))
        if REF_LINE.match(line):
            continue
        out.append(line)
        if source:
            out.append(f'{source["indent"]}"ref": "{pins[current].ref}",\n')
        elif computed:
            out[-1] = (
                f'{computed["indent"]}"computedHash": '
                f'"{pins[current].computed_hash}"{computed["rest"]}\n'
            )
            done.add(current)
            current = None
    missing = sorted(set(pins) - done)
    if missing:
        raise ValueError(f"{TEMPLATE_LOCK} has no complete entry for {missing}")
    return "".join(out)


def refresh(
    repo_root: Path,
    source: str | None,
    ref: str | None,
    *,
    resolve: Resolve = resolve_head,
    install: Install = install_hashes,
) -> dict[str, Pin]:
    """Move the pins of `source` (every source when None) and write both locks.

    Each source is installed at its commit before anything is written,
    so a failure leaves both locks as they were.

    Args:
        repo_root: the repository holding the template's lock, the root's
            lock and `copier.yml`.
        source: the lock source to move, e.g. "pandoscope/skills"; None
            moves every source.
        ref: the commit to pin `source` to; None pins each source to its
            default-branch head.
        resolve: returns a source's default-branch head commit.
        install: installs lock entries and returns each skill's hash.

    Returns:
        Skill name to the pin written, for every skill moved.

    Raises:
        ValueError: `source` is not in the lock; `ref` is given without a
            source; a ref, named or resolved, is not a full commit SHA; the
            install returned no hash for a skill.
    """
    template_path = repo_root / TEMPLATE_LOCK
    root_path = repo_root / ROOT_LOCK
    template_text = template_path.read_text()
    skills = template_lock_skills(template_text)
    sources = sorted({entry["source"] for entry in skills.values()})
    if source is None and ref is not None:
        raise ValueError(f"ref={ref!r} needs a source: a commit belongs to one")
    if source is not None and source not in sources:
        raise ValueError(f"source={source!r} is not in {TEMPLATE_LOCK}: {sources}")
    selected = sources if source is None else [source]
    version = installer_version((repo_root / COPIER_YML).read_text())

    written: dict[str, Pin] = {}
    for each in selected:
        commit = require_full_sha(resolve(each) if ref is None else ref, each)
        entries = {
            name: {**entry, "ref": commit}
            for name, entry in skills.items()
            if entry["source"] == each
        }
        hashes = install(entries, version)
        missing = sorted(name for name in entries if not hashes.get(name))
        if missing:
            raise ValueError(
                f"the install of {each}@{commit} returned no hash for {missing}"
            )
        written.update({name: Pin(commit, hashes[name]) for name in entries})

    template_path.write_text(pin_template_lock(template_text, written))
    root_path.write_text(pin_json_lock(root_path.read_text(), written))
    return written


def main(argv: list[str] | None = None) -> int:
    """Parse the command line, refresh, and print each pin written.

    Returns:
        0 when both locks were written.

    Raises:
        SystemExit: `--ref` without `--source` (exit 2).
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--source", help="the lock source to move, e.g. pandoscope/skills"
    )
    parser.add_argument("--ref", help="a full commit SHA of that source")
    args = parser.parse_args(argv)
    if args.ref is not None and args.source is None:
        parser.error("--ref needs --source: a commit belongs to one source")
    written = refresh(REPO_ROOT, args.source, args.ref)
    for name, pin in sorted(written.items()):
        print(f"{name}: ref={pin.ref} computedHash={pin.computed_hash}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
