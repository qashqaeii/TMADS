import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch, MagicMock

import requests
from django.test import SimpleTestCase
from apps.telegram_ads.services.telegram_ads_web import TelegramAdsWebClient, WebDiscoveryUnavailable

OLD = "0123456789abcdef"
NEW = "fedcba9876543210"
PAGE = "https://ads.telegram.org/account/ad/new"


class WebDiscoveryTests(SimpleTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "telegram_ads.session"
        env = patch.dict(os.environ, {
            "TELEGRAM_ADS_WEB_COOKIE": "stel_token=test-cookie",
            "TELEGRAM_ADS_WEB_HASH": OLD,
            "TELEGRAM_ADS_WEB_SESSION_FILE": str(self.path),
        })
        env.start()
        self.addCleanup(env.stop)
        self.session = requests.Session()
        self.addCleanup(self.session.close)
        factory = patch("apps.telegram_ads.services.telegram_ads_web.requests.Session")
        mock = factory.start()
        self.addCleanup(factory.stop)
        mock.return_value.__enter__.return_value = self.session
        self.session.post = MagicMock()
        self.session.get = MagicMock()

    def responses(self):
        first, second = MagicMock(status_code=200), MagicMock(status_code=200)
        first.json.return_value = {"ok": True, "bot": {"username": "ExampleBot", "val": "opaque_value"}}
        second.json.return_value = {"ok": True, "bots": []}
        return first, second

    def page(self, value=NEW):
        return MagicMock(status_code=200, url=PAGE, text=f'<script>Aj.init({{"apiUrl":"/api?hash={value}"}})</script>')

    def test_two_stage_lookup(self):
        first, second = self.responses()
        self.session.post.side_effect = [first, second]
        self.assertEqual(TelegramAdsWebClient().get_similar_bots(bot="@ExampleBot"), second.json.return_value)
        calls = self.session.post.call_args_list
        self.assertEqual(calls[0].kwargs["data"], {"query": "@ExampleBot", "field": "bots", "method": "searchBot"})
        self.assertEqual(calls[1].kwargs["data"], {"bots": "opaque_value", "method": "getSimilarBots"})
        self.assertFalse(calls[1].kwargs["allow_redirects"])
        self.assertEqual(json.loads(self.path.read_text())["hash"], OLD)

    def test_missing_session(self):
        with patch.dict(os.environ, {"TELEGRAM_ADS_WEB_COOKIE": "", "TELEGRAM_ADS_WEB_HASH": ""}):
            with self.assertRaises(WebDiscoveryUnavailable):
                TelegramAdsWebClient().get_similar_bots(bot="@ExampleBot")

    def test_refresh_persists_rotated_cookie_and_hash(self):
        def rotate(*args, **kwargs):
            self.session.cookies.set("stel_token", "rotated", domain="ads.telegram.org", path="/", secure=True)
            return self.page()
        self.session.get.side_effect = rotate
        self.assertTrue(TelegramAdsWebClient().refresh_session())
        data = json.loads(self.path.read_text())
        self.assertEqual(data["hash"], NEW)
        self.assertEqual(data["cookies"][0]["value"], "rotated")
        if os.name != "nt":
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.session.cookies.clear()
        self.session.post.side_effect = self.responses()
        TelegramAdsWebClient().get_similar_bots(bot="@ExampleBot")
        self.assertEqual(self.session.post.call_args.kwargs["params"]["hash"], NEW)
        self.assertEqual(self.session.cookies.get("stel_token"), "rotated")

    def test_rejected_hash_refreshes_and_retries_once(self):
        self.session.get.return_value = self.page()
        self.session.post.side_effect = [MagicMock(status_code=401), *self.responses()]
        TelegramAdsWebClient().get_similar_bots(bot="@ExampleBot")
        self.assertEqual(self.session.post.call_count, 3)
        self.assertEqual(self.session.post.call_args.kwargs["params"]["hash"], NEW)
        self.assertEqual(json.loads(self.path.read_text())["hash"], NEW)

    def test_failed_refresh_preserves_previous_file(self):
        self.session.get.return_value = self.page(OLD)
        TelegramAdsWebClient().refresh_session()
        previous = self.path.read_bytes()
        self.session.get.return_value = MagicMock(status_code=200, url=PAGE, text="login")
        with self.assertRaises(WebDiscoveryUnavailable):
            TelegramAdsWebClient().refresh_session()
        self.assertEqual(self.path.read_bytes(), previous)

    def test_rate_limit_not_retried(self):
        self.session.post.return_value = MagicMock(status_code=429)
        with self.assertRaises(WebDiscoveryUnavailable):
            TelegramAdsWebClient().get_similar_bots(bot="@ExampleBot")
        self.session.get.assert_not_called()
        self.assertEqual(self.session.post.call_count, 1)
