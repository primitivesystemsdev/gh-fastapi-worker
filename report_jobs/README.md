# Add a calculation to an existing FastAPI app

Use [BackgroundTasks](https://fastapi.tiangolo.com/tutorial/background-tasks/)
for a short callback you can afford to lose. If a report needs to survive
a restart, choose where to save it.

- **One machine with persistent disk?** Use the SQLite worker below.
- **Already have sign-in and PostgreSQL?** [Try two workers](https://github.com/primitivesystemsdev/examples/blob/dfcd19efc335d9bba092a88d71887aaeaf877dff/python/postgres_reports/README.md#try-it-with-two-workers).
  One skips the row the other has locked.

If a POST reply goes missing, GET the original report URL as the same
owner. Another owner gets 404 unless they have their own report with
that ID.

A 202 receipt describes the request at commit. The worker might finish
before the browser sees it. Read the same URL for the latest status.
If the queue disk disappears, restore that disk before checking. Don't
point the app at an empty file or submit again to find out what happened.
[Check a saved report after a 500](#check-a-saved-report-after-a-500).

How few invoices could explain a payment of 125 cents? With invoices for
50 and 75 cents, the answer is two. Add an invoice for 125 cents and the
answer is one. Each request can supply a different batch. The API saves
the approved inputs to SQLite. A second process does the search.
Both run locally. You can test this with synthetic data and no account.

## Try two owners offline

From the directory containing this package, use Python 3.11+ with SQLite,
FastAPI, Pydantic 2 and HTTPX for the tests. These commands assume the
package name is `report_jobs`. Pick a name distinct from your app and installed
packages. Run this test in a compatible project environment or in isolation
with uv. Setup may download packages.

```sh
uv run --isolated --no-project --with fastapi==0.168.3 --with httpx==0.29.0 \
  python -EB -m unittest -v report_jobs.test_jobs
```

Expect five passing tests. One submits different batches for two
synthetic owners (`1` and `UUID(int=1)`) using the same request ID.
It drops the approval grants and reads the results after two separate
worker processes finish. The others check request pickup and that
replacement code, even with only new line endings, leaves old work
pending and reports it. None opens a port or uses a real account.

## Connect your existing app

Review these files before using them. Keep a private directory on one
persistent local disk outside the application releases. Supply the **same
absolute path** in `REPORT_DB` to the API and worker through trusted
deployment configuration. Initialize the file once, never on startup.
For a new private directory on a development machine, run this from
the parent of `report_jobs` and use the same path in both terminals.

The Bash and Zsh commands use `python3`. Substitute `python` if that's
your project's launcher. Before switching terminals, run
`python3 -ISB -c 'import sys; print(sys.executable)'`. In the other
terminal, quote the printed path in place of `python3` and set `REPORT_DB`
to the original absolute path. Skip `init` if you already have a queue.

```sh
export REPORT_DB="$HOME/.report-jobs/reports.sqlite"
mkdir -m 700 "$HOME/.report-jobs" &&
  python3 -EBS -m report_jobs init "$REPORT_DB"
```

Stop if either command fails. If only the Python command was missing,
confirm that `mkdir` just created this empty directory and `REPORT_DB`
is unchanged. Then run only the `init` line with the correct interpreter.
An existing file may hold approved work.
If the worker cannot open it, check the absolute path, disk mount and
permissions in both terminals. Keep the original queue. Running `init` at
a new path would leave the old requests behind.

Mount the router in your existing FastAPI app. Here `current_owner` is
your app's authentication dependency. It must check access on every read
and submission. Return a stable `int` from 1 through `2**63 - 1` or a
`uuid.UUID` object. For an authenticated record with a UUID string,
convert it inside that dependency with `uuid.UUID(current_user.user_id)`.
Strings and booleans are rejected. Keep owner IDs and their types stable.
Never reassign them. Keep your normal request size limits, permissions
and CSRF controls.

SQLite stores tagged text so `1` and `uuid.UUID(int=1)` have separate
receipts. The approval function receives the original typed ID. Initialize
a fresh database for this queue. Leave any stock forecast database in place.

```python
import os
from report_jobs.routes import reports

app.include_router(
    reports(os.environ["REPORT_DB"], current_owner, approved),
    prefix="/api",
)
```

Supply a synchronous `approved(owner, key, revision, batch)` function.
Return `True` only for an existing, explicit operator approval of **all
four values**. Check trusted server records. Neither a user field nor
possession of the URL grants permission. The revision is the SHA-256 of
the reviewed `calculation.py` bytes. A batch is a validated dictionary
with whole cents. Acceptance authorizes later work even if the grant is
removed. Removing the grant blocks another POST, even for an exact replay.
See `test_jobs.py` for a synthetic policy.

1. Save a unique ID before sending anything. After approval, POST
   `{"invoices":[50,75],"payment":125}` to `/api/reports/march`.
   Expect 202 while pending. Use a fresh ID for each different request.
2. If the reply is lost, GET that same path with the same signed-in
   owner. Match the revision and `inputSha256` to the approved values.
   Compute the latter with `hashlib.sha256(encode(batch).encode()).hexdigest()`
   using `encode` from `report_jobs.jobs`. A missing or mismatched
   receipt needs investigation. Never grant another approval to recover.
3. To run the oldest pending job for this revision, even with the app stopped,
   run `python3 -EBS -m report_jobs work "$REPORT_DB"` from the same release.
   Run once per job. Restart the app if needed and GET the original path.
   Expect `succeeded` and `{"minimumInvoices":2}` in `result`.

A matching, still-approved POST replays the pending or completed receipt
(202 or 200). Changed data or revision under an already used owner and
ID returns 409 after authorization. Another owner sees 404 until they have
a receipt of their own. A receipt survives redeploys as long as the file
survives. Restore the original reviewed release to finish its pending work.

Receipt lookup and worker pickup normally read the queue in read-only
mode. If SQLite needs to roll back an interrupted write, they retry once
with write access to the existing file. Keep the journal in place and
allow writes to the file and its directory for recovery. Neither operation
creates a missing queue.

## Check a saved report after a 500

Older copies of `Jobs.submit` called `self.read` after committing. If the
disk disappeared between the two calls, the app could return 500 even
though the request was saved.

1. Check that the API and worker still point at the original private
   queue. Keep its journal with it. If the disk is missing, stop both
   processes until the original disk is back.
2. As the same owner, GET `/reports/{key}` with the original key. Match
   `revision` and `inputSha256` to the approved request before using the
   result. If the receipt is missing or doesn't match, stop and check the
   account, key and queue. A missing reply doesn't justify a new approval.
3. If the report is pending, [use the original calculation](#recover-work-left-by-an-upgrade).

To update an edited copy, compare the receipt methods in [jobs.py](jobs.py)
with yours. The fixed version selects the result with the request and builds
the receipt from that row after commit. Keep your owner checks and
`calculation.py` intact. In a private test copy, [run the tests](#try-two-owners-offline).
The handoff test moves the queue offline just after commit and still gets a 202.
Adapt the sample inputs and expected results if you changed the calculation.

## Recover work left by an upgrade

`work` exits with status 1 if it finds no job for its own revision but
approved work is pending under another. An empty or fully completed queue
exits with 0. This check is read-only and runs only when no job was saved.

Changing only the line endings of `calculation.py` also changes its revision.
Use the release that accepted the original work.

1. Keep the queue file. Do not run `init`, edit rows or approve again.
2. Restore the original reviewed release and its Python environment in a
   separate directory. Keep the package name and exact file bytes.
3. GET a pending receipt as its owner. From the restored package's parent,
   compare its `revision` with the output of this command. Stop if they differ.

   ```sh
   python3 -ISB -c 'import hashlib, pathlib
   print(hashlib.sha256(pathlib.Path("report_jobs/calculation.py").read_bytes()).hexdigest())'
   ```

4. From that same directory, run
   `python3 -EBS -m report_jobs work "$REPORT_DB"` once per job, using the
   original absolute path. Then return to the new release.

Older releases can report no work and exit successfully while jobs for a
different revision remain pending. Check the saved receipts again. Run
newer work from its own reviewed release.

## Adapt the calculation

Change the bounded `Batch` model in `routes.py` and the self-contained pure
function in `calculation.py` together. Return a nonempty JSON object.
Each encoded input and output must fit in 64 KiB. The example accepts up
to 100 invoices and amounts up to 250,000 cents. No exact match returns
`{"minimumInvoices":null}`. The worker command uses `-S`, which skips
site-packages. Keep this example self-contained with the standard library.

Only `calculation.py` is hashed. Keep each release immutable, including
its Python runtime. A changed helper or dependency with unchanged
`calculation.py` can run an old request under new behavior. For any such
change, update a revision comment in `calculation.py` before starting
the new API or worker. Keep the original environment to finish old work.

Use one trusted worker at a time. An interruption can repeat work. A
failure leaves the job pending and can block later jobs of that revision.
Investigate before retrying. Keep irreversible effects out of the function.
Inputs and results stay on disk until you retire the file. This example
has no automatic cleanup, scheduler, quotas or multi-host coordination.
