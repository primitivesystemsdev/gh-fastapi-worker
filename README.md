# Add a background worker to FastAPI with GitHub CLI

Can a customer close the app after handing you a slow calculation? Save the approved inputs to SQLite, let a separate Python process do the work and read the answer after a restart.

```sh
gh fastapi-worker demo
```

This [GitHub CLI extension](https://docs.github.com/en/github-cli/github-cli/creating-github-cli-extensions) includes an editable FastAPI router and a worker. The demo needs only Python and SQLite. It uses no network, model or web server.

## Install

Use macOS or Linux with `env -S`, [GitHub CLI](https://cli.github.com/) and Python 3.11 to 3.14 with SQLite. Check that `python3` on your PATH is the interpreter you want. Review [the command](gh-fastapi-worker) and [the files it copies](report_jobs/) first.

Check `gh extension list`. For a new install, run this from a trusted directory using your usual GitHub CLI account. The download needs GitHub.

```sh
gh extension install primitivesystemsdev/gh-fastapi-worker --pin v1.0.0
```

Skip installation if you already have this version. If you have a different version or source, check its instructions before continuing.

## Try one job

```sh
gh fastapi-worker demo
```

A payment of 125 cents arrived. Can you explain it with invoices for 50 and 75 cents?

```json
{"id": "march", "before": "pending", "after": "succeeded", "minimumInvoices": 2}
```

The process that saves the job exits before the worker starts. The extension reads the pending request, runs the worker and checks the saved answer. It also checks that a second owner cannot read the first owner's answer. Each demo uses its own temporary queue and removes it on completion.

## Add the worker to your app

Use this for a repeatable calculation on **one machine with a persistent local disk**. Keep quick work in the request. If you already have a worker that meets your deadline, keep it. A temporary serverless filesystem can lose the queue.

From your app’s root or an empty private directory, create the eight files and compare them with the installed example.

```sh
gh fastapi-worker init &&
gh fastapi-worker check
```

`init` creates a new `report_jobs/` folder. It stops if that path exists. It leaves your app files, packages and databases alone. After an interruption, inspect any partial folder before continuing.

`check` compares the eight files without importing your project. Other files are ignored. A mismatch after you edit the calculation is expected. It tells you that the files differ from this version of the extension. Keep your changes and the version that owns any pending jobs.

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

Expect five passing tests. Two customers use the same ID for different invoices. Each gets their own answer from FastAPI after two workers run in sequence. The requests run in memory without opening a port.

### Connect the routes

[Use your existing sign-in and approval checks](report_jobs/README.md#connect-your-existing-app). The app and worker need the same absolute path to a private SQLite file outside your release directory. Create it once and run one worker at a time.

If a response goes missing, read the original ID as the same authenticated owner and check the input digest and calculation revision. [Keep the old code for any unfinished jobs](report_jobs/README.md#recover-work-left-by-an-upgrade). A crash can repeat a calculation. Leave side effects such as charging a card or sending mail out of the worker.

## Develop

From this checkout, run the extension tests with just Python.

```sh
python3 -ISB -m unittest discover -s . -p test_extension.py -v
```

## Source and license

This extension, its tests and the bundled example use the [MIT license](LICENSE). The eight files in `report_jobs/` come from the [Primitive Systems FastAPI example](https://github.com/primitivesystemsdev/examples/tree/e7022e4e3ef4ad685e4cecf460e90905d4d80e37/python/first_worker/app_jobs) and its [license](https://github.com/primitivesystemsdev/examples/blob/e7022e4e3ef4ad685e4cecf460e90905d4d80e37/python/LICENSE). The [source README](https://github.com/primitivesystemsdev/examples/blob/e7022e4e3ef4ad685e4cecf460e90905d4d80e37/README.md#license) lists the Python files covered by that notice.
