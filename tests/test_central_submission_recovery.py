from decimal import Decimal
from django.test import SimpleTestCase
from apps.telegram_ads.management.commands.recover_central_submission import verify_baseline


class RecoveryBaselineTests(SimpleTestCase):
    def setUp(self):
        self.account = {"account_id": "1", "currency": "TON", "remaining_budget": "4.01348"}
        self.ads = [{"ad_id": 72, "title": "old"}]

    def check(self, after=None, ads=None):
        verify_baseline(self.account, self.ads if ads is None else ads,
                        self.account if after is None else after, {72}, Decimal("4.01348"), "new")

    def test_matching_baseline(self):
        self.check()

    def test_changed_balance(self):
        with self.assertRaises(ValueError):
            self.check(after={**self.account, "remaining_budget": "3"})

    def test_changed_account(self):
        with self.assertRaises(ValueError):
            self.check(after={**self.account, "account_id": "2"})

    def test_changed_ads(self):
        with self.assertRaises(ValueError):
            self.check(ads=[])

    def test_matching_title(self):
        with self.assertRaises(ValueError):
            self.check(ads=[{"ad_id": 72, "title": "new"}])
