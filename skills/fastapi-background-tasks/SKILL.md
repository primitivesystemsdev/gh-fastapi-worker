---
name: fastapi-background-tasks
description: Decide whether to keep FastAPI BackgroundTasks or choose a first background worker that waits for requests. Use when asked if BackgroundTasks survives a crash, restart or deploy, if 202 means work is saved, how to start a durable worker with SQLite or PostgreSQL, how to recover a request after a lost reply, how to recover an invoice CSV or a PostgreSQL export after restart, or how to check that a report was saved without running the queue.
license: MIT
---

# Keep BackgroundTasks or save the work

A 202 response tells the caller that FastAPI accepted the request. The process can still exit before it finishes the callback. Ask what the caller needs to survive a restart. Read the code and advise first. Take no action by default.

**Already submitted or unsure?** Skip setup and [check the original request](#recover-a-saved-or-uncertain-request).

- Run quick work inline and return the result.
- Keep `BackgroundTasks` for short, best-effort callbacks.
- Keep an existing worker that meets the need.
- When loss matters, commit approved input to durable storage before sending 202. Let a separate worker pick it up. The SQLite example needs one machine with a persistent local disk and a calculation that can safely repeat.

## When the API and worker cannot share a disk

**Exporting PostgreSQL readings to CSV?** For a fresh trial, use `init-postgres-csv`. `init-invoice-csv` tests SQLite downloads. `init-postgres` is for a short calculation.

If `daily-1` might exist, skip setup. Have the operator check the original Compose project using **Recover a request** in its guide. Stopping or recreating `db` loses the temporary queue.

[Verify v1.13.0](#check-the-source-first) and check that `gh fastapi-worker --help` lists `init-postgres-csv` exactly. Otherwise stop. With permission to download and unpack, run in a new empty private directory.

```sh
gh release download fastapi-csv-worker-c264b811 --repo primitivesystemsdev/examples --pattern fastapi-csv-worker.zip &&
gh fastapi-worker init-postgres-csv
```

The command checks the pinned SHA-256 and extracts 21 source files into a new `fastapi-csv-worker` directory. Stop on error. Review `fastapi-csv-worker/postgres_reports/readings/compose/README.md`. Leave Docker and the synthetic 1,001-row restart test to the operator.

**Already using Full Stack FastAPI Template with `CurrentUser` and PostgreSQL?** For a new report, use the template ZIP. Standalone `init-postgres` lacks the adapter.

1. [Verify v1.7.0 or later](#check-the-source-first) and find `init-full-stack` in `gh fastapi-worker --help`, or stop.
2. Ask permission to download and unpack. In an empty private directory, run

   ```sh
   gh release download fastapi-template-reports-691756d6 --repo primitivesystemsdev/examples --pattern fastapi-template-reports.zip &&
   gh fastapi-worker init-full-stack
   ```

   Give the command the unopened ZIP. It verifies the checksum and 17 filenames before extracting. It leaves the app and database alone.
3. Stop on any error. Review `fastapi-template-reports/README.md`. Leave the restart check to an operator with a synced template backend (Python 3.14), synthetic data and a disposable PostgreSQL database.

For any other app that already uses PostgreSQL, consider the [FastAPI report worker](https://github.com/primitivesystemsdev/examples/blob/2b6bd650f1e11386be8521e772b63d2ce9c513e4/python/postgres_reports/README.md) for a short, repeatable calculation. It holds a row lock through the calculation. Prefer a renewable lease for long jobs. Keep existing jobs in their original store.

For a new standalone trial, offer the [pinned ZIP](https://github.com/primitivesystemsdev/examples/releases/tag/fastapi-postgres-worker-e0ca0c25). Get permission before downloading it, unpacking it or running code. In a private directory containing only `fastapi-postgres-worker.zip`, [verify v1.13.0, v1.12.1, v1.12.0, v1.11.0, v1.10.0, v1.9.0, v1.8.0, v1.7.1, v1.7.0, v1.6.1 or v1.6.0](#check-the-source-first) and run `gh fastapi-worker init-postgres` to check its checksum and unpack it. With an older extension, keep the installation and follow the ZIP release instructions.

Stop on any error. Review the files first. The preview saves nothing. Leave database setup and worker launch to the operator. Both PostgreSQL worker modes can take other owners' jobs.

## When the API and worker share one persistent local disk

For an invoice CSV, [test two downloads](#try-an-invoice-csv-download). For a pure Python function, [try a custom report](#try-a-custom-report). The bundled `work` command handles one saved job and exits. Choose the optional runner to wait for requests or [check one original invoice approval](#check-one-original-invoice-approval). Retries can repeat a charge or email. Protect each side effect separately.

## Recover a saved or uncertain request

Skip the experiment and starter for a real request. With permission, GET the original ID through the app as the same authenticated owner. Match its revision and input digest to the approved values. Investigate a missing or mismatched receipt. Keep the queue and the release that accepted the work. Never run `init`, `init-invoice-csv`, `init-postgres`, `init-postgres-csv` or `init-full-stack`, resubmit or approve again to recover.

For the template's `march` request, use `GET /api/v1/reports/march` as the original owner in the original app and database. Do not POST, recopy files, run setup, approve or launch a worker. The SQLite and standalone PostgreSQL examples use different stores and checks.

## Check a saved report without running the queue

On a live app, use the authenticated owner GET above. This local SQLite check can read every owner's data and never replaces it.

An authorized local operator can use `--confirm OWNER:ID` in the `run_worker.py` copied from v1.13.0, [v1.12.1](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.12.1), [v1.12.0](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.12.0), [v1.11.0](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.11.0), [v1.10.0](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.10.0), [v1.9.0](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.9.0), [v1.8.0](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.8.0), [v1.7.1](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.7.1), [v1.7.0](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.7.0), [v1.6.1](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.6.1), [v1.6.0](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.6.0) or [v1.5.0](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.5.0). Run it from the original trusted starter with its original reviewed files. `REPORT_DB` must be the absolute path to the original private queue, which must already exist and use a rollback journal. Leave older copied runners untouched.

This example uses synthetic inputs for owner 1 only.

```sh
printf '%s\n' '{"payment":125,"invoices":[50,75]}' | python3 -EBS run_worker.py "$REPORT_DB" --confirm 1:march
```

For real data, have the operator pipe the original approved JSON to stdin privately. Keep it out of chat and shell history.

For a saved FastAPI invoice CSV with a v1.10.0, v1.11.0, v1.12.0, v1.12.1 or v1.13.0 runner, ask before comparing the existing file. Only if the original runner lists `--check-csv`, use `--confirm OWNER:ID --check-csv FILE` with the original queue and approved batch on stdin. A byte match cannot prove ownership. Keep both files on failure. Never replace a runner to check.

**Checking a saved download?** An owner GET can return HTTP 200 while a job is pending. Read the original URL again after completion. If the operator has saved the completed JSON privately and the original runner lists `--check-download` in `--help` (v1.8.0 or later), [compare that file](https://github.com/primitivesystemsdev/gh-fastapi-worker/blob/v1.8.0/README.md#check-a-downloaded-json-receipt) with the same owner, ID and approved input. Matching contents cannot prove who downloaded it. Keep a mismatch for review. Never submit another job to check.

Plain `--confirm` matches the owner, ID, revision and inputs, then validates the result shape. It never enqueues, replaces or runs a job.

| Output | Meaning |
|---|---|
| `pending` | Saved, with no result yet |
| `succeeded` | Saved and finished. The example gives `minimumInvoices=2`. |
| `null` | No exact match. Do not resubmit. |

On a nonzero exit, stop and preserve the original files.

## Check one original invoice approval

For the bundled SQLite invoice calculation, an operator with a v1.9.0, v1.10.0, v1.11.0, v1.12.0, v1.12.1 or v1.13.0 runner can [check a report from its original approval](https://github.com/primitivesystemsdev/gh-fastapi-worker/blob/v1.9.0/README.md#finish-one-approved-report). Verify that the copied runner lists `--check-approved` and `--finish-approved` in `--help`. An extension upgrade leaves the old runner in place.

Keep the server's original owner, ID, revision and ordered batch private. `--check-approved` reads the receipt without taking work. For a lost reply, stop after checking. Only the operator can choose to finish one pending report with `--finish-approved` after confirming no other worker is running. Stop every worker before restoring a backup. Starting with v1.12.1 the runner rechecks the revision and ordered batch at pickup. Never substitute `--max-jobs 1`. It may take a different customer's job.

## Check the source first

The extension needs GitHub CLI on macOS or Linux and Python 3.11 through 3.14 with SQLite. Use v1.13.0 for a new install. Versions before v1.12.0 lack `init-invoice-csv`. Keep the original release for existing work. A new extension and an older runner can differ. Use the version that supplied the runner to check its files. Versions 1.6.1 and 1.6.0 support `init-postgres` but lack `init-full-stack`. Version 1.5.0 lacks both. An extension update leaves existing app files unchanged. A verified v1.4.0 still supports `recover`, the starter and comparison. A verified v1.2.0 or v1.3.0 supports the starter and comparison. An existing verified v1.1.0 can still run the comparison. Never upgrade automatically.

1. Check `gh extension list` with permission to contact GitHub. The extension has no `--version` flag. If another source uses the `fastapi-worker` name, leave it in place and stop.
2. Review v1.13.0 for a new install and look up its commit. For an existing [v1.12.1](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.12.1), [v1.12.0](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.12.0), [v1.11.0](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.11.0), [v1.10.0](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.10.0), [v1.9.0](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.9.0), [v1.8.0](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.8.0), [v1.7.1](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.7.1), [v1.7.0](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.7.0), [v1.6.1](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.6.1), [v1.6.0](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.6.0), [v1.5.0](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.5.0), [v1.4.0](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.4.0), [v1.3.0](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.3.0), [v1.2.0](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.2.0) or [v1.1.0](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.1.0), review that source and use its tag in the lookup. Stop if the tag is unavailable.

   ```sh
   gh api repos/primitivesystemsdev/gh-fastapi-worker/commits/refs/tags/v1.13.0 --jq .sha
   ```

3. Only if the extension is absent, get separate approval to install it.

   ```sh
   gh extension install primitivesystemsdev/gh-fastapi-worker --pin v1.13.0
   ```

4. Check `gh extension list` for `primitivesystemsdev/gh-fastapi-worker` at the version you reviewed. If it shows a short ID, match the first eight characters from step 2. If the version is different or unclear, leave it in place and stop.

## Try it without GitHub CLI

If GitHub CLI is unavailable, offer the [v1.12.1 checkout instructions](https://github.com/primitivesystemsdev/gh-fastapi-worker/blob/v1.12.1/README.md#try-it-without-github-cli) for a new trial. Leave an existing [v1.8.0 checkout](https://github.com/primitivesystemsdev/gh-fastapi-worker/blob/v1.8.0/README.md#try-it-without-github-cli) in place. Verify the checkout with the user. With permission, run `python3 -ISB ./gh-fastapi-worker demo` there. It uses temporary files.

For the interruption comparison, the checkout also supports `uv tool run --isolated --python 3.14 --from . --with fastapi==0.168.3 primitive-fastapi-worker compare`. Get permission first. This can download Python and packages. Run from the reviewed checkout and leave the user's app alone.

## Show the difference locally

Run this optional experiment only with the user's authorization. First [verify the installed version or short commit ID](#check-the-source-first). The trusted `python3` on PATH must have FastAPI and Pydantic 2.

```sh
gh fastapi-worker compare
```

The command takes no input and opens no port. It uses a synthetic payment and abruptly exits its own temporary child processes after FastAPI sends 202 to ASGI. Never target the user's live process.

| Case | Expected result |
|---|---|
| Callback runs normally | `2` |
| Process stops before calculation | `null` |
| Input committed to SQLite before 202, then caller stops | A fresh process sees `pending`. A separate worker succeeds with `minimumInvoices=2`. Owner 2 gets 404. |

Report what you observed and whether the loss matters for this task. This experiment simulates an abrupt process exit. Graceful shutdown and delivery guarantees are outside the test.

## Try two owners with the same ID

If a new app needs to recover **one** request after a lost 202, offer this trial before creating files. For a real request, [read the receipt](#recover-a-saved-or-uncertain-request) and stop.

With a [verified v1.13.0, v1.12.1, v1.12.0, v1.11.0, v1.10.0, v1.9.0, v1.8.0, v1.7.1, v1.7.0, v1.6.1, v1.6.0, v1.5.0 or v1.4.0 extension](#check-the-source-first), FastAPI and Pydantic 2, ask permission to run `gh fastapi-worker recover`. It uses a temporary database and synthetic data. An alternative [v1.4.0 uvx command](https://github.com/primitivesystemsdev/gh-fastapi-worker/blob/v1.4.0/README.md#recover-one-report-after-a-lost-202) needs permission to download and run code.

Both owners use `march` and the same inputs. Expect owner 1 to go from `pending` to `succeeded` with `minimumInvoices` equal to 2. Owner 2 must stay `pending`. Stop on any other outcome. Running a queue-wide worker once can finish the wrong person's report.

## Try an invoice CSV download

For a fresh trial only, [verify v1.13.0 or v1.12.1](#check-the-source-first) and look for `init-invoice-csv` in `gh fastapi-worker --help`. If absent, stop. With permission, run this in an empty private directory outside the app.

```sh
gh fastapi-worker init-invoice-csv
```

Stop on error. Leave any existing folder alone. Review the new `invoice-demo/` files, then ask before running this test with FastAPI, Pydantic 2 and HTTPX.

```sh
cd invoice-demo && python3 -EsB -m unittest -v check_invoice_csv
```

Expect `OK`. Fresh FastAPI apps check the CSV bytes for two owners sharing `march`. Owner 7 gets `125,yes,2` while owner 8 is still waiting. A missing or changed approval snapshot blocks the download. The test uses temporary SQLite, saves no CSV file and needs no real account. Stop here.

## Create a fresh starter

If an earlier SQLite app returned 500 after a POST, [check the saved report](https://github.com/primitivesystemsdev/gh-fastapi-worker/blob/v1.6.1/report_jobs/README.md#check-a-saved-report-after-a-500) before suggesting another write. A missing reply can still mean the job was saved. Keep the original queue and calculation.

For SQLite, first [verify v1.13.0, v1.12.1, v1.12.0, v1.11.0, v1.10.0, v1.9.0, v1.8.0, v1.7.1, v1.7.0, v1.6.1, v1.6.0, v1.5.0, v1.4.0, v1.3.0 or v1.2.0](#check-the-source-first). If the user wants new files, suggest an empty trusted directory and get express authorization. These commands only copy or check files. Stop on any error and inspect partial files.

```sh
gh fastapi-worker init && gh fastapi-worker check
```

Before copying the package into an app, check whether the app already imports `report_jobs`. If it does, keep the original module. Follow [the alternate name example](https://github.com/primitivesystemsdev/gh-fastapi-worker/blob/v1.8.0/README.md#add-the-worker-to-your-app) and skip the waiting runner. It imports `report_jobs` by name.

If the name is free and the user wants the optional runner, add it before customizing anything.

```sh
gh fastapi-worker add-runner && gh fastapi-worker check-runner
```

Review `report_jobs/` and `run_worker.py` before use. Connect the app's existing sign-in and approval checks using `report_jobs/README.md`.

## Try a custom report

For a **new** calculation, [verify v1.13.0, v1.12.1, v1.12.0 or v1.11.0](#check-the-source-first) and look for `Jobs.work_approved` in `gh fastapi-worker --help`. Earlier copies lack this method. Leave them with their original queues.

With permission, [create and check the starter](#create-a-fresh-starter) in an empty private directory. Skip the invoice runner. Review `report_jobs/test_jobs.py`. Ask before running this test from the same directory with a trusted Python environment containing FastAPI, Pydantic 2 and HTTPX.

```sh
python3 -EsB -m unittest -v report_jobs.test_jobs.ReportsTest.test_custom_report
```

Expect one passing test. Two owners use `may` and the same amounts in a temporary queue. A separate worker finishes owner 7’s report after the caller loses the reply. A fresh app reads `{"total":40}` for owner 7 while owner 8’s earlier request stays pending until ordinary pickup.

For the app, [adapt the calculation](https://github.com/primitivesystemsdev/examples/blob/dda84d396db470d98535420c7660cadd59888095/python/first_worker/app_jobs/README.md#adapt-the-calculation) with `batch_model` and a fresh queue. Keep its sign-in and approval checks. First match the owner’s pending receipt to the original approval by ID, revision and input digest. Leave it to the operator to stop other workers and [run a separate worker](https://github.com/primitivesystemsdev/examples/blob/dda84d396db470d98535420c7660cadd59888095/python/first_worker/app_jobs/README.md#finish-just-this-owners-report) against that same private database. Call `jobs.work_approved(owner, key, revision, batch)` with the typed owner, ID, revision and validated batch in its original order from the server’s approval record. Never reconstruct it from the queue or client.

`True` means saved and `False` means already saved. Check the original URL as the same owner. On conflict or error, stop. Never resubmit or substitute a queue-wide worker.

## Leave the launch to the operator

The waiting modes serve all owners of an existing queue, including current and future approved requests. Have the operator check access to the private file on persistent local disk. Run only one worker per queue. The operator chooses a job limit or `--until-stopped` and launches it explicitly.

```sh
python3 -EBS run_worker.py ABSOLUTE_DB_PATH --max-jobs 1
```

`--max-jobs 1` may wait indefinitely for work. SIGINT or SIGTERM lets an active calculation finish. Never approve requests, set up a queue, launch the runner or create a background daemon on the operator's behalf.
