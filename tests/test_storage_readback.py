import hashlib
import hmac
import json
import os
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from shared.production.storage import upload_artifacts  # noqa: E402

SECRET = "test-upload-secret"


def sha(data):
    return hashlib.sha256(data).hexdigest()


class FakeHub:
    def __init__(self):
        self.objects = {}
        self.calls = []
        self.tamper_key = None
        self.fail_upload = False

    def __call__(self, method, url, headers, body):
        key = urllib.parse.unquote(url.split("/files/", 1)[1])
        self.calls.append((method, key))
        digest = sha(body) if method == "POST" else sha(b"")
        expected = "sha256=" + hmac.new(
            SECRET.encode(), f"{method}\n{key}\n{digest}".encode(), hashlib.sha256
        ).hexdigest()
        if headers.get("x-hub-signature-256") != expected:
            return 401, b'{"error":"invalid signature"}'
        if method == "POST":
            if self.fail_upload:
                return 503, b'{"error":"storage unavailable"}'
            stored = b"corrupted-after-upload" if key == self.tamper_key else body
            self.objects[key] = stored
            return 200, json.dumps({"stored": True, "path": key, "sha256": sha(body), "size": len(body)}).encode()
        if method == "GET":
            if key not in self.objects:
                return 404, b'{"error":"not found"}'
            return 200, self.objects[key]
        return 405, b'{"error":"method not allowed"}'


class ArtifactReadbackTests(unittest.TestCase):
    def _files(self, root):
        mp4 = os.path.join(root, "episode.mp4")
        srt = os.path.join(root, "episode.srt")
        thumb = os.path.join(root, "episode.thumb.png")
        manifest = os.path.join(root, "package.json")
        Path(mp4).write_bytes(b"\x00\x01fake-mp4-binary\xff")
        Path(srt).write_text("1\n00:00:00,000 --> 00:00:01,000\nHello\n", encoding="utf-8")
        Path(thumb).write_bytes(b"\x89PNG\r\n\x1a\nfake")
        Path(manifest).write_text(json.dumps({"job_id": "job-1"}), encoding="utf-8")
        return {
            "artifacts": [{
                "type": "video", "path": mp4,
                "subtitles": srt, "thumbnail": thumb,
            }],
            "manifest": {"path": manifest},
        }

    def _env(self):
        return {"HUB_URL": "https://hub.example", "HUB_WEBHOOK_SECRET": SECRET}

    def test_uploads_and_verifies_each_artifact_by_signed_readback(self):
        hub = FakeHub()
        with tempfile.TemporaryDirectory() as root:
            result = upload_artifacts("job-1", self._files(root), env=self._env(), transport=hub)
        self.assertTrue(result["enabled"])
        self.assertTrue(result["verified"])
        self.assertEqual(result["errors"], [])
        self.assertEqual(len(result["uploaded"]), 4)
        self.assertEqual(len(result["verified_items"]), 4)
        keys = {item["key"] for item in result["uploaded"]}
        self.assertIn("jobs/job-1/video/episode.mp4", keys)
        self.assertIn("jobs/job-1/subtitles/episode.srt", keys)
        self.assertIn("jobs/job-1/thumbnail/episode.thumb.png", keys)
        self.assertIn("jobs/job-1/manifest/package.json", keys)
        for key in keys:
            self.assertIn(("POST", key), hub.calls)
            self.assertIn(("GET", key), hub.calls)
        self.assertEqual(
            {item["key"] for item in result["verified_items"]}, keys,
        )

    def test_readback_checksum_mismatch_is_an_error_not_a_verified_upload(self):
        hub = FakeHub()
        hub.tamper_key = "jobs/job-1/video/episode.mp4"
        with tempfile.TemporaryDirectory() as root:
            result = upload_artifacts("job-1", self._files(root), env=self._env(), transport=hub)
        self.assertFalse(result["verified"])
        self.assertEqual(len(result["uploaded"]), 4)
        self.assertEqual(len(result["verified_items"]), 3)
        self.assertEqual(len(result["errors"]), 1)
        error = result["errors"][0]
        self.assertEqual(error["key"], hub.tamper_key)
        self.assertEqual(error["stage"], "readback")
        self.assertEqual(error["error"], "checksum_mismatch")

    def test_upload_failure_is_reported_without_readback(self):
        hub = FakeHub()
        hub.fail_upload = True
        with tempfile.TemporaryDirectory() as root:
            result = upload_artifacts("job-1", self._files(root), env=self._env(), transport=hub)
        self.assertFalse(result["verified"])
        self.assertEqual(result["uploaded"], [])
        self.assertEqual(len(result["errors"]), 4)
        self.assertTrue(all(e["stage"] == "upload" for e in result["errors"]))
        self.assertFalse(any(method == "GET" for method, _ in hub.calls))

    def test_missing_configuration_is_a_safe_noop(self):
        hub = FakeHub()
        with tempfile.TemporaryDirectory() as root:
            result = upload_artifacts("job-1", self._files(root), env={}, transport=hub)
        self.assertFalse(result["enabled"])
        self.assertFalse(result["verified"])
        self.assertEqual(hub.calls, [])


if __name__ == "__main__":
    unittest.main()
