"""Run offline against a synthetic existing app, without a listening socket."""

import asyncio
import hashlib
import json
import shutil
import sqlite3
import subprocess
import sys
import unittest
from contextlib import contextmanager
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from unittest.mock import MagicMock, call, patch
from uuid import UUID

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel, ConfigDict, Field

from .jobs import Jobs, encode
from .routes import reports


class ReportsTest(unittest.IsolatedAsyncioTestCase):
    def test_replacement_keeps_old_work_pending(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "private jobs.sqlite"
            jobs = Jobs(path)
            with patch.object(jobs, "connect", wraps=jobs.connect) as connect:
                with self.assertRaises(sqlite3.OperationalError):
                    jobs.work_one()
                connect.assert_called_once_with("ro")
            self.assertFalse(path.exists())
            jobs.init()
            with self.assertRaises(FileExistsError):
                jobs.init()
            pending = jobs.submit(1, "old", {"invoices": [50], "payment": 100})
            package = Path(tmp) / "changed"
            package.mkdir()
            for name in ("__init__.py", "__main__.py", "jobs.py"):
                shutil.copyfile(Path(__file__).with_name(name), package / name)
            (package / "calculation.py").write_text('raise AssertionError("wrong version")')
            blocked = subprocess.run(
                [sys.executable, "-EBS", "-m", "changed", "work", str(path)],
                cwd=tmp, capture_output=True, text=True, timeout=15,
            )
            self.assertEqual(blocked.returncode, 1)
            self.assertIn("another calculation revision", blocked.stderr)
            with patch.object(jobs, "connect", wraps=jobs.connect) as connect:
                self.assertEqual(jobs.read(1, "old"), pending)
                connect.assert_called_once_with("ro")

            # Simulate SQLite needing to recover a journal on the first read.
            error = sqlite3.OperationalError("rollback required")
            error.sqlite_errorcode = 776  # SQLITE_READONLY_ROLLBACK
            blocked = MagicMock()
            blocked.__enter__.return_value.execute.side_effect = error
            original = jobs.connect

            def interrupted(mode="rw"):
                return blocked if mode == "ro" else original(mode)

            with patch.object(jobs, "connect", side_effect=interrupted) as connect:
                self.assertEqual(jobs.read(1, "old"), pending)
                self.assertEqual(connect.call_args_list, [call("ro"), call("rw")])
                connect.reset_mock()
                self.assertTrue(jobs.work_one())
                self.assertEqual(connect.call_args_list[:2], [call("ro"), call("rw")])
            self.assertEqual(jobs.read(1, "old")["result"], {"minimumInvoices": None})

    def test_line_ending_upgrade_reports_stranded_work(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "private.sqlite"
            source = Path(__file__).with_name("calculation.py").read_bytes()
            upgraded = source.replace(b"\n", b"\r\n")
            for release, code in (("original", source), ("upgraded", upgraded)):
                package = Path(tmp) / release
                package.mkdir()
                for name in ("__init__.py", "__main__.py", "jobs.py"):
                    shutil.copyfile(Path(__file__).with_name(name), package / name)
                (package / "calculation.py").write_bytes(code)

            def work(release):
                done = subprocess.run(
                    [sys.executable, "-EBS", "-m", release, "work", str(path)],
                    cwd=tmp, capture_output=True, text=True, timeout=15,
                )
                return done.returncode, done.stdout, done.stderr

            empty = (0, "No pending jobs for this calculation revision.\n", "")
            saved = (0, "Saved a result.\n", "")
            jobs = Jobs(path)
            jobs.init()
            self.assertEqual(work("upgraded"), empty)

            batch = {"invoices": [50, 75], "payment": 125}
            jobs.submit(1, "secret-march", batch)
            jobs.submit(2, "secret-april", batch)
            before = path.read_bytes()
            blocked = work("upgraded")
            code, stdout, stderr = blocked
            self.assertEqual((code, stdout), (1, ""))
            self.assertIn("another calculation revision", stderr)
            new_revision = hashlib.sha256(upgraded).hexdigest()
            for private in (tmp, path.name, "secret-", "invoices", "int:",
                            jobs.revision, new_revision, "Traceback"):
                self.assertNotIn(private, stderr)
            self.assertNotRegex(stderr, r"\d")
            self.assertEqual(path.read_bytes(), before)

            # Current work still runs first. The older work is then reported again.
            with patch.object(jobs, "revision", new_revision):
                jobs.submit(3, "current", batch)
            self.assertEqual(work("upgraded"), saved)
            self.assertEqual(work("upgraded"), blocked)

            self.assertEqual(work("original"), saved)
            self.assertEqual(work("original"), saved)
            for release in ("original", "upgraded"):
                self.assertEqual(work(release), empty)
            for owner, key in ((1, "secret-march"), (2, "secret-april"), (3, "current")):
                self.assertEqual(jobs.read(owner, key)["result"], {"minimumInvoices": 2})

    def test_other_pending_check_is_read_only_during_a_write(self):
        with TemporaryDirectory() as tmp:
            jobs = Jobs(Path(tmp) / "jobs.sqlite")
            jobs.init()
            jobs.submit(1, "march", {"invoices": [125], "payment": 125})
            # A current job that arrives after pickup is not stranded.
            self.assertFalse(jobs.has_other_pending())
            with patch.object(jobs, "revision", "different"), jobs.connect() as writer:
                writer.execute("BEGIN IMMEDIATE")
                writer.execute("UPDATE app_jobs SET result='{}'")
                with patch.object(jobs, "connect", wraps=jobs.connect) as connect:
                    self.assertTrue(jobs.has_other_pending())
                    connect.assert_called_once_with("ro")
                writer.commit()
                self.assertFalse(jobs.has_other_pending())

    def test_pickup_by_owner_and_request_preserves_fifo(self):
        with TemporaryDirectory() as tmp:
            jobs = Jobs(Path(tmp) / "jobs.sqlite")
            jobs.init()
            batch = {"invoices": [50, 75], "payment": 125}
            other = UUID(int=1)
            first = jobs.submit(other, "march", batch)
            second = jobs.submit(1, "april", batch)
            jobs.submit(1, "march", batch)

            with self.assertRaises(ValueError):
                jobs.work_request(True, "march")
            self.assertFalse(jobs.work_request(1, "missing"))
            with patch.object(jobs, "revision", "different"):
                self.assertFalse(jobs.work_request(1, "march"))
            self.assertTrue(jobs.work_request(1, "march"))
            self.assertEqual(jobs.read(1, "march")["result"], {"minimumInvoices": 2})
            self.assertFalse(jobs.work_request(1, "march"))
            self.assertEqual(jobs.read(other, "march"), first)
            self.assertEqual(jobs.read(1, "april"), second)

            self.assertTrue(jobs.work_one())
            self.assertEqual(jobs.read(other, "march")["state"], "succeeded")
            self.assertEqual(jobs.read(1, "april"), second)

    async def test_custom_report(self):
        class Sales(BaseModel):
            model_config = ConfigDict(strict=True, extra="forbid")
            amounts: list[int] = Field(min_length=1, max_length=100)

        with TemporaryDirectory() as tmp:
            # Adapt a private copy, leaving the invoice calculation intact.
            package = Path(mkdtemp(prefix="_sales_", dir=tmp))
            for name in ("__init__.py", "__main__.py", "jobs.py", "routes.py"):
                shutil.copyfile(Path(__file__).with_name(name), package / name)
            (Path(tmp) / "sales.py").write_text("def total(amounts): return sum(amounts)\n")
            (package / "calculation.py").write_text(
                'from sales import total\n'
                'def calculate(batch): return {"total": total(batch["amounts"])}\n'
            )
            with patch.dict(sys.modules), patch.object(sys, "path", [tmp, *sys.path]):
                sales = import_module(f"{package.name}.routes")

            path = Path(tmp) / "sales.sqlite"
            jobs = sales.Jobs(path)
            jobs.init()
            data = {"amounts": [17, 23]}
            approval = (7, "may", jobs.revision, data)
            grants = [approval, (8, "may", jobs.revision, data)]

            def approved(owner, key, revision, batch):
                allowed = (owner, key, revision, batch) in grants
                batch["amounts"].append(999)  # Cannot change the approved snapshot.
                return allowed

            def client(owner=7):
                app = FastAPI()
                app.include_router(sales.reports(path, lambda: owner, approved, batch_model=Sales))
                return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")

            url = "/reports/may"
            async with client(8) as api:
                self.assertEqual((await api.post(url, json=data)).status_code, 202)
                earlier = (await api.get(url)).json()
            async with client() as api:
                self.assertEqual((await api.get(url)).status_code, 404)
                for invalid in (["17", 23], [10**700] * 100):  # Wrong type, then >64 KiB.
                    rejected = await api.post(url, json={"amounts": invalid})
                    self.assertEqual(rejected.status_code, 422)
                self.assertEqual((await api.post(url, json=data)).status_code, 202)
            grants.clear()
            # Recover from the original approval, without using the POST response.
            async with client() as api:
                pending = (await api.get(url)).json()
                self.assertEqual(pending["state"], "pending")
                self.assertEqual(pending["revision"], approval[2])
                self.assertEqual(pending, earlier)  # Only the signed-in owner differs.
                digest = hashlib.sha256(encode(data).encode()).hexdigest()
                self.assertEqual(pending["inputSha256"], digest)

            with patch.object(jobs, "_run") as run:
                for mismatch in (
                    (9, "may", jobs.revision, data),
                    (7, "june", jobs.revision, data),
                    (7, "may", "0" * 64, data),
                    (7, "may", jobs.revision, {"amounts": [23, 17]}),
                ):
                    with self.assertRaises(sales.Conflict):
                        jobs.work_approved(*mismatch)
                with patch.object(jobs, "revision", "different"):
                    with self.assertRaises(sales.Conflict):
                        jobs.work_approved(*approval)
                    with self.assertRaises(sales.Conflict):
                        jobs.work_approved(7, "may", jobs.revision, data)
                run.assert_not_called()

            worker = (
                "import json, sys\n"
                "from importlib import import_module\n"
                "jobs = import_module(sys.argv[1] + '.jobs').Jobs(sys.argv[2])\n"
                "print(jobs.work_approved(*json.load(sys.stdin)))\n"
            )
            done = await asyncio.to_thread(
                subprocess.run,
                [sys.executable, "-EsB", "-c", worker, package.name, str(path)],
                cwd=tmp, input=json.dumps(approval), capture_output=True, text=True,
                check=True, timeout=15,
            )
            self.assertEqual(done.stdout, "True\n")
            with patch.object(jobs, "_run") as run:
                self.assertFalse(jobs.work_approved(*approval))
                run.assert_not_called()
            async with client(8) as api:
                self.assertEqual((await api.get(url)).json(), earlier)
            async with client() as api:
                self.assertEqual((await api.post(url, json=data)).status_code, 403)
                saved = (await api.get(url)).json()
                self.assertEqual(saved, {**pending, "state": "succeeded", "result": {"total": 40}})

            # Ordinary FIFO pickup can still finish the older request.
            await asyncio.to_thread(
                subprocess.run,
                [sys.executable, "-EsB", "-m", package.name, "work", str(path)],
                cwd=tmp, check=True, timeout=15,
            )
            self.assertEqual(jobs.read(8, "may")["state"], "succeeded")

    async def test_handoff(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "jobs.sqlite"
            jobs = Jobs(path)
            jobs.init()
            first = {"invoices": [50, 75], "payment": 125}
            second = {"invoices": [75, 125], "payment": 125}
            allowed = []

            def client(user):
                app = FastAPI()

                def approved(owner, key, version, batch):
                    return (owner, key, version, batch) in allowed

                app.include_router(reports(path, lambda: user, approved), prefix="/api")
                operations = app.openapi()["paths"]["/api/reports/{key}"]
                self.assertIn("404", operations["get"]["responses"])
                post = operations["post"]["responses"]
                self.assertLessEqual({"200", "202", "403", "409"}, post.keys())
                self.assertTrue(post["202"]["content"]["application/json"]["schema"])
                return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")

            url = "/api/reports/march"
            async with client(1) as api:
                self.assertEqual((await api.post(url, json=first)).status_code, 403)
                self.assertEqual((await api.get(url)).status_code, 404)
                allowed.append((1, "march", jobs.revision, first))
                # Simulate the queue going offline just after the write commits.
                connect = Jobs.connect
                offline = path.with_suffix(".offline")

                @contextmanager
                def disconnect_after_write(queue, mode="rw"):
                    with connect(queue, mode) as db:
                        yield db
                    if mode == "rw":
                        path.rename(offline)

                with patch.object(Jobs, "connect", disconnect_after_write):
                    accepted = await api.post(url, json=first)
                offline.rename(path)
                self.assertEqual(accepted.status_code, 202)
                self.assertEqual(accepted.headers["location"], "./march")
                self.assertEqual(accepted.json(), {
                    "id": "march", "revision": jobs.revision, "state": "pending",
                    "inputSha256": hashlib.sha256(encode(first).encode()).hexdigest(),
                })
                self.assertEqual((await api.post(url, json=first)).json(), accepted.json())
                self.assertEqual((await api.post(url, json=second)).status_code, 403)
                allowed.append((1, "march", jobs.revision, second))
                self.assertEqual((await api.post(url, json=second)).status_code, 409)
                self.assertEqual((await api.post(url, json={**first, "owner": 2})).status_code, 422)
            other = UUID(int=1)
            for invalid in (True, 0, 2**63, "1", str(other)):
                async with client(invalid) as api:
                    self.assertEqual((await api.get(url)).status_code, 403)
                    self.assertEqual((await api.post(url, json=first)).status_code, 403)
            async with client(other) as api:
                missing = await api.get(url)
                self.assertEqual(missing.status_code, 404)
                self.assertEqual(missing.headers["cache-control"], "no-store")
                allowed.append((other, "march", jobs.revision, second))
                self.assertEqual((await api.post(url, json=second)).status_code, 202)

            with jobs.connect("ro") as db:
                owners = {r[0] for r in db.execute("SELECT owner FROM app_jobs")}
            self.assertEqual(owners, {"int:1", f"uuid:{other}"})
            allowed.clear()
            async with client(1) as api:
                self.assertEqual((await api.post(url, json=first)).status_code, 403)
                receipt = (await api.get(url)).json()
                self.assertEqual(receipt["state"], "pending")
                self.assertEqual(receipt, accepted.json())

            for _ in range(2):
                await asyncio.to_thread(
                    subprocess.run,
                    [sys.executable, "-EBS", "-m", __package__, "work", str(path)],
                    check=True, timeout=15,
                )
            self.assertFalse(jobs.work_one())
            for user, count in [(1, 2), (UUID(int=1), 1)]:
                async with client(user) as api:
                    saved = await api.get(url)
                    self.assertEqual(saved.headers["cache-control"], "no-store")
                    self.assertEqual(saved.json()["state"], "succeeded")
                    self.assertEqual(saved.json()["result"], {"minimumInvoices": count})
                    if user == 1:
                        allowed.append((1, "march", jobs.revision, first))
                        replay = await api.post(url, json=first)
                        self.assertEqual(replay.status_code, 200)
                        self.assertEqual(replay.json(), saved.json())
