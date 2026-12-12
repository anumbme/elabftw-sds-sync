import contextlib
import io
import tempfile
import threading
import unittest
from pathlib import Path

import requests

from elabsds import cli, demo, report, review, synonyms
from elabsds.client import ApiError, ElabClient


class WithServer(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.server = self.start(demo.make_server())
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.client = ElabClient(self.url, demo.API_KEY)

    def start(self, server):
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def match(self):
        pdfs = demo.write_samples(self.tmp)
        with contextlib.redirect_stdout(io.StringIO()):
            return cli.run_match(self.client, pdfs, "Chemical", synonyms.load(), self.tmp / "report.csv")

    def upload(self, rows, apply=True):
        return [r["status"] for r in report.upload_rows(self.client, rows, "c", apply, self.tmp / "log.csv")]


class Upload(WithServer):
    def test_dry_run_changes_nothing(self):
        self.assertEqual(set(self.upload(self.match(), apply=False)), {"dry-run"})
        self.assertNotIn("POST", [m for m, _ in self.server.requests])
        self.assertFalse((self.tmp / "log.csv").exists())

    def test_upload_twice_attaches_once(self):
        rows = self.match()
        first = self.upload(rows)
        self.assertEqual(set(first), {"uploaded"})
        self.assertEqual(set(self.upload(rows)), {"skipped"})
        self.assertEqual(sum(map(len, self.server.uploads.values())), len(first))
        self.assertEqual(len(report.read(self.tmp / "log.csv")), 2 * len(first))

    def test_only_approved_rows(self):
        rows = self.match()
        self.upload(rows)
        approved = {(int(r["item_id"]), r["sha256"]) for r in rows if r["approved"] == "yes"}
        self.assertEqual({(i, u["hash"]) for i, us in self.server.uploads.items() for u in us}, approved)

    def test_same_name_other_content_is_a_conflict(self):
        row = next(r for r in self.match() if r["approved"] == "yes")
        self.server.uploads[int(row["item_id"])] = [{"real_name": row["document"], "hash": "other"}]
        self.assertEqual(self.upload([row]), ["conflict"])

    def test_changed_file_is_refused(self):
        row = next(r for r in self.match() if r["approved"] == "yes")
        Path(row["path"]).write_bytes(b"changed")
        self.assertEqual(self.upload([row]), ["error"])
        self.assertFalse(any(self.server.uploads.values()))

    def test_failure_in_the_middle_then_resume(self):
        rows = [r for r in self.match() if r["approved"] == "yes"][:3]
        self.server.fail = [500]
        self.assertEqual(self.upload(rows), ["error", "uploaded", "uploaded"])
        self.assertEqual(self.upload(rows), ["uploaded", "skipped", "skipped"])


class Client(WithServer):
    def test_pages(self):
        self.assertEqual(len(self.client.list_items(page=5)), len(demo.ITEMS))

    def test_get_is_retried_but_post_is_not(self):
        self.server.fail = [503]
        self.assertEqual(self.client.list_uploads(1), [])
        f = self.tmp / "a.pdf"
        f.write_bytes(b"x")
        self.server.fail = [503]
        with self.assertRaises(ApiError):
            self.client.upload(1, f, "")
        self.assertEqual([m for m, _ in self.server.requests].count("POST"), 1)

    def test_wrong_key_gives_a_helpful_message(self):
        with self.assertRaisesRegex(ApiError, "API key"):
            ElabClient(self.url, "wrong").list_items()

    def test_key_is_never_sent_unencrypted(self):
        with self.assertRaisesRegex(ApiError, "https"):
            ElabClient("http://elab.example.org", "k")


class Review(WithServer):
    def setUp(self):
        super().setUp()
        self.rows = self.match()
        self.page = self.start(review.make_server(self.tmp / "report.csv", 0))
        self.base = f"http://127.0.0.1:{self.page.server_port}"
        self.headers = {"X-Token": self.page.token}

    def test_approve_is_saved_then_uploaded(self):
        todo = requests.get(self.base + "/rows", headers=self.headers, timeout=5).json()
        self.assertEqual(len(todo), sum(r["decision"] == "review" for r in self.rows))
        i = todo[0]["index"]
        pdf = requests.get(f"{self.base}/pdf/{i}?t={self.page.token}", timeout=5)
        self.assertTrue(pdf.content.startswith(b"%PDF"))
        r = requests.post(self.base + "/decide", json={"index": i, "approved": "yes"}, headers=self.headers, timeout=5)
        self.assertEqual(r.status_code, 200)
        saved = report.read(self.tmp / "report.csv")
        self.assertEqual(saved[i]["approved"], "yes")
        self.assertTrue(saved[i]["reviewed_at"])
        self.assertEqual(self.upload([saved[i]]), ["uploaded"])

    def test_matching_again_keeps_the_answers(self):
        i = next(n for n, r in enumerate(self.rows) if r["decision"] == "review")
        requests.post(self.base + "/decide", json={"index": i, "approved": "no"}, headers=self.headers, timeout=5)
        again = self.match()
        self.assertEqual(again[i]["approved"], "no")
        self.assertEqual(sum(bool(r["reviewed_at"]) for r in again), 1)

    def test_other_websites_cannot_use_it(self):
        body = {"index": 0, "approved": "yes"}
        self.assertEqual(requests.post(self.base + "/decide", json=body, timeout=5).status_code, 403)
        self.assertEqual(requests.get(self.base + "/rows", timeout=5).status_code, 403)
        self.assertEqual(requests.get(self.base + "/", headers={"Host": "evil.example"}, timeout=5).status_code, 403)

    def test_bad_input(self):
        for body in ({}, {"index": -1, "approved": "yes"}, {"index": 99999, "approved": "yes"}, [1], {"index": 0, "approved": "x"}):
            r = requests.post(self.base + "/decide", json=body, headers=self.headers, timeout=5)
            self.assertEqual(r.status_code, 400, body)


if __name__ == "__main__":
    unittest.main()
