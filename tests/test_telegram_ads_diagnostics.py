from django.test import SimpleTestCase

from apps.telegram_ads.diagnostics import safe_api_error_metadata
from apps.telegram_ads.exceptions import TelegramAdsApiError


class SafeApiErrorMetadataTests(SimpleTestCase):
    def test_structured_error_without_sensitive_description(self):
        exc = TelegramAdsApiError("BUDGET_INVALID", description="secret token abc", method="createAd")
        self.assertEqual(safe_api_error_metadata(exc), {
            "error": "TelegramAdsApiError", "api_code": "BUDGET_INVALID",
            "retryable": False, "api_method": "createAd",
        })

    def test_unstructured_code_is_not_persisted(self):
        exc = TelegramAdsApiError("https://example.com/token")
        self.assertEqual(safe_api_error_metadata(exc)["api_code"], "UNRECOGNIZED")

    def test_other_errors_do_not_leak_message(self):
        self.assertEqual(safe_api_error_metadata(RuntimeError("secret")), {"error": "RuntimeError"})
