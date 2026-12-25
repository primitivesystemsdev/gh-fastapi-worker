"""Does a report survive an abrupt exit after FastAPI sends the response?

Run a BackgroundTasks callback to completion, then stop it in a fresh process.
Repeat with the bundled router and a separate worker. This exercise covers
abrupt termination after a 202 response, outside a graceful shutdown.

The extension copies this helper and report_jobs into a private directory.
It checks the JSON on success. Exit code 3 indicates a missing dependency.
"""

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
KEY = "march"
BATCH = {"payment": 125, "invoices": [50, 75]}

MISSING_DEPENDENCY = 3
STOPPED_IN_CALLBACK = 41
STOPPED_AFTER_SUBMIT = 42

# Time limits only prevent hangs. No result depends on timing.
DEADLINE = time.monotonic() + 40
CHILD = """
import sys
sys.path.insert(0, sys.argv[1])
import compare_background
getattr(compare_background, sys.argv[2])(*sys.argv[3:])
"""


class MissingDependency(Exception):
    pass


# --- Helpers used inside child processes ---


def load_fastapi():
    try:
        import pydantic

        if pydantic.VERSION.split(".")[0] != "2":
            sys.exit(MISSING_DEPENDENCY)
        import fastapi
    except ImportError:
        sys.exit(MISSING_DEPENDENCY)
    return fastapi


async def request(app, method, sent):
    """Call the ASGI app directly, recording each message it sends."""
    body = json.dumps(BATCH).encode() if method == "POST" else b""
    incoming = [{"type": "http.request", "body": body, "more_body": False}]
    path = f"/reports/{KEY}"
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [(b"host", b"localhost"), (b"content-type", b"application/json")],
        "client": None,
        "server": None,
    }

    async def receive():
        return incoming.pop() if incoming else {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    await app(scope, receive, send)


def delivered(sent, status):
    """Return the response, or fail unless its start and final body were sent."""
    kinds = [message["type"] for message in sent]
    if kinds != ["http.response.start", "http.response.body"]:
        raise RuntimeError("Incomplete response")
    if sent[1].get("more_body", False) or sent[0]["status"] != status:
        raise RuntimeError("Unexpected response")
    return {"status": sent[0]["status"], "body": json.loads(sent[1]["body"])}


def stop_process(code, sent):
    """Confirm the 202 was delivered, then exit at once with no cleanup."""
    print(json.dumps(delivered(sent, 202)), flush=True)
    os._exit(code)


def durable_app(work, owner):
    fastapi = load_fastapi()
    from report_jobs.routes import reports

    def approved(user, key, revision, batch):
        return (user, key, batch) == (1, KEY, BATCH)

    app = fastapi.FastAPI()
    app.include_router(reports(Path(work, "jobs.db"), lambda: owner, approved))
    return app


# --- Steps: each runs in its own new process ---


def background(work, name):
    """POST to a BackgroundTasks route. "interrupted" stops inside the callback."""
    fastapi = load_fastapi()
    from report_jobs.calculation import calculate
    from report_jobs.routes import Batch

    app = fastapi.FastAPI()
    sent = []

    def make_report(batch):
        delivered(sent, 202)  # The app already sent its whole response.
        if name == "interrupted":
            stop_process(STOPPED_IN_CALLBACK, sent)
        answer = calculate(batch)["minimumInvoices"]
        with open(Path(work, f"{name}.json"), "x") as file:
            json.dump(answer, file)

    @app.post("/reports/{key}", status_code=202)
    def submit_report(key: str, batch: Batch, tasks: fastapi.BackgroundTasks):
        tasks.add_task(make_report, batch.model_dump())
        return {"id": key, "state": "accepted"}

    asyncio.run(request(app, "POST", sent))
    print(json.dumps(delivered(sent, 202)))


def saved(work, name):
    """Read what a callback saved, if anything."""
    path = Path(work, f"{name}.json")
    print(path.read_text() if path.exists() else "null")


def submit(work):
    """POST to the durable router, then stop before any work is done."""
    app = durable_app(work, 1)
    from report_jobs.jobs import Jobs

    Jobs(Path(work, "jobs.db")).init()
    sent = []
    asyncio.run(request(app, "POST", sent))
    stop_process(STOPPED_AFTER_SUBMIT, sent)


def receipts(work):
    """GET the same report as its owner, then as a different owner."""
    responses = []
    for owner, status in ((1, 200), (2, 404)):
        sent = []
        asyncio.run(request(durable_app(work, owner), "GET", sent))
        responses.append(delivered(sent, status))
    print(json.dumps(responses))


# --- Parent process ---


def run(*args, expect=0):
    done = subprocess.run(
        [sys.executable, *args],
        check=False,
        cwd=HERE,
        env={},
        timeout=min(15, DEADLINE - time.monotonic()),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    if done.returncode == MISSING_DEPENDENCY:
        raise MissingDependency
    if done.returncode != expect:
        raise RuntimeError("Unexpected exit code")
    return done.stdout


def step(name, *args, expect=0):
    return json.loads(run("-IB", "-c", CHILD, str(HERE), name, *args, expect=expect))


def experiment(work):
    # Use the same route and callback with and without the stop.
    step("background", work, "normal")
    stopped = step("background", work, "interrupted", expect=STOPPED_IN_CALLBACK)
    normal = step("saved", work, "normal")
    interrupted = step("saved", work, "interrupted")

    # The router commits the job before the 202 so a worker can find it.
    submitted = step("submit", work, expect=STOPPED_AFTER_SUBMIT)
    before, _ = step("receipts", work)
    database = str(Path(work, "jobs.db"))
    if run("-EsSB", "-m", "report_jobs", "work", database) != b"Saved a result.\n":
        raise RuntimeError("The worker did not save a result")
    after, other = step("receipts", work)

    # The receipt must stay the same apart from its state and result.
    finished = {"state": "succeeded", "result": {"minimumInvoices": 2}}
    if before["body"] != submitted["body"]:
        raise RuntimeError("The pending receipt changed")
    if after["body"] != {**before["body"], **finished}:
        raise RuntimeError("The finished receipt is wrong")

    return {
        "backgroundTasks": {
            "status": stopped["status"],
            "normal": normal,
            "interrupted": interrupted,
        },
        "worker": {
            "status": submitted["status"],
            "before": before["body"]["state"],
            "after": after["body"]["state"],
            "minimumInvoices": after["body"]["result"]["minimumInvoices"],
            "otherOwnerStatus": other["status"],
        },
    }


def main():
    # Steps are not command-line options, so no argument can aim one at user data.
    if len(sys.argv) != 1:
        print("Error: This experiment takes no arguments.", file=sys.stderr)
        return 1
    try:
        with tempfile.TemporaryDirectory(
            prefix="compare-background-", dir=HERE
        ) as work:
            report = experiment(work)
        line = (json.dumps(report) + "\n").encode()
        if os.write(1, line) != len(line):
            raise OSError("Short write")
    except MissingDependency:
        print(
            "Error: Install FastAPI with Pydantic 2 for this Python.", file=sys.stderr
        )
        return MISSING_DEPENDENCY
    except (
        OSError,
        RuntimeError,
        ValueError,
        LookupError,
        TypeError,
        subprocess.SubprocessError,
        KeyboardInterrupt,
    ):
        print("Error: The experiment failed. No result was confirmed.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
