"""A read that breaks gives `ci-ok` no verdict (#488).

The aggregate polls a local API that answers from a script.
It can drop a read the way GitHub does:
close the connection unanswered, reset it, or cut the answer short.
"""

import http.client
import json
import socket
import struct
import threading
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from tests.gate_support import gate_aggregate, gate_api

CI = ".github/workflows/ci.yml"
GATE = ".github/workflows/ci-ok.yml"
RUNS = "/repos/o/r/actions/runs"
CI_JOBS = "/repos/o/r/actions/runs/1/jobs"
OWN_JOBS = "/repos/o/r/actions/runs/9/jobs"


def raw(data):
    """An answer that sends `data` and closes the connection."""
    return lambda handler: handler.wfile.write(data)


def answer(body, status="200 OK", missing=0):
    """A JSON answer that stops `missing` bytes before its announced end."""
    content = json.dumps(body).encode()
    head = f"HTTP/1.1 {status}\r\nContent-Length: {len(content)}\r\n\r\n"
    return raw(head.encode() + content[: len(content) - missing])


def reset(handler):
    """Reset the connection instead of answering."""
    linger = struct.pack("ii", 1, 0)
    handler.connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, linger)
    handler.connection.close()


UNANSWERED = raw(b"")


def jobs(name, conclusion):
    return answer(
        {"jobs": [{"name": name, "status": "completed", "conclusion": conclusion}]}
    )


CI_COMPLETED = answer({"workflow_runs": [{"id": 1, "path": CI, "status": "completed"}]})
CI_GREEN = jobs("test", "success")
CI_RED = jobs("test", "failure")
OWN_GREEN = jobs("leaks", "success")


class ScriptedHandler(BaseHTTPRequestHandler):
    """Gives each path its next scripted answer; the last one repeats."""

    def do_GET(self):
        path = self.path.split("?")[0]
        self.server.requests.append(path)
        script = self.server.script[path]
        (script.pop(0) if len(script) > 1 else script[0])(self)
        self.close_connection = True

    def finish(self):
        """Flush the answer, unless the script closed the connection."""
        if self.connection.fileno() != -1:
            super().finish()

    def log_message(self, format, *args):
        """Keep the request log out of the test output."""


class Gate:
    """One `aggregate` run against the scripted API, on a clock that only
    its own sleeps move."""

    def __init__(self, server):
        self.server = server
        self.now = 0
        self.sleeps = []

    def sleep(self, seconds):
        assert len(self.sleeps) < 200, "the gate polls past its own limit"
        self.sleeps.append(seconds)
        self.now += seconds

    def run(self, runs=CI_COMPLETED, ci_jobs=CI_GREEN, own_jobs=OWN_GREEN):
        """The aggregate's exit code. Each argument is one answer, or the
        list of answers that the polls get in turn."""
        script = {RUNS: runs, CI_JOBS: ci_jobs, OWN_JOBS: own_jobs}
        self.server.script = {
            path: list(answers) if isinstance(answers, list) else [answers]
            for path, answers in script.items()
        }
        return gate_aggregate.run_aggregate()


@pytest.fixture
def gate(monkeypatch, tmp_path):
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    for path in (CI, GATE):
        (tmp_path / path).write_text("on: [pull_request]\njobs: {}\n")
    (tmp_path / ".github" / "advisory-jobs.json").write_text('{"advisory_jobs": {}}')
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("CI_OK_TIMEOUT", raising=False)
    for key, value in {
        "GH_TOKEN": "t",
        "GITHUB_REPOSITORY": "o/r",
        "HEAD_SHA": "abc",
        "GITHUB_RUN_ID": "9",
        "GITHUB_WORKFLOW_REF": f"o/r/{GATE}@refs/pull/1/merge",
        "ADVISORY_JOBS": ".github/advisory-jobs.json",
        "no_proxy": "*",
        "NO_PROXY": "*",
    }.items():
        monkeypatch.setenv(key, value)

    server = ThreadingHTTPServer(("127.0.0.1", 0), ScriptedHandler)
    server.requests = []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(gate_api, "API", f"http://127.0.0.1:{server.server_port}")
    gate = Gate(server)
    clock = SimpleNamespace(monotonic=lambda: gate.now, sleep=gate.sleep)
    monkeypatch.setattr(gate_aggregate, "time", clock)
    yield gate
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("status", ["401 No", "403 No", "404 No", "429 No", "502 No"])
def test_an_http_error_status_ends_the_gate_at_the_first_read(gate, status):
    with pytest.raises(urllib.error.HTTPError, match=status.split()[0]):
        gate.run(runs=[answer({}, status=status), CI_COMPLETED])
    assert gate.server.requests == [RUNS] and gate.sleeps == []


def test_a_complete_answer_that_is_not_json_ends_the_gate_at_once(gate):
    page = raw(b"HTTP/1.1 200 OK\r\nContent-Length: 6\r\n\r\n<html>")
    with pytest.raises(json.JSONDecodeError):
        gate.run(runs=[page, CI_COMPLETED])
    assert gate.server.requests == [RUNS] and gate.sleeps == []


def test_the_read_door_of_the_other_gates_still_raises_a_dropped_read(gate):
    gate.server.script = {RUNS: [UNANSWERED]}
    with pytest.raises(http.client.RemoteDisconnected):
        gate_api.paginate(RUNS, "t", "workflow_runs")


CUT_CHUNK = raw(
    b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n20\r\n{"workflow_runs"'
)


@pytest.mark.xfail(strict=True, reason="red: #488")
@pytest.mark.parametrize(
    "dropped",
    [
        pytest.param(UNANSWERED, id="RemoteDisconnected"),
        pytest.param(reset, id="ConnectionResetError"),
        pytest.param(answer({"workflow_runs": []}, missing=4), id="IncompleteRead"),
        pytest.param(CUT_CHUNK, id="IncompleteRead-chunked"),
        pytest.param(raw(b"HTTP/1.1 20"), id="status-line-cut-short"),
    ],
)
def test_the_gate_polls_again_after_a_dropped_read(gate, capsys, dropped):
    assert gate.run(runs=[dropped, CI_COMPLETED]) == 0
    assert gate.sleeps == [15]
    assert f"waiting: dropped read of {RUNS}" in capsys.readouterr().out


@pytest.mark.xfail(strict=True, reason="red: #488")
def test_the_gate_polls_again_when_no_connection_can_be_made(gate, monkeypatch):
    with socket.create_server(("127.0.0.1", 0)) as closed:
        nobody = f"http://127.0.0.1:{closed.getsockname()[1]}"
    live = gate_api.API
    monkeypatch.setattr(gate_api, "API", nobody)

    def sleep_until_the_api_is_back(seconds):
        gate.sleep(seconds)
        gate_api.API = live

    gate_aggregate.time.sleep = sleep_until_the_api_is_back
    assert gate.run() == 0
    assert gate.sleeps == [15]


@pytest.mark.xfail(strict=True, reason="red: #488")
def test_a_dropped_job_list_never_counts_as_an_empty_one(gate, capsys):
    assert gate.run(ci_jobs=[UNANSWERED, CI_RED]) == 1
    assert gate.sleeps == [15]
    assert f"::error::{CI}: job 'test' concluded failure" in capsys.readouterr().out


@pytest.mark.xfail(strict=True, reason="red: #488")
def test_a_poll_with_a_dropped_read_discards_the_failure_it_read(gate, capsys):
    assert gate.run(ci_jobs=[CI_RED, CI_GREEN], own_jobs=[UNANSWERED, OWN_GREEN]) == 0
    assert gate.sleeps == [15]
    assert "::error::" not in capsys.readouterr().out


@pytest.mark.xfail(strict=True, reason="red: #488")
def test_reads_that_stay_dropped_are_red_at_the_limit(gate, capsys):
    assert gate.run(own_jobs=UNANSWERED) == 1
    assert 1500 < gate.now <= 1515
    errors = [
        line
        for line in capsys.readouterr().out.splitlines()
        if line.startswith("::error::")
    ]
    assert len(errors) == 1 and f"dropped read of {OWN_JOBS}" in errors[0]
