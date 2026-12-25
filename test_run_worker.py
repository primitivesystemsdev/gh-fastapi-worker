"""Run the queue listener against disposable, local SQLite files."""

import os
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from report_jobs.jobs import Jobs

ROOT = Path(__file__).resolve().parent
BATCH = {"payment": 125, "invoices": [50, 75]}


class WorkerTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.path = self.root / "private queue.sqlite"
        self.jobs = Jobs(self.path)
        self.jobs.init()

    def command(self, *args, path=None):
        return [sys.executable, "-EBS", str(ROOT / "run_worker.py"),
                str(path or self.path), *args]

    def run_once(self, *args, path=None):
        return subprocess.run(self.command(*args, path=path), cwd=self.root,
                              text=True, capture_output=True, timeout=15)

    def start(self, *args):
        log = self.root / "log"
        with log.open("w") as target:
            child = subprocess.Popen(self.command(*args), cwd=self.root,
                                     stdout=target, stderr=target)
        self.addCleanup(self.stop, child)
        end = time.monotonic() + 10
        while child.poll() is None and time.monotonic() < end:
            if "Ready for approved jobs." in log.read_text():
                return child
            time.sleep(0.02)
        self.fail(log.read_text() or "Worker did not become ready")

    @staticmethod
    def stop(child):
        if child.poll() is None:
            child.kill()
        child.wait(timeout=5)

    def test_idle_then_two_owners_and_a_limit(self):
        child = self.start("--max-jobs", "2")
        self.jobs.submit(1, "same-id", BATCH)
        self.jobs.submit(2, "same-id", {"payment": 125, "invoices": [125]})
        self.jobs.submit(1, "next", BATCH)
        self.assertEqual(child.wait(timeout=12), 0)
        self.assertEqual(self.jobs.read(1, "same-id")["result"], {"minimumInvoices": 2})
        self.assertEqual(self.jobs.read(2, "same-id")["result"], {"minimumInvoices": 1})
        self.assertEqual(self.jobs.read(1, "next")["state"], "pending")
        self.assertNotIn("same-id", (self.root / "log").read_text())

    def test_no_implicit_scope_or_setup(self):
        self.jobs.submit(1, "old", BATCH)
        for args in ((), ("--max-jobs", "0"), ("--max-jobs", "-1"),
                     ("--max-jobs", "1", "--until-stopped")):
            with self.subTest(args=args):
                self.assertEqual(self.run_once(*args).returncode, 2)
        self.assertEqual(self.jobs.read(1, "old")["state"], "pending")
        missing = self.root / "missing.sqlite"
        result = self.run_once("--max-jobs", "1", path=missing)
        self.assertEqual(result.returncode, 1)
        self.assertFalse(missing.exists())

    def test_error_leaves_requested_work_intact(self):
        self.jobs.submit(1, "sensitive-id", {"bad-payload": True})
        self.jobs.submit(1, "next", BATCH)
        result = self.run_once("--until-stopped")
        self.assertEqual(result.returncode, 1)
        for private in ("sensitive-id", "bad-payload", "Traceback", str(self.root)):
            self.assertNotIn(private, result.stdout + result.stderr)
        self.assertEqual(self.jobs.read(1, "sensitive-id")["state"], "pending")
        self.assertEqual(self.jobs.read(1, "next")["state"], "pending")

    def test_foreign_revision_requires_operator(self):
        self.jobs.revision = "0" * 64
        self.jobs.submit(1, "earlier", BATCH)
        result = self.run_once("--until-stopped")
        self.assertEqual(result.returncode, 1)
        self.assertIn("revision", result.stderr.lower())
        self.assertEqual(self.jobs.read(1, "earlier")["state"], "pending")

    @unittest.skipUnless(os.name == "posix", "Unix file permissions and signals")
    def test_queue_replaced_while_idle(self):
        child = self.start("--until-stopped")
        # Swap the path atomically, so there is never a missing-file window.
        other = Jobs(self.root / "other.sqlite")
        other.init()
        other.submit(1, "next", BATCH)
        os.replace(other.path, self.path)
        self.assertEqual(child.wait(timeout=10), 1)
        self.assertIn("replaced", (self.root / "log").read_text())
        self.assertEqual(self.jobs.read(1, "next")["state"], "pending")

    @unittest.skipUnless(os.name == "posix", "Unix file permissions")
    def test_no_shared_file_or_symlink(self):
        self.jobs.submit(1, "private", BATCH)
        link = self.root / "link"
        link.symlink_to(self.path)
        self.assertEqual(self.run_once("--max-jobs", "1", path=link).returncode, 1)
        self.path.chmod(0o640)
        self.assertEqual(self.run_once("--max-jobs", "1").returncode, 1)
        self.assertEqual(self.jobs.read(1, "private")["state"], "pending")

    @unittest.skipUnless(os.name == "posix", "Unix signal delivery")
    def test_term_during_calculation_finishes_only_that_job(self):
        # In a separate interpreter, signal during the first actual calculation.
        self.jobs.submit(1, "active", BATCH)
        self.jobs.submit(1, "next", BATCH)
        program = """
import os, signal, sys
import run_worker
from report_jobs import calculation

original = calculation.calculate
def finish(batch):
    os.kill(os.getpid(), signal.SIGTERM)
    return original(batch)
calculation.calculate = finish
run_worker.main([sys.argv[1], "--until-stopped"])
"""
        result = subprocess.run(
            [sys.executable, "-EBS", "-c", program, str(self.path)], cwd=ROOT,
            text=True, capture_output=True, timeout=12,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.jobs.read(1, "active")["state"], "succeeded")
        self.assertEqual(self.jobs.read(1, "next")["state"], "pending")

    @unittest.skipUnless(os.name == "posix", "Unix signal delivery")
    def test_stop_during_lookup_leaves_the_job_pending(self):
        self.jobs.submit(1, "waiting", BATCH)
        # Signal just as SQLite returns a candidate, before dispatching it.
        program = """
import os, signal, sys
import run_worker

lookup = run_worker.Queue._fetch_one
def interrupted(self, sql, params):
    row = lookup(self, sql, params)
    if row and params:
        os.kill(os.getpid(), signal.SIGTERM)
    return row
run_worker.Queue._fetch_one = interrupted
run_worker.main([sys.argv[1], "--until-stopped"])
"""
        result = subprocess.run(
            [sys.executable, "-EBS", "-c", program, str(self.path)], cwd=ROOT,
            text=True, capture_output=True, timeout=12,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.jobs.read(1, "waiting")["state"], "pending")

    @unittest.skipUnless(os.name == "posix", "Unix signal delivery")
    def test_idle_interrupt_leaves_the_queue_untouched(self):
        before = self.path.read_bytes()
        child = self.start("--until-stopped")
        child.send_signal(signal.SIGINT)
        self.assertEqual(child.wait(timeout=8), 0)
        self.assertEqual(self.path.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
