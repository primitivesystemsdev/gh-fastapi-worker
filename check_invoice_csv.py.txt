"""Copy beside invoice_csv.py and report_jobs/ from the 0.0.9 wheel.
Run python3 -EsB -m unittest -v report_jobs.test_jobs check_invoice_csv
"""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from invoice_csv import INVOICES, invoice_downloads
from report_jobs.jobs import Jobs
from report_jobs.routes import reports

REPORT = "/api/reports/march"
DOWNLOAD = REPORT + "/download.csv"
HEADER = b"payment_cents,matched,minimum_invoices\r\n"


class InvoiceDownloadTest(unittest.IsolatedAsyncioTestCase):
    async def test_same_id_after_restart(self):
        database = Path(self.enterContext(TemporaryDirectory())).resolve() / "jobs.sqlite"
        Jobs(database).init()
        match = {"invoices": [50, 75, 100], "payment": 125}
        missing = {**match, "payment": 126}
        saved = {(7, "march"): match, (8, "march"): missing}

        def client(identity, approval=None):
            app = FastAPI()

            def current_owner():
                return identity

            def approved(owner, key, revision, batch):
                return (owner, key, revision, batch) == approval

            def snapshot(owner, key):
                return saved.get((owner, key))

            app.include_router(reports(database, current_owner, approved), prefix="/api")
            app.include_router(invoice_downloads(database, current_owner, snapshot), prefix="/api")
            return AsyncClient(transport=ASGITransport(app=app), base_url="http://demo")

        async def download(owner, status, row=None):
            before = database.read_bytes()
            async with client(owner) as api:
                reply = await api.get(DOWNLOAD)
            self.assertEqual(database.read_bytes(), before)
            self.assertEqual(reply.status_code, status)
            self.assertEqual(reply.headers["cache-control"], "no-store")
            if row is None:
                self.assertNotIn("content-disposition", reply.headers)
                self.assertTrue(reply.headers["content-type"].startswith("application/json"))
            else:
                self.assertEqual(reply.headers["content-disposition"],
                                 'attachment; filename="invoice-match.csv"')
                self.assertTrue(reply.headers["content-type"].startswith("text/csv"))
                self.assertEqual(reply.content, HEADER + row)

        # A different owner already has an earlier request under the same ID.
        for owner, batch in [(8, missing), (7, match)]:
            async with client(owner, (owner, "march", INVOICES, batch)) as api:
                self.assertEqual((await api.post(REPORT, json=batch)).status_code, 202)
        await download(7, 409)
        self.assertTrue(Jobs(database).work_approved(7, "march", INVOICES, match))

        # Fresh apps have no submission grant. The original snapshot still matters.
        async with client(7) as api:
            self.assertEqual((await api.get(REPORT)).json()["state"], "succeeded")
            self.assertEqual((await api.post(REPORT, json=match)).status_code, 403)
        await download(7, 200, b"125,yes,2\r\n")
        await download(None, 403)
        await download(9, 404)
        await download(8, 409)
        saved[7, "march"] = missing
        await download(7, 409)
        del saved[7, "march"]
        await download(7, 409)
        saved[7, "march"] = match

        self.assertTrue(Jobs(database).work_approved(8, "march", INVOICES, missing))
        await download(8, 200, b"126,no,\r\n")
        await download(7, 200, b"125,yes,2\r\n")
