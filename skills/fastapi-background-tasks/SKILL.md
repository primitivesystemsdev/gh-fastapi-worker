---
name: fastapi-background-tasks
description: Decide whether to keep FastAPI BackgroundTasks for work after a response. Use when asked if BackgroundTasks survives a crash, restart or deploy, if 202 means work is saved, or how to recover a request after a lost reply.
license: MIT
---

# Keep BackgroundTasks or save the work

A 202 response tells the caller that FastAPI accepted the request. The process can still exit before it finishes the callback. Ask what the caller needs to survive a restart.

- Run quick work inline and return the result.
- Keep `BackgroundTasks` for short, best-effort callbacks.
- Keep an existing worker that meets the need.
- When loss matters, commit approved input to durable storage before sending 202. Let a separate worker pick it up. The SQLite example needs one machine with a persistent local disk and a calculation that can safely repeat.

Retries can repeat a charge or email. Protect each side effect separately.

## Recover a saved or uncertain request

Skip the trial for a real request. With permission, read the original ID through the app's authenticated GET. Match the owner, ID, revision and input hash. Investigate a missing or mismatched receipt. Never resubmit to recover.

## Show the difference locally

Run this optional experiment only with the user's authorization. It needs GitHub CLI on macOS or Linux and Python 3.11 through 3.14 with SQLite. The trusted `python3` on PATH must have FastAPI and Pydantic 2.

1. Check `gh extension list` with permission to contact GitHub. If another source uses the `fastapi-worker` name, leave it in place and stop.
2. Review the source and look up the commit for [v1.1.0](https://github.com/primitivesystemsdev/gh-fastapi-worker/tree/v1.1.0). Stop if the tag is unavailable.

   ```sh
   gh api repos/primitivesystemsdev/gh-fastapi-worker/git/ref/tags/v1.1.0 --jq .object.sha
   ```

3. Only if the extension is absent, get separate approval to install it.

   ```sh
   gh extension install primitivesystemsdev/gh-fastapi-worker --pin v1.1.0
   ```

4. Check `gh extension list` for `primitivesystemsdev/gh-fastapi-worker` at v1.1.0. If it shows a short ID, match the first eight characters from step 2. If the version is different or unclear, leave it in place and stop.
5. Run the comparison.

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
