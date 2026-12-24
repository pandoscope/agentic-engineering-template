#!/usr/bin/env python3
"""Bring a stamped repository's shared glossary terms to the template's texts.

Runs as a migration of every `copier update` (copier.yml `_migrations`),
from the template's checkout, in the updated repository. Copier alone
leaves two gaps (#427):

- it merges a term's file that the repository changed, so the own text
  stays or meets the template's in conflict markers;
- it never restores a file the repository once removed, as the glossary
  prune does, so a new text can link a term the repository lacks.

A shared term is the template's, so its file takes the template's text,
and a term that a Markdown file links comes back. A removed term that
nothing links stays removed.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

GLOSSARY = "docs/glossary"

# The target of an inline link or of a reference definition, up to `.md`.
LINK = re.compile(r"(?:\]\(|^ {0,3}\[[^\]]+\]:\s*)<?([^)\s#>]+\.md)", re.MULTILINE)


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], check=True, capture_output=True, text=True
    ).stdout


def linked_terms(document: str, text: str) -> set[str]:
    """Slugs of the glossary files that `text` links.

    Args:
        document: path of the Markdown file, relative to the repository's
            root; its links resolve against its folder, and a link with a
            leading slash against the root.
        text: the file's content.

    Returns:
        The slugs, whether or not the linked file exists.
    """
    folder = os.path.dirname(document)
    slugs = set()
    for target in LINK.findall(text):
        # Two leading slashes name a host, not the repository's root.
        if target.startswith("/") and not target.startswith("//"):
            path = os.path.normpath(target.removeprefix("/"))
        else:
            path = os.path.normpath(os.path.join(folder, target))
        if os.path.dirname(path) == GLOSSARY:
            slugs.add(os.path.basename(path).removesuffix(".md"))
    return slugs


def markdown_files() -> list[str]:
    """Markdown files of the repository, tracked or new, that exist."""
    listed = git("ls-files", "-z", "-co", "--exclude-standard", "--", "*.md")
    return [path for path in sorted(set(listed.split("\0"))) if os.path.isfile(path)]


def replace_own_texts(texts: dict[str, bytes]) -> list[str]:
    """Give every shared term the repository carries the template's text.

    Args:
        texts: the template's texts, from slug to file content.

    Returns:
        The slugs whose file held another text.
    """
    replaced = []
    for slug, content in texts.items():
        path = Path(GLOSSARY, f"{slug}.md")
        if path.is_file() and path.read_bytes() != content:
            path.write_bytes(content)
            replaced.append(slug)
    return replaced


def restore_linked(texts: dict[str, bytes]) -> list[str]:
    """Write the shared terms that are linked and missing.

    A restored text can link further missing terms, so the links of each
    restored file are followed too.

    Args:
        texts: the template's texts, from slug to file content.

    Returns:
        The slugs written, in the order they were found.
    """
    pending: set[str] = set()
    for document in markdown_files():
        text = Path(document).read_text(encoding="utf-8", errors="replace")
        pending |= linked_terms(document, text)
    restored = []
    while pending:
        slug = min(pending)
        pending.remove(slug)
        path = Path(GLOSSARY, f"{slug}.md")
        if slug not in texts or path.exists():
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(texts[slug])
        restored.append(slug)
        pending |= linked_terms(path.as_posix(), texts[slug].decode("utf-8"))
    return restored


def settle_index(slugs: list[str]) -> None:
    """Drop the conflict that copier recorded for a replaced file, if any."""
    paths = [f"{GLOSSARY}/{slug}.md" for slug in slugs]
    if paths and git("ls-files", "-u", "--", *paths):
        git("reset", "-q", "--", *paths)


def main() -> int:
    """Deliver the shared terms into the current directory's repository.

    Returns:
        0; each replaced or restored file is named on stdout.

    Raises:
        SystemExit: `--source` holds no terms.
        subprocess.CalledProcessError: the current directory is not in a
            git work tree, where `copier update` cannot run either.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "template" / GLOSSARY,
        help="folder of the template's glossary files",
    )
    source = parser.parse_args().source
    texts = {path.stem: path.read_bytes() for path in sorted(source.glob("*.md"))}
    if not texts:
        sys.exit(f"deliver_shared_glossary: no glossary terms in {source}")

    replaced = replace_own_texts(texts)
    settle_index(replaced)
    for slug in replaced:
        print(f"shared glossary: {GLOSSARY}/{slug}.md takes the template's text")
    for slug in restore_linked(texts):
        print(f"shared glossary: {GLOSSARY}/{slug}.md is back, a file links it")
    return 0


if __name__ == "__main__":
    sys.exit(main())
