from unittest.mock import patch, MagicMock
from django.test import SimpleTestCase
from apps.telegram_ads.services.telegram_ads_web import TelegramAdsWebClient, WebDiscoveryUnavailable

class WebDiscoveryTests(SimpleTestCase):
    @patch.dict("os.environ", {"TELEGRAM_ADS_WEB_COOKIE": "test-cookie", "TELEGRAM_ADS_WEB_HASH": "0123456789abcdef"})
    @patch("apps.telegram_ads.services.telegram_ads_web.requests.Session")
    def test_two_stage_lookup(self, factory):
        session = factory.return_value.__enter__.return_value
        first, second = MagicMock(status_code=200), MagicMock(status_code=200)
        first.json.return_value = {"ok": True, "bot": {"username": "ExampleBot", "val": "opaque_value"}}
        second.json.return_value = {"ok": True, "bots": []}
        session.post.side_effect = [first, second]
        self.assertEqual(TelegramAdsWebClient().get_similar_bots(bot="@ExampleBot"), second.json.return_value)
        calls = session.post.call_args_list
        self.assertEqual(calls[0].kwargs["data"], {"query": "@ExampleBot", "field": "bots", "method": "searchBot"})
        self.assertEqual(calls[1].kwargs["data"], {"bots": "opaque_value", "method": "getSimilarBots"})
        self.assertFalse(calls[1].kwargs["allow_redirects"])

    @patch.dict("os.environ", {"TELEGRAM_ADS_WEB_COOKIE": "", "TELEGRAM_ADS_WEB_HASH": ""})
    def test_missing_session(self):
        with self.assertRaises(WebDiscoveryUnavailable):
            TelegramAdsWebClient().get_similar_bots(bot="@ExampleBot")
