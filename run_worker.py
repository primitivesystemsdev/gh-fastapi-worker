"""Check one invoice receipt or run approved jobs from a private queue.

--confirm reads one saved receipt. Supply the original approved JSON on stdin.
Add --check-download FILE for completed GET JSON or --check-csv FILE for invoice CSV.
--check-approved reads one trusted approval snapshot from stdin without doing work.
--finish-approved takes the same snapshot and runs only that pending invoice report.
--max-jobs and --until-stopped take approved jobs for ALL owners.
No mode creates or approves work. Run only one worker per queue.
SIGINT or SIGTERM stops it after the current job is saved.
"""

import argparse
import hashlib
import json
import os
import re
import signal
import sqlite3
import stat
import sys
import time
from uuid import UUID

from report_jobs.jobs import MODEL, READONLY_ROLLBACK, Jobs, check_source, encode, owner_key

POLL_SECONDS = 1
INVOICE_REVISION = "c30f883cd0d825adebbfa73f635be3e89ac3d5fa3bfb42c727e70d6f8bd30407"


class QueueError(Exception):
    """A queue problem whose message is safe to show."""


def private_file(path):
    try:
        found = os.lstat(path)
    except OSError:
        raise QueueError(
            "Cannot find the queue. Check the app's original absolute path and "
            "permissions. Do not run init to recover existing jobs."
        ) from None
    if not stat.S_ISREG(found.st_mode):
        raise QueueError("Use the original regular queue file. Links and directories are unsupported.")
    if os.name == "posix" and found.st_mode & 0o077:
        raise QueueError(
            "Other users have permissions on the queue file. Review who needs "
            "access, then restrict it to its owner (mode 600)."
        )
    return found


class Queue(Jobs):
    """Jobs pinned to one existing file, checked before every connection.

    This catches a switched path. It is not atomic against a malicious replacement.
    """

    def __init__(self, path):
        super().__init__(path)
        self.stopping = False

    def __enter__(self):
        expected = private_file(self.path)
        try:
            # An open handle keeps the file's identity from being reused.
            self._pin = open(self.path, "rb")
        except OSError:
            raise QueueError("Cannot open the queue. Check its permissions.") from None
        if not os.path.samestat(expected, os.fstat(self._pin.fileno())):
            self._pin.close()
            raise QueueError("The queue changed while opening it. Check the original path.")
        return self

    def __exit__(self, *_):
        self._pin.close()

    def check_path(self):
        if not os.path.samestat(private_file(self.path), os.fstat(self._pin.fileno())):
            raise QueueError(
                "The queue file was replaced. Restore the original and check its "
                "saved receipts before restarting."
            )

    def connect(self, mode="rw"):
        self.check_path()
        return super().connect(mode)

    def _run(self, job):
        # A lookup can block on SQLite. Honor a stop before dispatching the row.
        self.check_path()
        if self.stopping:
            return False
        return super()._run(job)

    def check_schema(self):
        """Read without taking a job, rolling back an interrupted write if needed."""
        self._fetch_one(
            "SELECT owner, request_id, revision, payload, result FROM app_jobs LIMIT 0", ()
        )

    def other_revision_pending(self):
        try:
            return self.has_other_pending()
        except sqlite3.OperationalError as error:
            if getattr(error, "sqlite_errorcode", None) != READONLY_ROLLBACK:
                raise
        self.check_schema()
        return self.has_other_pending()

    def receipt_row(self, identity, key):
        """Read one row without Jobs.read's write retry for journal recovery."""
        # WAL readers may create side files. This example uses rollback journals.
        self._pin.seek(18)
        if self._pin.read(2) != b"\x01\x01":
            raise QueueError("Use the original SQLite queue in rollback journal mode.")
        with self.connect("ro") as db:
            # Bound malformed rows before SQLite returns them to Python.
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 2 * 65536 + 1024)
            rows = db.execute("""
                SELECT owner, request_id, revision, payload, result FROM app_jobs
                WHERE owner=? AND request_id=? LIMIT 2
            """, (identity, key)).fetchall()
        self.check_path()
        if not rows:
            raise QueueError("No receipt for this owner and ID. Check the original queue.")
        if len(rows) != 1 or rows[0][:2] != (identity, key):
            raise QueueError("Cannot identify one saved receipt. Check the original queue.")
        return rows[0][2:]


def receipt_key(text):
    owner, _, key = text.partition(":")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", key):
        raise ValueError
    if re.fullmatch(r"[1-9][0-9]{0,18}", owner):
        return owner_key(int(owner)), key
    value = UUID(owner)
    if str(value) != owner.lower():
        raise ValueError
    return owner_key(value), key


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError
    return fields


def read_json(limit):
    if sys.stdin is None or sys.stdin.isatty():
        raise QueueError("Pipe the original approved invoice JSON on standard input.")
    raw = sys.stdin.buffer.read(limit + 1)
    if len(raw) > limit:
        raise ValueError
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields)


def invoice_batch(batch):
    # Match the bundled FastAPI Batch without importing the app or its dependencies.
    if type(batch) is not dict or set(batch) != {"payment", "invoices"}:
        raise ValueError
    invoices = batch["invoices"]
    if type(invoices) is not list or not 1 <= len(invoices) <= 100:
        raise ValueError
    if any(type(n) is not int or not 1 <= n <= 250_000 for n in [batch["payment"], *invoices]):
        raise ValueError
    return encode(batch), len(invoices)


def check_download(path, expected):
    """Compare exact invoice CSV bytes or the decoded JSON receipt."""
    try:
        with open(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as file:
            if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
                raise ValueError
            data = file.read(65537)
        if isinstance(expected, bytes):
            if data != expected:
                raise ValueError
            return
        if len(data) > 65536:
            raise ValueError
        receipt = json.loads(data.decode("utf-8"), object_pairs_hook=unique_fields)
        if encode(receipt) != encode(expected):
            raise ValueError
    except (OSError, ValueError, RecursionError):
        raise QueueError(
            "Cannot verify this download. Keep the file and check the original report with GET."
        ) from None


def invoice_answer(result, count):
    # Show only the bundled calculation's canonical, bounded answer.
    if type(result) is not str or len(result) > 65536:
        raise ValueError
    answer = json.loads(result)
    if encode(answer) != result or set(answer) != {"minimumInvoices"}:
        raise ValueError
    minimum = answer["minimumInvoices"]
    if minimum is not None and (type(minimum) is not int or not 1 <= minimum <= count):
        raise ValueError
    return answer


def approved_report(queue, *, finish):
    """Use the FastAPI starter's original server-side invoice approval."""
    if queue.revision != INVOICE_REVISION:
        raise QueueError("These modes require the bundled invoice calculation.")
    snapshot = read_json(128 * 1024)
    if type(snapshot) is not dict or set(snapshot) != {"owner", "id", "revision", "batch"}:
        raise ValueError
    owner = snapshot["owner"]
    if type(owner) is str:
        owner = UUID(owner)
        if str(owner) != snapshot["owner"]:
            raise ValueError
    identity, key = owner_key(owner), snapshot["id"]
    if type(key) is not str or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", key):
        raise ValueError
    expected, count = invoice_batch(snapshot["batch"])

    def matched_result():
        revision, payload, result = queue.receipt_row(identity, key)
        if revision != snapshot["revision"] or revision != queue.revision or payload != expected:
            raise QueueError("Receipt mismatch. Check the original approval, queue and worker.")
        return result

    with queue:
        result = matched_result()
        if result is None:
            if not finish:
                return "pending"
            if not queue.work_approved(owner, key, snapshot["revision"], snapshot["batch"]):
                raise QueueError("No pickup. Check the original receipt before continuing.")
            result = matched_result()
        invoice_answer(result, count)
        return "succeeded"


def confirm(queue, identity, key, download=None, csv=None):
    try:
        batch = read_json(65536)
        expected, count = invoice_batch(batch)
    except (OSError, ValueError, RecursionError):
        raise QueueError("Supply one valid approved invoice batch up to 64 KiB.") from None
    with queue:
        revision, payload, result = queue.receipt_row(identity, key)
    if revision != queue.revision or revision != hashlib.sha256(MODEL.read_bytes()).hexdigest():
        raise QueueError("Different calculation revision. Restore the original reviewed files.")
    if payload != expected:
        raise QueueError("Different inputs. Check the original approval and queue.")
    if result is None:
        if download is not None or csv is not None:
            raise QueueError("Still pending. Check the original report again after the worker finishes.")
        return "pending"
    answer = invoice_answer(result, count)
    minimum = answer["minimumInvoices"]
    if csv is not None:
        if revision != INVOICE_REVISION:
            raise QueueError("CSV checks require the bundled invoice calculation.")
        match = "no," if minimum is None else f"yes,{minimum}"
        check_download(csv, (
            f"payment_cents,matched,minimum_invoices\r\n{batch['payment']},{match}\r\n"
        ).encode("ascii"))
        return "CSV bytes match the saved invoice result."
    if download is not None:
        check_download(download, {
            "id": key, "revision": revision, "state": "succeeded", "result": answer,
            "inputSha256": hashlib.sha256(payload.encode()).hexdigest(),
        })
        return "Download matches the saved receipt."
    return f"succeeded minimumInvoices={json.dumps(minimum)}"


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse can echo private arguments, including malformed IDs.
        super().error("Check the absolute queue path and choose one mode. See --help.")


def positive_integer(text):
    value = int(text)
    if value < 1:
        raise ValueError
    return value


def main(argv=None):
    parser = Parser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    parser.add_argument(
        "database", help="absolute path of the existing private queue used by the app"
    )
    extent = parser.add_mutually_exclusive_group(required=True)
    extent.add_argument(
        "--max-jobs", type=positive_integer, metavar="N",
        help="exit after completing N jobs in total, waiting for new ones if needed",
    )
    extent.add_argument(
        "--until-stopped", action="store_true",
        help="keep taking approved jobs until SIGINT, SIGTERM or an error",
    )
    extent.add_argument(
        "--confirm", action="append", type=receipt_key, metavar="OWNER:ID",
        help="read one invoice receipt using a positive integer or UUID owner and report ID",
    )
    extent.add_argument(
        "--check-approved", action="store_true",
        help="read the receipt matching an owner, id, revision and batch from stdin",
    )
    extent.add_argument(
        "--finish-approved", action="store_true",
        help="run only the pending invoice report matching that original approval",
    )
    files = parser.add_mutually_exclusive_group()
    files.add_argument(
        "--check-download", action="append", metavar="FILE",
        help="with --confirm only, check a completed GET receipt saved as JSON",
    )
    files.add_argument(
        "--check-csv", action="append", metavar="FILE",
        help="with --confirm only, check exact bytes of a completed invoice CSV",
    )
    args = parser.parse_args(argv)
    selected = args.check_download or args.check_csv
    if selected and (not args.confirm or len(selected) != 1):
        parser.error("Choose one file to check with --confirm.")
    try:
        queue = Queue(args.database)
    except ValueError as error:
        parser.error(str(error))

    if args.confirm is not None:
        if len(args.confirm) != 1:
            parser.error("Expected one receipt.")
        try:
            download = args.check_download[0] if args.check_download else None
            csv = args.check_csv[0] if args.check_csv else None
            print(confirm(queue, *args.confirm[0], download=download, csv=csv))
        except QueueError as error:
            sys.exit(str(error))
        except (OSError, sqlite3.Error, ValueError, RecursionError):
            sys.exit("Cannot confirm the receipt. Check the original queue and saved result.")
        return

    def request_stop(*_):
        queue.stopping = True

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)

    if args.check_approved or args.finish_approved:
        try:
            print(approved_report(queue, finish=args.finish_approved))
        except QueueError as error:
            sys.exit(str(error))
        except Exception:
            # Keep private approval fields and calculation errors out of terminal output.
            sys.exit("Cannot confirm this report. Check the original approval and receipt.")
        return

    completed = 0
    try:
        with queue:
            queue.check_schema()
            check_source()
            print("Ready for approved jobs.", flush=True)
            while not queue.stopping and completed != args.max_jobs:
                if queue.work_one():
                    queue.check_path()
                    completed += 1
                elif queue.stopping:
                    break
                elif queue.other_revision_pending():
                    raise QueueError(
                        "Approved work is pending under another calculation revision. "
                        "Run it from the original reviewed release with the exact bytes "
                        "of calculation.py. Do not run init, edit the queue or approve "
                        "the work again."
                    )
                else:
                    time.sleep(POLL_SECONDS)
    except QueueError as error:
        problem = str(error)
    except sqlite3.Error:
        problem = (
            "Cannot read or update the queue. Check the original path, permissions, "
            "disk and saved receipts before restarting. Do not run init to recover "
            "existing jobs."
        )
    except Exception:
        # Calculation errors can contain input values, so never show them.
        problem = (
            "The calculation, its source check or the save failed. Compare "
            "calculation.py with the reviewed release and check the original receipt "
            "before restarting. Do not approve the work again."
        )
    else:
        print(f"Stopped. {completed} job{'' if completed == 1 else 's'} completed.", flush=True)
        return
    sys.exit(f"Stopped on an error. {completed} job{'' if completed == 1 else 's'} completed. {problem}")


if __name__ == "__main__":
    main()
