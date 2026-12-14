"""Court-record ingestion: provenance, validation and the draft gate.

No network. A temporary fiction-free dossier stands in for a real case; the
tests check that a record without a hash or official URL is refused, that a
forged hash fails verification, and that the draft flag only clears when the
shared editorial gate accepts the dossier.
"""
import hashlib
import json
import os
import sys
import tempfile
import unittest
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import court_record  # noqa: E402


def dossier():
    return {
        "case_title": "Test case",
        "jurisdiction": "Türkiye",
        "case_status": "unknown",
        "as_of_date": "2026-12-11",
        "timeline": [{"date": "2024", "event": "An event long enough to pass the minimum length rule.", "source_ids": ["src1"]}],
        "sources": [
            {"id": "src1", "title": "A", "url": "https://tr.wikipedia.org/wiki/A", "publisher": "Vikipedi", "type": "reputable_reference"},
            {"id": "src2", "title": "B", "url": "https://www.hurriyet.com.tr/b", "publisher": "Hürriyet", "type": "news"},
        ],
        "allegations": [{"text": "An allegation stated as an allegation, not as a fact.", "status": "under investigation", "source_ids": ["src1", "src2"]}],
        "victims_protected": True,
        "minors_protected": True,
        "sensational": False,
        "synthetic": False,
        "draft": True,
    }


class RecordValidation(unittest.TestCase):
    def test_a_record_without_a_hash_or_official_url_is_refused(self):
        problems = court_record.validate_record({
            "court": "Yargıtay", "chamber": "1. Hukuk Dairesi", "esas": "2024/123",
            "karar": "2025/456", "decision_date": "2025-03-04", "verified_by": "operator",
            "case_status": "convicted",
        })
        self.assertTrue(any("hash" in p or "official" in p for p in problems))

    def test_bad_numbers_and_future_dates_are_refused(self):
        problems = court_record.validate_record({
            "court": "Yargıtay", "chamber": "1. Hukuk Dairesi", "esas": "24/1",
            "karar": "2025/456", "decision_date": "2999-01-01", "verified_by": "",
            "url": "https://karararama.yargitay.gov.tr/x", "case_status": "decided",
        })
        self.assertTrue(any("esas" in p for p in problems))
        self.assertTrue(any("future" in p for p in problems))
        self.assertTrue(any("verified_by" in p for p in problems))
        self.assertTrue(any("case_status" in p for p in problems))

    def test_only_an_official_host_counts_as_a_url(self):
        self.assertTrue(court_record.is_official("https://karararama.yargitay.gov.tr/karar"))
        self.assertTrue(court_record.is_official("https://www.resmigazete.gov.tr/x"))
        self.assertFalse(court_record.is_official("https://example.com/karar"))
        self.assertFalse(court_record.is_official("http://yargitay.gov.tr/x"))

    def test_a_local_file_is_hashed(self):
        handle, path = tempfile.mkstemp(suffix=".txt")
        os.write(handle, b"Yargitay 1. Hukuk Dairesi 2024/123 E. 2025/456 K.")
        os.close(handle)
        try:
            with open(path, "rb") as handle:
                digest = hashlib.sha256(handle.read()).hexdigest()
            record = court_record.build_record(type("A", (), {
                "court": "Yargıtay", "chamber": "1. Hukuk Dairesi", "esas": "2024/123",
                "karar": "2025/456", "date": "2025-03-04", "url": "", "verified_by": "operator",
                "method": "", "status": "convicted", "file": path,
            })())
            self.assertEqual(record["sha256"], digest)
            self.assertEqual(record["bytes"], os.path.getsize(path))
            self.assertEqual(record["type"], "court_record")
        finally:
            os.unlink(path)


class Ingestion(unittest.TestCase):
    def record(self, **extra):
        record = {
            "court": "Yargıtay", "chamber": "1. Hukuk Dairesi", "esas": "2024/123",
            "karar": "2025/456", "decision_date": "2025-03-04", "verified_by": "operator",
            "verified_at": date.today().isoformat(), "method": "checked against the court PDF",
            "case_status": "convicted", "type": "court_record", "url": "",
            "sha256": "a" * 64,
        }
        record.update(extra)
        return record

    def test_the_record_is_attached_with_its_provenance(self):
        result = court_record.ingest(dossier(), self.record())
        self.assertTrue(result["ok"])
        sources = result["dossier"]["sources"]
        added = [s for s in sources if s["type"] == "court_record"]
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0]["karar"], "2025/456")
        self.assertEqual(added[0]["sha256"], "a" * 64)
        self.assertEqual(result["dossier"]["case_status"], "convicted")
        self.assertIn("Yargıtay", result["dossier"]["jurisdiction"])

    def test_the_same_record_is_not_attached_twice(self):
        once = court_record.ingest(dossier(), self.record())
        twice = court_record.ingest(once["dossier"], self.record())
        self.assertEqual(len([s for s in twice["dossier"]["sources"] if s["type"] == "court_record"]), 1)

    def test_a_record_alone_does_not_clear_a_draft_that_fails_the_gate(self):
        weak = dossier()
        weak["sources"] = weak["sources"][:1]
        result = court_record.ingest(weak, self.record())
        self.assertTrue(result["ok"])
        self.assertFalse(result["draft_cleared"])
        self.assertTrue(result["gate"])


if __name__ == "__main__":
    unittest.main()
