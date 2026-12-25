"""A store clone with a pull request behind main, and the guard steps run on it.

A guard step is run as the forge runs it:
on the pull request's merge ref,
with the event's `base.sha` still at the commit the branch left main from.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import yaml

from tests.conftest import load_module

PROJECT_ROOT = Path(__file__).parent.parent
GUARDS_DIR = PROJECT_ROOT / "decision-memory" / ".github" / "guards"

decision_validator = load_module(
    "decision_validator", GUARDS_DIR / "decision_validator.py"
)

# A guard step: the workflow that holds it, and the script its command runs.
PREFERENCE_GUARD = ("preferences-guard.yml", "preferences_guard.py")
RECORD_GUARD = ("guards.yml", "guards.py")

EXPRESSION = re.compile(r"\$\{\{\s*(.*?)\s*\}\}")


class StoreRepo:
    """A rendered store with a `main` branch and a pull request branch `pr`."""

    def __init__(self, root: Path) -> None:
        """Make `root`, a rendered store, a clone with `pr` cut from `main`."""
        self.root = root
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@e.st")
        self.git("config", "user.name", "test")
        self.write_rule("Rejects new dependencies.")
        self.commit("chore: initialize store")
        self.cut_branch()

    def cut_branch(self) -> None:
        """Put `pr` on the tip of `main` and keep that commit as `branch_point`."""
        self.git("branch", "-f", "pr", "main")
        self.branch_point = self.git("rev-parse", "main")

    def git(self, *args: str) -> str:
        """Run git in the store and return its stripped stdout."""
        result = subprocess.run(
            ["git", *args], cwd=self.root, capture_output=True, text=True, check=True
        )
        return result.stdout.strip()

    def write(self, name: str, text: str) -> None:
        """Write `text` to the file `name` of the store, making its directory."""
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def write_rule(self, text: str, confirmed: int = 1) -> None:
        """Set the preference set and its render to one rule that reads `text`."""
        rule = {
            "id": "new-deps",
            "rule": text,
            "confirmed": confirmed,
            "independent": 0,
            "last": "2026-07-15",
            "doc": None,
        }
        data = {"rules": [rule]}
        self.write("preferences.json", decision_validator.serialize_preferences(data))
        self.write("preferences.txt", decision_validator.render_preferences(data))

    def add_record(self, record_id: str) -> None:
        """Commit a decision record named `record_id`."""
        self.write(f"decisions/{record_id}.json", json.dumps({"id": record_id}))
        self.commit(f"decision(factory): {record_id} — a")

    def commit(self, subject: str) -> str:
        """Commit every change under `subject`, also none, and return the sha."""
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", subject)
        return self.git("rev-parse", "HEAD")

    def on(self, branch: str) -> StoreRepo:
        """Check out `branch` and return the store."""
        self.git("checkout", "-q", branch)
        return self

    def check_out_merge_ref(self) -> None:
        """Check out what the forge does for a `pull_request` event.

        That is a merge of the pull request's head into the tip of main.
        """
        self.git("checkout", "-q", "--detach", "main")
        self.git("merge", "-q", "--no-ff", "-m", "Merge pr into main", "pr")

    def run_script(
        self, script: str, *arguments: str
    ) -> subprocess.CompletedProcess[str]:
        """Run the store's `script` with `arguments` on the checkout."""
        return subprocess.run(
            [sys.executable, script, *arguments],
            cwd=self.root,
            capture_output=True,
            text=True,
            check=False,
        )

    def run_guard(
        self, guard: tuple[str, str], labels: str = ""
    ) -> subprocess.CompletedProcess[str]:
        """Run the guard step of a rendered workflow on the checkout.

        The event carries `labels`, an empty description,
        and `branch_point` as its `base.sha`.
        Returns the finished process of the step's command.
        Raises KeyError on an expression the event does not define.
        """
        workflow_name, script = guard
        workflow = yaml.safe_load(
            (self.root / ".github" / "workflows" / workflow_name).read_text()
        )
        [step] = [
            step
            for job in workflow["jobs"].values()
            for step in job["steps"]
            if script in step.get("run", "")
        ]
        event = {
            "github.event.pull_request.base.sha": self.branch_point,
            "github.event.pull_request.body": "",
            "join(github.event.pull_request.labels.*.name, ',')": labels,
        }

        def evaluate(text: str) -> str:
            return EXPRESSION.sub(lambda match: event[match.group(1)], text)

        env = dict(os.environ)
        env["PATH"] = os.pathsep.join([os.path.dirname(sys.executable), env["PATH"]])
        env["RUNNER_TEMP"] = str(self.root.parent)
        for name, value in step.get("env", {}).items():
            env[name] = evaluate(value)
        return subprocess.run(
            ["bash", "-e", "-c", evaluate(step["run"])],
            cwd=self.root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
