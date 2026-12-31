import json
import os
import unittest
import urllib.error
from unittest.mock import patch

import quota


class FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.payload


class QuotaReservationTests(unittest.TestCase):
    def test_allowed_reservation_returns_true(self):
        env = {"HUB_URL": "https://example.convex.site", "HUB_WEBHOOK_SECRET": "test-secret", "GITHUB_RUN_ID": "123"}
        with patch.dict(os.environ, env, clear=True), patch("quota.urllib.request.urlopen", return_value=FakeResponse({"allowed": True, "calls": 1, "studioCalls": 1})):
            self.assertTrue(quota.reserve_image("turkish-true-crime-studio", "asset-a"))

    def test_cap_denial_returns_false(self):
        env = {"HUB_URL": "https://example.convex.site", "HUB_WEBHOOK_SECRET": "test-secret", "GITHUB_RUN_ID": "123"}
        with patch.dict(os.environ, env, clear=True), patch("quota.urllib.request.urlopen", return_value=FakeResponse({"allowed": False, "reason": "global_daily_call_cap"})):
            self.assertFalse(quota.reserve_image("turkish-true-crime-studio", "asset-a"))

    def test_old_hub_retries_with_legacy_studio_id(self):
        env = {"HUB_URL": "https://example.convex.site", "HUB_WEBHOOK_SECRET": "test-secret", "GITHUB_RUN_ID": "123"}
        seen = []
        def fake_urlopen(req, timeout=15):
            seen.append(json.loads(req.data))
            if len(seen) == 1:
                raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, None)
            return FakeResponse({"allowed": True, "calls": 1, "studioCalls": 1})
        with patch.dict(os.environ, env, clear=True), patch("quota.urllib.request.urlopen", side_effect=fake_urlopen):
            self.assertTrue(quota.reserve_image("turkish-true-crime-studio", "asset-a"))
        self.assertEqual([item["studio"] for item in seen], ["turkish-true-crime-studio", "faceless-turkce-studio"])

    def test_convex_site_url_preferred_over_hub_url(self):
        env = {"CONVEX_SITE_URL": "https://convex.example", "HUB_URL": "https://worker.example", "HUB_WEBHOOK_SECRET": "test-secret"}
        with patch.dict(os.environ, env, clear=True), patch("quota.urllib.request.urlopen", return_value=FakeResponse({"allowed": True, "calls": 1, "studioCalls": 1})) as request:
            self.assertTrue(quota.reserve_image("turkish-true-crime-studio", "asset-a"))
            self.assertEqual(request.call_args.args[0].full_url, "https://convex.example/ai-usage/reserve")

    def test_missing_configuration_fails_closed(self):
        with patch.dict(os.environ, {}, clear=True), patch("quota.urllib.request.urlopen") as request:
            self.assertFalse(quota.reserve_image("turkish-true-crime-studio", "asset-a"))
            request.assert_not_called()

    def test_endpoint_error_fails_closed(self):
        env = {"HUB_URL": "https://example.convex.site", "HUB_WEBHOOK_SECRET": "test-secret"}
        with patch.dict(os.environ, env, clear=True), patch("quota.urllib.request.urlopen", side_effect=OSError("offline")):
            self.assertFalse(quota.reserve_image("turkish-true-crime-studio", "asset-a"))


if __name__ == "__main__":
    unittest.main()
