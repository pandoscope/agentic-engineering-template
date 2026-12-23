"""A real store checkout for the recorder's tests, and a scripted `gh`.

The recorder is a set of plain modules that import each other, the
store's vendored guards and its config by bare name from the checkout
they sit in, so a fixture store carries every one of them.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from tests.conftest import load_module

PROJECT_ROOT = Path(__file__).parent.parent
STORE_SOURCE = PROJECT_ROOT / "decision-memory"
FLOW_PATH = Path(".github") / "session-flow.json"
# The owner/repo tail the recorder matches origin against.
STORE_URL = "https://github.com/acme/decision-memory.git"
STORE_SLUG = "acme/decision-memory"

VALIDATOR = load_module(
    "support_decision_validator",
    STORE_SOURCE / ".github" / "guards" / "decision_validator.py",
)

FAKE_GH = """#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(args) + "\\n")
if args[:2] == ["pr", "create"]:
    if os.environ.get("FAKE_GH_PR_CREATE") == "ok":
        print("https://github.com/acme/decision-memory/pull/6")
        sys.exit(0)
    print("HTTP 403: GitHub GraphQL is not available", file=sys.stderr)
    sys.exit(1)
if args[:1] == ["api"] and "FAKE_GH_OPEN_PULLS" in os.environ and "/pulls?" in args[1]:
    print(os.environ["FAKE_GH_OPEN_PULLS"])
    sys.exit(0)
if args[:1] == ["api"] and os.environ.get("FAKE_GH_API") == "ok":
    print("https://github.com/acme/decision-memory/pull/7")
    sys.exit(0)
print("gh: refused by the fake", file=sys.stderr)
sys.exit(1)
"""


def git(cwd: Path, *args: str) -> str:
    """Run git in `cwd`, failing loudly with its stderr."""
    result = subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


def rule(rule_id: str, text: str) -> dict:
    """An active rule as `preferences.json` holds it."""
    return {
        "id": rule_id,
        "rule": text,
        "confirmed": 2,
        "independent": 1,
        "last": "2026-11-01",
        "doc": None,
    }


def make_store(tmp_path: Path, rules: list[dict]) -> Path:
    """A store clone of a fresh origin, its `main` holding `rules`.

    Returns the clone's path. Its origin lives under `acme/`, so the
    recorder takes it for the store `STORE_URL` names.
    """
    origin = tmp_path / "acme" / "decision-memory.git"
    origin.parent.mkdir()
    subprocess.run(
        ["git", "init", "--quiet", "--bare", "-b", "main", str(origin)],
        check=True,
        capture_output=True,
    )
    store = tmp_path / "decision-memory"
    subprocess.run(
        ["git", "clone", "--quiet", str(origin), str(store)],
        check=True,
        capture_output=True,
    )
    git(store, "config", "user.email", "recorder@example.com")
    git(store, "config", "user.name", "Recorder Test")

    data = {"rules": rules}
    (store / "preferences.json").write_text(VALIDATOR.serialize_preferences(data))
    (store / "preferences.txt").write_text(VALIDATOR.render_preferences(data))
    for name in (".gitignore", "store.config.json"):
        shutil.copy(STORE_SOURCE / name, store / name)
    (store / "tools").mkdir()
    for module in (STORE_SOURCE / "tools").glob("*.py"):
        shutil.copy(module, store / "tools" / module.name)
    for directory in ("guards", "store"):
        target = store / ".github" / directory
        target.mkdir(parents=True)
        for module in (STORE_SOURCE / ".github" / directory).glob("*.py"):
            shutil.copy(module, target / module.name)
    shutil.copy(STORE_SOURCE / FLOW_PATH, store / FLOW_PATH)
    git(store, "add", "-A")
    git(store, "commit", "--quiet", "-m", "chore: seed store")
    git(store, "push", "--quiet", "-u", "origin", "main")
    return store


def install_fake_gh(tmp_path: Path, monkeypatch, **behaviour: str) -> Path:
    """Put a scripted `gh` first on PATH; return the file it logs to.

    Every call appends its argv, as JSON, one line each. `pr create`
    and `api` are refused unless `behaviour` sets `FAKE_GH_PR_CREATE`
    or `FAKE_GH_API` to "ok"; an `api` call that lists pulls prints
    `FAKE_GH_OPEN_PULLS` when `behaviour` sets it; every other call is
    refused.
    """
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(FAKE_GH)
    gh.chmod(0o755)
    log = tmp_path / "gh-calls.jsonl"
    log.write_text("")
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_GH_LOG", str(log))
    for key, value in behaviour.items():
        monkeypatch.setenv(key, value)
    return log


def gh_calls(log: Path) -> list[list[str]]:
    """Every argv the scripted `gh` was called with, in order."""
    return [json.loads(line) for line in log.read_text().splitlines()]
