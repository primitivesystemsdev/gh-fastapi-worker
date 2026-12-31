# Add a background worker to FastAPI with GitHub CLI

Can a customer close the app after handing you a slow calculation? [Install the extension](#install) or [try it from a checkout](#try-it-without-github-cli).

- **One machine with a private, persistent disk?** [Add the SQLite worker](#add-the-worker-to-your-app).
- **Already have a Python function?** [Try a sales total for two customers](#try-your-own-report) with the editable SQLite router.
- **Need an invoice CSV after restart?** [Test two downloads with the same report ID](#try-an-invoice-csv-download).
- **API and worker on different machines?** [Try the Postgres example](#use-postgresql-without-a-shared-disk) if both can reach the same primary. Skip the SQLite demo.
- **Exporting a CSV from PostgreSQL?** [Set up the Docker Compose example](#export-a-csv-from-postgresql). Restart FastAPI after it saves the request, then run the worker and verify all 1,001 rows.
- **Lost a reply?** Check the original [SQLite receipt](#read-the-sample-receipt) or [Postgres report](#recover-the-postgresql-report) before setup. Switching databases won’t move a saved job.

With the extension installed, try one job in a temporary SQLite queue.

```sh
gh fastapi-worker demo
```

This [GitHub CLI extension](https://docs.github.com/en/github-cli/github-cli/creating-github-cli-extensions) includes an editable FastAPI router and a worker. The demo needs only Python and SQLite. After the first process exits, a worker matches two invoices to a sample payment of 125 cents. It uses no network, model or web server.

What if FastAPI stops after HTTP 202? [Compare the worker with BackgroundTasks](#what-happens-if-the-process-stops-after-fastapi-sends-202) or [try it in your browser](https://primitivesystemsdev.github.io/examples/fastapi/). You can also [start a worker that waits for new jobs](#wait-for-a-new-request).

Using the [Full Stack FastAPI Template](#try-a-report-in-the-full-stack-fastapi-template)? Try a report with its existing `CurrentUser` dependency.

Want to keep a SQLite receipt? [Try it in two terminals](#try-it-in-two-terminals). For a fresh trial with two customers using the same ID, [recover just one report](#recover-one-report-after-a-lost-202).

## Try it without GitHub CLI

On macOS or Linux, review [the command](gh-fastapi-worker) and [the files it runs](report_jobs/). With Python 3.11 through 3.14 and SQLite, run `python3 -ISB ./gh-fastapi-worker demo` from the checkout. If you use [uvx](https://docs.astral.sh/uv/guides/tools/), run this from the folder containing [pyproject.toml](pyproject.toml).

```sh
uvx --isolated --python 3.14 --from . primitive-fastapi-worker demo
```

Both paths run the [same demo](#try-one-job) and remove its temporary queue. The first uvx run can download Python and build dependencies. It leaves your app environment alone.

Want to close the terminal and read the same receipt later? From the checkout, use Bash or Zsh to copy the worker and runner to a new private directory. This step creates no queue.

```sh
worker_source="$PWD"
trial=$(mktemp -d "$HOME/invoice-trial.XXXXXX") && (
  cd "$trial" || exit 1
  for step in init check add-runner check-runner; do
    uvx --isolated --python 3.14 --from "$worker_source" primitive-fastapi-worker "$step" || exit 1
  done
) && printf 'Worker files ready in %s\n' "$trial"
```

Only after `Worker files ready`, [try it in two terminals](#try-it-in-two-terminals) in the printed folder. Those commands use your own `python3` with SQLite. Save the printed `cd` line from queue setup so you can [read the receipt](#read-the-sample-receipt) without sending a second job.

## Install

Use macOS or Linux with `env -S`, [GitHub CLI](https://cli.github.com/) and Python 3.11 to 3.14 with SQLite. Check that `python3` on your PATH is the interpreter you want. Review [the command](gh-fastapi-worker), [the comparison helper](compare_background.py), [the optional worker](run_worker.py) and [the files it copies](report_jobs/) first. `compare` and `recover` need FastAPI.

Check the installed version with `gh extension list`. The extension has no `--version` flag. For a new install, run this from a trusted directory using your usual GitHub CLI account. The download needs GitHub.

```sh
gh extension install primitivesystemsdev/gh-fastapi-worker --pin v1.13.0
```

Keep v1.2.0 or v1.3.0 for `compare` and the original demo. For `recover`, v1.4.0 also works. Version 1.5.0 added `--confirm` to the runner. Version 1.6.0 added `init-postgres`. Version 1.6.1 fixes a SQLite receipt error in new copies of `report_jobs`. Version 1.7.0 added `init-full-stack` for the Full Stack FastAPI Template. Version 1.7.1 stops before creating a package that could hide a local Python module. [Version 1.8.0](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.8.0) added [a check for the downloaded report](#check-a-downloaded-json-receipt) to new runner copies. Version 1.10.0 can [check a saved invoice CSV](#check-a-saved-invoice-csv). Version 1.9.0 added [one-report pickup](#finish-one-approved-report) to new runner copies. If you want to keep an older install, [try it with uvx](#recover-one-report-after-a-lost-202). GitHub CLI may show a [short commit ID](skills/fastapi-background-tasks/SKILL.md#check-the-source-first). Version 1.1.0 added `compare`. Version 1.0.0 still supports `demo`, `init` and `check`. For another version or source, check its instructions first.

## Try one job

```sh
gh fastapi-worker demo
```

A payment of 125 cents arrived. Can you explain it with invoices for 50 and 75 cents?

```json
{"id": "march", "before": "pending", "after": "succeeded", "minimumInvoices": 2}
```

The process that saves the job exits before the worker starts. The extension reads the pending request, runs the worker and checks the saved answer. It also checks that a second owner cannot read the first owner's answer. Each demo uses its own temporary queue and removes it on completion.

## Recover one report after a lost 202

Two customers call their reports `march`. Both approved the same 125-cent payment and invoices for 50 and 75 cents. Owner 2 is first in line. The app sends both responses and exits. The caller loses owner 1’s response. Can you finish just that report?

Check `gh fastapi-worker --help` for `recover`. With a version that lists it and a trusted `python3` with FastAPI and Pydantic 2, run

```sh
gh fastapi-worker recover
```

To try the same request without installing the extension, review [v1.11.0](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.11.0) first. This command can download the source, Python and dependencies into an isolated environment.

```sh
uvx --isolated --python 3.14 --with fastapi==0.168.3 \
  --from 'git+https://github.com/primitivesystemsdev/gh-fastapi-worker@v1.11.0' \
  primitive-fastapi-worker recover
```

Expect owner 1 to go from `pending` to `succeeded` with `minimumInvoices: 2`. Owner 2 stays `pending`. The worker checks the owner, ID, calculation revision and input digest before pickup. A fresh FastAPI process reads both receipts. There is no second POST for owner 1.

The trial uses synthetic approvals and a temporary SQLite queue. It takes no arguments, opens no port and removes the queue on exit. For an existing job, [check or finish one approved report](#finish-one-approved-report) with your copied runner. A general worker can pick up a different customer’s report first.

## Try an invoice CSV download

Two customers request `march`. Can each download the right answer when they come back? Use [v1.13.0](#install) in a fresh private directory outside your app. Check that `gh fastapi-worker --help` lists `init-invoice-csv` first.

```sh
gh fastapi-worker init-invoice-csv
```

The command verifies and copies ten files into a new `invoice-demo/`. It doesn’t install anything or open a queue. Stop on error. Review the new files, then use a Python environment with FastAPI, Pydantic 2 and HTTPX.

```sh
cd invoice-demo && python3 -EsB -m unittest -v check_invoice_csv
```

Expect `OK`. The test opens fresh FastAPI apps against temporary SQLite and checks the bytes from `GET /api/reports/march/download.csv`. Owner 7 gets `125,yes,2` while owner 8 is still waiting. A changed or missing approval snapshot blocks the download. Once owner 8’s report finishes, their row is `126,no,`.

The test checks the response in memory. Already have a file? [Check it against the original queue](#check-a-saved-invoice-csv) without submitting another job.

## What happens if the process stops after FastAPI sends 202?

If the process dies before the callback can do its work, can another process pick it up? Try both routes with the same payment.

```sh
gh fastapi-worker compare
```

This needs a trusted `python3` on your PATH with FastAPI and Pydantic 2. Or use [uv](https://docs.astral.sh/uv/) from a trusted directory to supply them for one run. Setup can download Python and dependencies.

```sh
uv run --isolated --no-project --python 3.13 --with fastapi==0.168.3 -- gh fastapi-worker compare
```

Without GitHub CLI, run this from the [reviewed worker checkout](#try-it-without-github-cli).

```sh
uv tool run --isolated --python 3.14 --from . --with fastapi==0.168.3 \
  primitive-fastapi-worker compare
```

From an existing app, replace `.` after `--from` with the quoted absolute path to the worker checkout. Even with your app’s virtual environment active, `uv tool run` and `uvx` use a separate environment. `--with` supplies FastAPI there. It leaves your app’s `pyproject.toml`, `uv.lock` and `.venv` alone.

To use your app’s installed FastAPI and Pydantic 2 instead, run `"/path/to/app/.venv/bin/python" -ISB ./gh-fastapi-worker compare` from the worker checkout with the path to your trusted interpreter.

The two routes both send 202. Look at what the next process can read.

```json
{"backgroundTasks": {"status": 202, "normal": 2, "interrupted": null}, "worker": {"status": 202, "before": "pending", "after": "succeeded", "minimumInvoices": 2, "otherOwnerStatus": 404}}
```

- **`BackgroundTasks` runs normally.** The app returns 202, then the callback saves the answer, 2.
- **`BackgroundTasks` stops early.** The app returns 202, then the callback calls `os._exit` before the calculation. No result is saved, so `interrupted` is `null`.
- **The worker takes over.** [The bundled route](report_jobs/routes.py) saves the job and returns 202, then its process exits abruptly. A fresh process reads the job as pending and a separate worker finishes it. The owner gets 2. A different owner gets 404.

[The helper](compare_background.py) calls a real FastAPI app through ASGI in temporary processes. It opens no port, reads no input from your current directory and never loads your app. It removes its temporary data on success. It does not test an HTTP server or a graceful shutdown.

**Stay on `BackgroundTasks` for short, best-effort work you can afford to lose.** Choose a durable worker when accepted work must survive a process exit or the caller needs to read the answer later.

## Ask a coding agent about BackgroundTasks

> Can we afford to lose this callback if the process stops after sending 202? Help me decide from the code first. Ask before installing or running anything.

The [project skill](skills/fastapi-background-tasks/SKILL.md) gives the agent a decision guide and the optional experiment above. You can read it without installing the extension.

With GitHub CLI 2.94.0, preview the guide.

```sh
gh skill preview primitivesystemsdev/gh-fastapi-worker fastapi-background-tasks@v1.13.0
```

Check `gh skill list` in a trusted Git project for an existing copy. To install the guide for Codex, run the following commands. For Claude Code, replace `codex` with `claude-code` in both.

```sh
gh skill install primitivesystemsdev/gh-fastapi-worker fastapi-background-tasks --pin v1.13.0 --agent codex --scope project
gh skill list --scope project --agent codex --json skillName,version,pinned
```

Look for `fastapi-background-tasks`, version `v1.13.0` and `"pinned":true`. This adds instructions to the project. To run the comparison, [install the extension](#install) separately.

## Try a report in the Full Stack FastAPI Template

Already sent `march`? As the same signed-in owner, read `GET /api/v1/reports/march` on the original app and database. Stop if the receipt is missing or different. Never POST again to check.

For a new trial, use v1.7.0 or later and check that `gh fastapi-worker --help` lists `init-full-stack`. In an empty private directory outside your app, download the template ZIP and leave it zipped.

```sh
gh release download fastapi-template-reports-691756d6 \
  --repo primitivesystemsdev/examples --pattern fastapi-template-reports.zip &&
  gh fastapi-worker init-full-stack
```

The second command verifies the local ZIP and creates a new `fastapi-template-reports/` directory. It leaves your app and database alone. Read `fastapi-template-reports/README.md` for the separate check with a clean template backend, Python 3.14 and disposable PostgreSQL. The check uses two synthetic owners and recovers a lost reply.

## Export a CSV from PostgreSQL

**Already saved `daily-1` or lost the reply?** Stay in the original Compose project and [check the request](https://github.com/primitivesystemsdev/examples/blob/c264b811466b744909bea51f8c508519a9eb314f/python/postgres_reports/readings/compose/README.md#recover-a-request). Stopping or recreating its database loses the demo queue.

For a new trial, [install v1.13.0](#install). Check that `gh fastapi-worker --help` lists `init-postgres-csv`. In a fresh private directory outside your app, download the [example](https://github.com/primitivesystemsdev/examples/releases/tag/fastapi-csv-worker-c264b811) and check it before starting Docker.

```sh
gh release download fastapi-csv-worker-c264b811 \
  --repo primitivesystemsdev/examples --pattern fastapi-csv-worker.zip &&
  gh fastapi-worker init-postgres-csv
```

The extension checks the SHA-256 and all 21 filenames before creating `fastapi-csv-worker/`. It refuses to overwrite an existing folder. It never starts a container or opens a database.

Open `fastapi-csv-worker/postgres_reports/readings/compose/README.md` and review the services. With Docker Compose, save a request and restart FastAPI **before** starting the worker. You should find the same pending request, then download both parts and verify all 1,001 rows. A second account gets a 404.

## Use PostgreSQL without a shared disk

If the app and the worker can reach the same PostgreSQL primary, they can run on separate machines. Save the approved invoice amounts before FastAPI returns 202. A Python process picks up the job. Use this for short, repeatable calculations. It holds a row lock while it works. For a long job, use a worker with a renewable lease.

For a new report, start in an empty private directory with Bash or Zsh. If you’ve already sent a request, [check it first](#recover-the-postgresql-report). Download [the ZIP](https://github.com/primitivesystemsdev/examples/releases/tag/fastapi-postgres-worker-e0ca0c25) once, or use GitHub CLI.

```sh
gh release download fastapi-postgres-worker-e0ca0c25 \
  --repo primitivesystemsdev/examples --pattern fastapi-postgres-worker.zip
```

Keep the file zipped. In the same shell, choose one setup command. If you have v1.13.0, v1.12.1, v1.12.0, v1.11.0, v1.10.0, v1.9.0, v1.8.0, v1.7.1, v1.7.0, v1.6.1 or v1.6.0, use

```sh
report_dir=
gh fastapi-worker init-postgres && report_dir="$PWD/fastapi-postgres-worker"
```

With an older extension or without GitHub CLI, keep your setup and use uvx. Review [v1.11.0](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.11.0) first. This command may download the source, Python and build dependencies.

```sh
report_dir=
uvx --isolated --python 3.14 \
  --from 'git+https://github.com/primitivesystemsdev/gh-fastapi-worker@v1.11.0' \
  primitive-fastapi-worker init-postgres && report_dir="$PWD/fastapi-postgres-worker"
```

`init-postgres` checks the ZIP's SHA-256 (`33f295d886480f9875ec589d25c84ec0c1721268a368f2a1421452e7db51df2a`) before writing any files. It creates only `fastapi-postgres-worker/`. It never downloads or runs the example, opens a database or moves an existing SQLite job.

- **Missing file or different checksum?** Check the exact release and filename. Download a fresh copy in a new directory.
- **Folder already there or setup stopped?** Preserve the files for review. Retry in a fresh directory. Don't run a partial copy.

After success, review `fastapi-postgres-worker/README.md` and the code. Try the calculation offline.

```sh
(cd "${report_dir:?Finish setup in this shell first}" && python3 -EBS -m postgres_reports.preview)
```

Expect `{"minimumInvoices":2}`. Two invoices for 6,000 cents match the 12,000-cent payment. The preview saves nothing.

### Check a saved Postgres report

Review `postgres_reports/test_reports.py` in the extracted folder. The tests create and drop schemas and need temporary tables. Use a **disposable database**, never your app database. Export `TEST_REPORT_DSN` privately for this test only.

Run this in the setup shell if `python3` already has FastAPI, Pydantic 2, HTTPX and Psycopg 3. Otherwise use the [isolated uv command](https://github.com/primitivesystemsdev/examples/blob/2b6bd650f1e11386be8521e772b63d2ce9c513e4/python/postgres_reports/DOWNLOAD.md#test-a-restart-on-a-disposable-database) inside `fastapi-postgres-worker/`.

```sh
(
  cd "${report_dir:?Finish setup in this shell first}" || exit 1
  python3 -EB -c 'import os, sys
if not os.getenv("TEST_REPORT_DSN", "").strip():
    sys.exit("Export TEST_REPORT_DSN for a disposable database.")' &&
  python3 -EB -m unittest -v postgres_reports.test_reports
)
```

Expect **four passes and zero skips**. `OK (skipped=4)` means no database check ran. A fresh API process reads `march` with `"result":{"minimumInvoices":2}`. A separate test interrupts a worker and checks that another worker can finish its report.

When [connecting your app](https://github.com/primitivesystemsdev/examples/blob/2b6bd650f1e11386be8521e772b63d2ce9c513e4/python/postgres_reports/README.md#mount-the-routes), keep both packages together. The worker takes eligible jobs across **all owners**.

### Recover the PostgreSQL report

Lost the POST reply? As the original owner, read the same URL. For the example mounted at `/api`, use `GET /api/reports/march`. HTTP 200 can still mean `pending`. Match `id`, `revision` and `inputSha256` to the approval. Read again if pending. Stop on a missing or mismatched receipt. Never resubmit or approve again to recover a reply.

## Add the worker to your app

Use this for a repeatable calculation on **one machine with a persistent local disk**. Keep quick work in the request. If you already have a worker that meets your deadline, keep it. A temporary serverless filesystem can lose the queue.

**Already using this worker?** Updating the extension leaves your app alone.
If a POST returned 500, [check the original report](report_jobs/README.md#check-a-saved-report-after-a-500).
You can review the [receipt change](https://github.com/primitivesystemsdev/gh-fastapi-worker/compare/v1.6.0...v1.6.1)
without replacing your calculation or queue.

**Already import `report_jobs`?** Run both commands below in an empty private directory. A new package can hide an existing `report_jobs.py` or an installed module. Version 1.7.1 checks for a sibling file the current Python interpreter can import. Check your other import paths separately.

From your app’s root or an empty private directory, create the eight files and compare them with the installed example.

```sh
gh fastapi-worker init &&
gh fastapi-worker check
```

`init` creates a new `report_jobs/` folder. It stops if that path exists. It leaves your app files, packages and databases alone. After an interruption, inspect any partial folder before continuing.

`check` compares the eight files without importing your project. Other files are ignored. A mismatch after you edit the calculation is expected. It tells you that the files differ from this version of the extension. Keep your changes and the version that owns any pending jobs.

If the name is taken, copy the checked folder into your app under an **unused** package name before creating a queue. For example, with `settlement_jobs/`, import `reports` from `settlement_jobs.routes` and run `python3 -EB -m unittest -v settlement_jobs.test_jobs` from its parent. Use that name throughout the [router guide](report_jobs/README.md), including the `init` and `work` commands. Skip the optional runner below. It imports `report_jobs` by name.

### Try your own report

Two customers ask for a sales total called `may`. Can a worker finish just the second request after the caller loses the reply?

Use [v1.13.0](#install) for a **new** trial. Existing v1.12.1, v1.12.0 and v1.11.0 installs also work. Look for `Jobs.work_approved` in `gh fastapi-worker --help`. Copies through v1.10.0 lack this method. Keep those copies and queues in place. You can also [generate the files from this checkout](#try-it-without-github-cli) in a separate directory.

After [creating and checking the package](#add-the-worker-to-your-app) in a fresh private directory, [check your edited function with just Python](#check-your-edited-function) or try the sample first. For [the sample test](report_jobs/test_jobs.py), use a trusted Python environment with FastAPI, Pydantic 2 and HTTPX.

```sh
python3 -EsB -m unittest -v report_jobs.test_jobs.ReportsTest.test_custom_report
```

Expect one passing test. Both customers submitted `{"amounts":[17,23]}`. A separate worker finishes owner 7’s report and a fresh app reads `{"total":40}`. Owner 8’s earlier report stays pending until ordinary pickup. The test uses a temporary queue and synthetic approvals.

#### Check your edited function

The test above creates its own `sales.py` and `calculation.py`. It can pass even if your total ignores refunds.

In the fresh trial folder, follow [Adapt the calculation](report_jobs/README.md#adapt-the-calculation) to create `sales.py` beside `report_jobs/` and replace only `report_jobs/calculation.py` with the sales adapter. Skip the router mount. Review both files before running this in Bash or Zsh. Use only pure standard-library code and synthetic data.

```sh
python3 -ISB - <<'PY'
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

if not Path("report_jobs/__init__.py").is_file():
    raise SystemExit("Run from the folder containing your edited report_jobs/.")
sys.path.insert(0, str(Path.cwd()))
from report_jobs.jobs import Jobs, encode

batch = {"amounts": [17, -5, 23]}
expected = {"total": 35}
with TemporaryDirectory() as tmp:
    db = Path(tmp).resolve() / "trial.sqlite"
    jobs = Jobs(db)
    jobs.init()
    earlier = jobs.submit(8, "may", batch)
    jobs.submit(7, "may", batch)
    jobs.work_approved(7, "may", jobs.revision, batch)
    reopened = Jobs(db)
    if reopened.read(8, "may") != earlier:
        raise SystemExit("The other customer's report changed.")
    if encode(reopened.read(7, "may")["result"]) != encode(expected):
        raise SystemExit("Saved result differs from the expected answer.")
print("The edited worker matched. Owner 8 is still pending.")
PY
```

For your own calculation, change `batch` to a validated example and `expected` to an answer you worked out independently. Run the block again for a new temporary queue. This checks the local calculation and pickup in one process. It skips HTTP and sign-in. A `KeyError` for `payment` usually means the invoice calculation is still in place.

When you mount the route, bind your Pydantic model with `batch_model` and use a fresh queue. To [pick one pending report](report_jobs/README.md#finish-just-this-owners-report), stop other workers and pass the server’s original approval to `Jobs.work_approved`. The optional runner’s `--finish-approved` is for the bundled invoice calculation only.

### Wait for a new request

The `work` command in [report_jobs](report_jobs/README.md) looks for one job and exits. To have a worker ready before a request comes in, add [run_worker.py](run_worker.py) after `init` and before editing the files.

```sh
gh fastapi-worker add-runner &&
gh fastapi-worker check-runner
```

`add-runner` creates one file. It stops if the path exists. Both commands compare the eight original files, and `check-runner` also compares the copy of `run_worker.py`. Neither opens a queue or starts a worker.

**Run one worker per queue.** The waiting modes can take approved work from **every owner** with a job in that file. There is no lock to keep a second worker out. Only use a private directory on persistent local disk with a calculation that is safe to repeat.

#### Finish one approved report

The caller lost a 202 and another customer's job is first in line. As the signed-in owner, GET the original report URL first. Never POST to check. If the receipt is missing or different, stop. If it's already complete, use that answer.

For the bundled invoice calculation, check `python3 -EBS run_worker.py --help` for both options below. They first appear in the v1.9.0 runner. Updating the extension leaves existing copies unchanged.

**Older copy?** Keep the original worker and database together. On v1.5.0 through v1.8.0, [check the receipt](#read-the-sample-receipt) with `--confirm`. Never run setup again or replace the runner to recover a report.

Set `REPORT_DB` to the app's original absolute SQLite path. Set `APPROVAL` to a private JSON file outside the project from your server's [original approval record](https://github.com/primitivesystemsdev/fastapi-background-worker/blob/666f19694521c315a7d9e479037e6f0bfcfa56a9/README.md#finish-one-approved-report). Supply only `owner` (positive integer or lowercase dashed UUID), `id`, `revision` and `batch` in up to 128 KiB. Keep invoice order. Never reconstruct the approval from a client request or the queue.

```sh
python3 -EBS run_worker.py "$REPORT_DB" --check-approved < "$APPROVAL"
```

Keep the database in place while the worker runs. Stop all workers before restoring a backup. Starting with v1.12.1, the runner checks the original revision and ordered batch again when it picks up the job. Earlier runners could finish a different batch if a backup was restored between the two checks.

This reads one receipt without picking up work. For `pending`, only if the operator wants this exact report and no other worker is running, run

```sh
python3 -EBS run_worker.py "$REPORT_DB" --finish-approved < "$APPROVAL"
```

Expect `succeeded`. A repeat leaves a saved result alone. Read the answer through the same authenticated GET. After an interruption check the receipt again. Avoid `--max-jobs 1` here because it may take a different customer's report.

#### Try it in two terminals

Use the private trial directory where you just ran the four setup commands. Review the copied code first. This example uses Python's standard library. You don't need to start a web server.

In terminal A, create a fresh sample queue once in Bash or Zsh. If you already submitted work, skip setup and [check the original receipt](#read-the-sample-receipt).

```sh
if [[ -n ${REPORT_DB:-} ]]; then
  echo 'REPORT_DB already set. Check the original queue.'
else
  sample=$(mktemp -d "$HOME/worker-sample.XXXXXX") &&
    export REPORT_DB="$sample/jobs.sqlite" &&
    python3 -EBS -m report_jobs init "$REPORT_DB" &&
    printf 'cd -- %q && export REPORT_DB=%q\n' "$PWD" "$REPORT_DB"
fi
```

Continue only after `Created the queue.` Save the printed `cd` line and paste it into a fresh terminal B using the same shell. It restores both the worker directory and the queue path. Stop if the command fails.

In terminal A, wait for one job.

```sh
python3 -EBS run_worker.py "$REPORT_DB" --max-jobs 1
```

Wait for `Ready for approved jobs.` The worker checks about once a second. It can wait indefinitely.

In terminal B, if you approve matching the sample payment of 125 cents to invoices of 50 and 75 cents, send it once. This stands in for your app's submission after sign-in and approval.

```sh
python3 -EBS - "$REPORT_DB" <<'PY'
import sys
from report_jobs.jobs import Jobs
print(Jobs(sys.argv[1]).submit(1, "march", {"payment": 125, "invoices": [50, 75]}))
PY
```

#### Read the sample receipt

Missed the reply or closed both terminals? In a fresh terminal, paste the saved `cd` line first. The `demo` and `recover` commands each use a new temporary queue.

Check `python3 -EBS run_worker.py --help` for `--confirm`. If you copied the [v1.4.0 runner](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.4.0#read-the-sample-receipt), keep its files and use that version’s instructions.

Pipe the original approved inputs to the runner. Here `1:march` means owner 1 and report ID `march`.

```sh
printf '%s\n' '{"payment":125,"invoices":[50,75]}' | python3 -EBS run_worker.py "$REPORT_DB" --confirm 1:march
```

- Expect `succeeded minimumInvoices=2`. For other invoices, `null` means no exact match.
- If it says `pending`, check terminal A and read again. If the worker stopped, confirm no other worker is running on this dedicated sample queue before repeating only the `--max-jobs 1` command.
- An error exits nonzero. Keep the original queue, journal and worker files. Never create a queue or submit again to recover a request.

This local operator check matches the owner, ID, inputs and calculation revision. It reads the existing private SQLite queue in rollback journal mode and checks the saved answer’s format. It never runs the calculation, submits work or repairs the queue.

Use a trusted positive integer or dashed UUID owner and the original report ID. Anyone with access to the queue can read other owners’ reports. Keep sensitive inputs out of shell history by redirecting a private file with `< approved.json`. Only the bundled invoice format is supported, up to 64 KiB of UTF-8 JSON.

#### Check a saved invoice CSV

If your app uses the [FastAPI starter’s invoice CSV format](https://github.com/primitivesystemsdev/fastapi-background-worker/blob/246ff25fca3f6dec37aeba75d8c1fce34b72d191/report_csv.py), the queue operator can check an existing file with Python alone. Use the original worker directory, private queue and approved input. Check for `--check-csv` in `python3 -EBS run_worker.py --help`. If absent, keep the original runner and check the authenticated download in your app.

For owner 1’s completed March sample, use the original `approved.json` containing `{"payment":125,"invoices":[50,75]}` and the file you already saved.

```sh
python3 -EBS run_worker.py "$REPORT_DB" --confirm 1:march --check-csv march.csv < approved.json
```

Expect `CSV bytes match the saved invoice result.` The check includes the final CRLF. The file has no owner or ID, so identical bytes cannot prove its origin. On failure, keep both files. Never submit again to check.

#### Check a downloaded JSON receipt

Using [the router in your app](report_jobs/README.md#connect-your-existing-app)? If the POST reply went missing, GET the original URL as the same signed-in owner. HTTP 200 can still mean `pending`. Once the state is `succeeded`, save that JSON privately as `march.json`. Never POST to check.

Check `python3 -EBS run_worker.py --help` for `--check-download`. This option needs the v1.8.0 runner or later. For an older copy, keep using `--confirm` and read the original report URL again. Leave the existing queue and runner in place.

The queue operator needs the original owner, ID and approved input. For owner 1 and report `march`, use the original `approved.json` containing `{"payment":125,"invoices":[50,75]}`.

```sh
python3 -EBS run_worker.py "$REPORT_DB" --confirm 1:march --check-download march.json < approved.json
```

Expect `Download matches the saved receipt.` and exit 0. This checks the ID, revision, input digest and answer, ignoring JSON spacing and key order. It cannot prove who downloaded identical contents. On failure, keep both files. [Check the queue](#read-the-sample-receipt) with `--confirm` alone on v1.5.0 or later.

#### Keep taking work

For an existing queue where the operator wants the worker to keep taking approved jobs, use this **instead** of the one-job command.

```sh
python3 -EBS run_worker.py "$REPORT_DB" --until-stopped
```

Ctrl+C or SIGTERM asks the worker to finish its current calculation and exit. Wait for it to stop before starting another. On error, keep the original file, journal and release together and [check the saved work](report_jobs/README.md#recover-work-left-by-an-upgrade).

### Run the FastAPI tests

Read [the tests](report_jobs/test_jobs.py) first. In a trusted project with FastAPI, Pydantic 2 and HTTPX installed, run this from the parent of `report_jobs/`.

```sh
python3 -EB -m unittest -v report_jobs.test_jobs
```

Or use [uv](https://docs.astral.sh/uv/) in an empty trial directory containing the generated package. Setup can download Python and dependencies.

```sh
uv run --isolated --no-project --python 3.13 --with fastapi==0.168.3 --with httpx==0.29.0 \
  python -EB -m unittest -v report_jobs.test_jobs
```

Expect six passing tests with this checkout, including [the custom report](#try-your-own-report). The v1.10.0 package has five. No test opens a port.

### Connect the routes

[Use your existing sign-in and approval checks](report_jobs/README.md#connect-your-existing-app). The app and worker need the same absolute path to a private SQLite file outside your release directory. Create it once and run one worker at a time.

If a response goes missing, read the original ID as the same authenticated owner and check the input digest and calculation revision. [Keep the old code for any unfinished jobs](report_jobs/README.md#recover-work-left-by-an-upgrade). A crash can repeat a calculation. Leave side effects such as charging a card or sending mail out of the worker.

## Develop

Run the extension tests from this checkout. Run them once with plain Python and again with FastAPI and Pydantic 2 available to `python3` on PATH. Each run skips the case for the other environment.

```sh
python3 -ISB -m unittest discover -s . -p test_extension.py -v
python3 -EBS -m unittest -v test_run_worker
```

## Source and license

This extension, its tests and the bundled example use the [MIT license](LICENSE). The eight files in `report_jobs/` come from the [Primitive Systems FastAPI example](https://github.com/primitivesystemsdev/examples/tree/dda84d396db470d98535420c7660cadd59888095/python/first_worker/app_jobs) and its [license](https://github.com/primitivesystemsdev/examples/blob/dda84d396db470d98535420c7660cadd59888095/python/LICENSE). The [source README](https://github.com/primitivesystemsdev/examples/blob/dda84d396db470d98535420c7660cadd59888095/README.md#license) lists the Python files covered by that notice.

The invoice demo adds the [download route](https://github.com/primitivesystemsdev/examples/blob/6754e4e0a2fd63b92d023860db865d6b48b541d0/python/first_worker/invoice_csv.py) and [its test](https://github.com/primitivesystemsdev/examples/blob/6754e4e0a2fd63b92d023860db865d6b48b541d0/python/first_worker/check_invoice_csv.py) as unchanged text files. Their 0.0.9 instructions refer to the same eight router files already included here. The extension checks the complete demo against the [0.0.10 `--invoice-csv` output](https://github.com/primitivesystemsdev/examples/releases/tag/python-worker-27d71644). No wheel download is needed.

[run_worker.py](run_worker.py) and [test_run_worker.py](test_run_worker.py) are adapted from [our FastAPI starter](https://github.com/primitivesystemsdev/fastapi-background-worker/tree/1a832dbaf0989403a30b15d0c7a11004501f9fc7) under the [same license](https://github.com/primitivesystemsdev/fastapi-background-worker/blob/1a832dbaf0989403a30b15d0c7a11004501f9fc7/LICENSE).
