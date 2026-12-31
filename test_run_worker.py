"""Run the queue listener against disposable, local SQLite files."""

import hashlib
import json
import os
import signal
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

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

    def confirm(self, *args, data=json.dumps(BATCH).encode(), path=None, code=0):
        def snapshot():
            return {p.name: (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
                    for p in self.root.iterdir()}

        before = snapshot()
        result = subprocess.run(
            self.command(*(args or ("--confirm", "1:private-id")), path=path),
            cwd=self.root, input=data, capture_output=True, timeout=5,
        )
        self.assertEqual(snapshot(), before)
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertFalse(result.stdout if code else result.stderr)
        message = (result.stderr if code else result.stdout).decode().strip()
        self.assertTrue(message)
        for private in ("private-id", "SECRET", "Traceback", str(self.root), "Ready for approved"):
            self.assertNotIn(private, message)
        return message

    def test_finish_only_one_original_approval_and_replay(self):
        first = UUID(int=42)
        self.jobs.submit(first, "private-id", BATCH)
        self.jobs.submit(1, "private-id", BATCH)
        approval = {"owner": 1, "id": "private-id", "revision": self.jobs.revision, "batch": BATCH}
        data = json.dumps(approval).encode()
        self.assertEqual(self.confirm("--check-approved", data=data), "pending")
        done = subprocess.run(self.command("--finish-approved"), input=data,
                              capture_output=True, timeout=5)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, b"succeeded\n", b""))
        self.assertEqual(self.confirm(), "succeeded minimumInvoices=2")
        self.assertEqual(self.confirm("--finish-approved", data=data), "succeeded")
        other = json.dumps({**approval, "owner": str(first)}).encode()
        self.assertEqual(self.confirm("--check-approved", data=other), "pending")

    def test_finish_does_not_process_another_snapshot_restored_before_pickup(self):
        self.jobs.submit(1, "march", BATCH)
        backup = Jobs(self.root / "snapshot.sqlite")
        backup.init()
        saved = backup.submit(1, "march", {"payment": 125, "invoices": [125]})
        approval = {"owner": 1, "id": "march", "revision": self.jobs.revision, "batch": BATCH}
        # Simulate an in-place SQLite restore after the receipt lookup. The
        # filename, inode, owner, request ID and calculation revision all match.
        program = """
import sys
from run_worker import Jobs, Queue, main

lookup = Queue.receipt_row
def restore(self, *args):
    row = lookup(self, *args)
    Queue.receipt_row = lookup
    with Jobs(sys.argv[2]).connect("ro") as source, self.connect() as destination:
        source.backup(destination)
    return row
Queue.receipt_row = restore
main([sys.argv[1], "--finish-approved"])
"""
        result = subprocess.run(
            [sys.executable, "-EBS", "-c", program, str(self.path), str(backup.path)],
            cwd=ROOT, input=json.dumps(approval), text=True, capture_output=True, timeout=5,
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.jobs.read(1, "march"), saved)

    def test_reject_mismatched_or_ambiguous_approval_without_writing(self):
        self.jobs.submit(1, "private-id", BATCH)
        approval = {"owner": 1, "id": "private-id", "revision": self.jobs.revision, "batch": BATCH}
        for change in (
            {"owner": True}, {"owner": 2}, {"id": "SECRET"}, {"revision": "0" * 64},
            {"batch": {**BATCH, "invoices": [75, 50]}}, {"batch": {**BATCH, "payment": True}},
            {"other": "SECRET"},
        ):
            self.confirm("--finish-approved", data=json.dumps({**approval, **change}).encode(), code=1)
        data = json.dumps(approval).encode()
        self.confirm("--finish-approved", data=b'{"owner": 2,' + data[1:], code=1)
        self.confirm("--finish-approved", data=data + b" " * 131072, code=1)
        for args in (("--check-approved",), ("--confirm", "1:private-id"),
                     ("--max-jobs", "1"), ("--until-stopped",), ("--check-download", "SECRET")):
            self.confirm("--finish-approved", *args, data=data, code=2)
        self.assertEqual(self.confirm(), "pending")

    def test_confirm_before_and_after_one_named_pickup(self):
        owner = UUID(int=1)
        self.jobs.submit(owner, "private-id", BATCH)
        self.jobs.submit(1, "private-id", BATCH)
        self.assertEqual(self.confirm(), "pending")
        self.assertTrue(self.jobs.work_request(1, "private-id"))
        self.assertEqual(self.confirm(data=b'{"invoices":[50,75],"payment":125}\n'),
                         "succeeded minimumInvoices=2")
        self.assertEqual(self.confirm("--confirm", f"{owner}:private-id"), "pending")
        self.assertIn("No receipt", self.confirm("--confirm", "2:private-id", code=1))
        self.jobs.submit(1, "-next", {"invoices": [50], "payment": 125})
        self.assertTrue(self.jobs.work_request(1, "-next"))
        self.assertEqual(self.confirm("--confirm", "1:-next", data=b'{"payment":125,"invoices":[50]}'),
                         "succeeded minimumInvoices=null")

    def test_check_invoice_csv(self):
        path = self.root / "SECRET match.csv"
        args = ("--confirm", "1:private-id", "--check-csv", str(path))
        self.jobs.submit(1, "private-id", BATCH)
        self.assertIn("pending", self.confirm(*args, code=1))
        self.assertTrue(self.jobs.work_request(1, "private-id"))
        original = b"payment_cents,matched,minimum_invoices\r\n125,yes,2\r\n"
        path.write_bytes(original)
        self.assertEqual(self.confirm(*args), "CSV bytes match the saved invoice result.")
        self.assertIn("Different inputs", self.confirm(*args, data=b'{"payment":125,"invoices":[75,50]}', code=1))
        for wrong in (original.replace(b"125", b"126"), original.rstrip(), original + b" "):
            path.write_bytes(wrong)
            self.assertIn("Cannot verify", self.confirm(*args, code=1))
        self.confirm(*args, "--check-download", str(path), code=2)
        self.confirm(*args, "--check-csv", str(path), code=2)
        self.confirm("--max-jobs", "1", "--check-csv", str(path), code=2)
        self.jobs.submit(1, "none", {"payment": 125, "invoices": [50]})
        self.assertTrue(self.jobs.work_request(1, "none"))
        path.write_bytes(original.replace(b"yes,2", b"no,"))
        self.assertEqual(self.confirm("--confirm", "1:none", "--check-csv", str(path),
                                      data=b'{"payment":125,"invoices":[50]}'),
                         "CSV bytes match the saved invoice result.")

    def test_check_completed_json_download(self):
        key = "private-id"
        path = self.root / "SECRET receipt.json"
        args = ("--confirm", "1:" + key, "--check-download", str(path))
        pending = self.jobs.submit(1, key, BATCH)
        path.write_text(json.dumps(pending))
        self.assertIn("pending", self.confirm(*args, code=1))
        self.assertTrue(self.jobs.work_request(1, key))
        self.assertIn("Cannot verify", self.confirm(*args, code=1))
        saved = self.jobs.read(1, key)
        path.write_text(json.dumps(saved, indent=2, sort_keys=True))
        self.assertEqual(self.confirm(*args), "Download matches the saved receipt.")
        self.assertIn("Different inputs", self.confirm(*args, data=b'{"payment":126,"invoices":[50,75]}', code=1))
        for change in ({"id": "april"}, {"revision": "0" * 64}, {"inputSha256": "0" * 64},
                       {"result": {"minimumInvoices": 1}}, {"result": {"minimumInvoices": 2.0}},
                       {"extra": "SECRET"}):
            path.write_text(json.dumps({**saved, **change}))
            self.assertIn("Cannot verify", self.confirm(*args, code=1))
        for invalid in (b'{"id":"other",' + json.dumps(saved).encode()[1:], b"{" * 65537, b"\xff"):
            path.write_bytes(invalid)
            self.assertIn("Cannot verify", self.confirm(*args, code=1))
        path.unlink()
        self.assertIn("Cannot verify", self.confirm(*args, code=1))
        path.symlink_to(self.path)
        self.assertIn("Cannot verify", self.confirm(*args, code=1))

    def test_confirm_requires_original_inputs_and_revision(self):
        self.jobs.submit(1, "private-id", {"invoices": [60, 65], "payment": 125})
        self.assertTrue(self.jobs.work_request(1, "private-id"))
        self.assertIn("Different inputs", self.confirm(code=1))
        self.jobs.revision = "0" * 64
        self.jobs.submit(1, "old", BATCH)
        self.assertIn("revision", self.confirm("--confirm", "1:old", code=1))

    def test_confirm_rejects_ambiguous_or_invalid_input(self):
        self.jobs.submit(1, "private-id", BATCH)
        for data in (
            b"", b"SECRET", b"\xff", b"x" * 65537,
            b'{"payment":1,"payment":125,"invoices":[50,75]}',
            b'{"payment":125,"invoices":[50,75],"SECRET":1}',
            b'{"payment":true,"invoices":[50,75]}',
            b'{"payment":125,"invoices":[]}',
        ):
            with self.subTest(size=len(data)):
                self.assertIn("valid approved invoice", self.confirm(data=data, code=1))

    def test_confirm_rejects_bad_rows(self):
        self.jobs.submit(1, "private-id", BATCH)
        for result in (
            "SECRET", "null", '{"minimumInvoices":true}', '{"minimumInvoices":1.0}',
            '{"minimumInvoices":3}', '{"minimumInvoices":0}', '{"SECRET":2}',
            '{"minimumInvoices":2,"SECRET":1}', '{"minimumInvoices":1,"minimumInvoices":2}',
            b'{"minimumInvoices":2}',
        ):
            with self.jobs.connect() as db, db:
                db.execute("UPDATE app_jobs SET result=?", (result,))
            self.confirm(code=1)
        with self.jobs.connect() as db, db:
            db.execute("ALTER TABLE app_jobs RENAME TO original")
            db.execute("CREATE TABLE app_jobs AS SELECT * FROM original UNION ALL SELECT * FROM original")
            db.execute("UPDATE app_jobs SET result=NULL")
        self.assertIn("one saved receipt", self.confirm(code=1))

    def test_confirm_never_falls_through_to_work(self):
        self.jobs.submit(1, "private-id", BATCH)
        flag = ("--confirm", "1:private-id")
        for args in (
            ("--confirm",), ("--confirm", ""), ("--conf", "1:private-id"),
            (*flag, "--until-stopped"), ("--max-jobs", "1", *flag),
            (*flag, "--max-jobs", "1"), (*flag, *flag), (*flag, "SECRET"),
            ("--max-jobs", "1", "--check-download", "SECRET"), (*flag, "--check-download"),
            (*flag, "--check-download", "a", "--check-download", "b"),
            ("--confirm", "0:private-id"), ("--confirm", f"{2**63}:private-id"),
            ("--confirm", "1:invalid/SECRET"), ("--confirm", "1:" + "a" * 65),
        ):
            with self.subTest(args=args):
                self.confirm(*args, code=2)

    @unittest.skipUnless(hasattr(os, "openpty"), "Requires a terminal")
    def test_confirm_never_waits_for_terminal_input(self):
        master, slave = os.openpty()
        try:
            result = subprocess.run(self.command("--confirm", "1:private-id"), stdin=slave,
                                    cwd=self.root, capture_output=True, timeout=5)
        finally:
            os.close(slave)
            os.close(master)
        self.assertEqual(result.returncode, 1)
        self.assertIn(b"Pipe", result.stderr)

    def test_confirm_requires_existing_private_rollback_queue(self):
        self.jobs.submit(1, "private-id", BATCH)
        self.confirm(path=self.root / "missing", code=1)
        link = self.root / "link"
        link.symlink_to(self.path)
        self.confirm(path=link, code=1)
        self.path.chmod(0o640)
        self.confirm(code=1)
        self.path.chmod(0o600)
        with self.jobs.connect() as db:
            self.assertEqual(db.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
        self.assertIn("rollback journal", self.confirm(code=1))

    def test_confirm_does_not_load_the_calculation(self):
        # The receipt's file has the expected digest but cannot be imported.
        app = self.root / "copy"
        shutil.copytree(ROOT / "report_jobs", app / "report_jobs")
        shutil.copy2(ROOT / "run_worker.py", app)
        source = b"raise RuntimeError('SECRET')\n"
        (app / "report_jobs" / "calculation.py").write_bytes(source)
        self.jobs.revision = hashlib.sha256(source).hexdigest()
        self.jobs.submit(1, "private-id", BATCH)
        result = subprocess.run(
            [sys.executable, "-EBS", "run_worker.py", str(self.path), "--confirm", "1:private-id"],
            cwd=app, input=json.dumps(BATCH), text=True, capture_output=True, timeout=5,
        )
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "pending\n", ""))

        # The selective worker only understands the bundled invoice contract.
        approval = {"owner": 1, "id": "private-id", "revision": self.jobs.revision, "batch": BATCH}
        result = subprocess.run(
            [sys.executable, "-EBS", "run_worker.py", str(self.path), "--finish-approved"],
            cwd=app, input=json.dumps(approval), text=True, capture_output=True, timeout=5,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("bundled invoice", result.stderr)
        self.assertEqual(self.jobs.read(1, "private-id")["state"], "pending")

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
