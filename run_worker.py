"""Run approved jobs from one private queue, one at a time, in the foreground.

Covers current and future approved jobs for ALL owners in the named queue.
It never creates or approves work. Run only one worker per queue.
SIGINT or SIGTERM stops it after the current job is saved.
"""

import argparse
import os
import signal
import sqlite3
import stat
import sys
import time

from report_jobs.jobs import READONLY_ROLLBACK, Jobs, check_source

POLL_SECONDS = 1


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


def positive_integer(text):
    value = int(text)
    if value < 1:
        raise ValueError
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(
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
    args = parser.parse_args(argv)
    try:
        queue = Queue(args.database)
    except ValueError as error:
        parser.error(str(error))

    def request_stop(*_):
        queue.stopping = True

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)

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
