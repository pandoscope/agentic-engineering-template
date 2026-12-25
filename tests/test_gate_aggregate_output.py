"""A waiting gate has already written what it waits for (#349).

Under Actions, the gate's stdout is a pipe, which Python block-buffers:
a line the gate does not flush reaches the log only when the gate exits,
and a cancelled step loses it. The gate runs here as the workflow runs it,
`check_gate.py aggregate` with stdout in a pipe,
against a fake API that keeps one sibling job pending.
"""

from __future__ import annotations

import json
import os
import select
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from tests.gate_support import GATE_DIR

PENDING_JOB = {"name": "review answers", "status": "in_progress", "conclusion": None}
GATE_WORKFLOW = ".github/workflows/ci-ok.yml"


class PendingJobApi(BaseHTTPRequestHandler):
    """No other run at the head, and one job of the gate's own run that
    never ends."""

    def do_GET(self):
        if self.path.startswith("/repos/o/r/actions/runs/7/jobs?"):
            body = {"jobs": [PENDING_JOB]}
        elif self.path.startswith("/repos/o/r/actions/runs?"):
            body = {"workflow_runs": []}
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def log_message(self, format, *args):
        """Keep the request log out of the test output."""


@pytest.fixture
def api_url():
    """The base URL of a running `PendingJobApi`."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), PendingJobApi)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def gate_checkout(root: Path) -> Path:
    """The files the aggregate reads from its working directory."""
    workflow = root / GATE_WORKFLOW
    workflow.parent.mkdir(parents=True)
    workflow.write_text("on: [pull_request]\njobs: {}\n")
    (root / ".github" / "advisory-jobs.json").write_text('{"advisory_jobs": {}}')
    return root


def gate_env(api_url: str) -> dict[str, str]:
    """The step's environment, with Python's own buffering left on and
    the local API reached without a proxy."""
    env = dict(os.environ)
    env.pop("PYTHONUNBUFFERED", None)
    env.update(
        GH_TOKEN="token",
        GITHUB_API_URL=api_url,
        GITHUB_REPOSITORY="o/r",
        GITHUB_RUN_ID="7",
        GITHUB_WORKFLOW_REF=f"o/r/{GATE_WORKFLOW}@refs/pull/1/merge",
        HEAD_SHA="abc1234",
        ADVISORY_JOBS=".github/advisory-jobs.json",
        no_proxy="*",
        NO_PROXY="*",
    )
    return env


def read_until(stream, marker: bytes, seconds: float) -> str:
    """What `stream` delivers until `marker` arrives.

    Gives up after `seconds`, or when the writer closes the stream,
    and returns what had arrived by then.
    """
    received = b""
    deadline = time.monotonic() + seconds
    while marker not in received:
        left = deadline - time.monotonic()
        if left <= 0 or not select.select([stream], [], [], left)[0]:
            break
        chunk = os.read(stream.fileno(), 4096)
        if not chunk:
            break
        received += chunk
    return received.decode()


@pytest.mark.xfail(strict=True)
def test_a_cancelled_gate_has_written_what_it_waited_for(tmp_path, api_url):
    waiting = "waiting: own run: job 'review answers' is in_progress\n"
    errors = tmp_path / "stderr"
    with errors.open("wb") as stderr:
        gate = subprocess.Popen(
            [sys.executable, str(GATE_DIR / "check_gate.py"), "aggregate"],
            cwd=gate_checkout(tmp_path / "checkout"),
            env=gate_env(api_url),
            stdout=subprocess.PIPE,
            stderr=stderr,
        )
        try:
            written = read_until(gate.stdout, waiting.encode(), seconds=10)
            still_waiting = gate.poll() is None
        finally:
            gate.kill()
            gate.wait()
            gate.stdout.close()

    assert still_waiting, errors.read_text()
    assert written == f"Aggregating: {GATE_WORKFLOW}\n{waiting}", errors.read_text()
