from datetime import date, timedelta
import unittest

from tenant_dialog_company_status import classify_company_dates, validate_company_age


class CompanyStatusTest(unittest.TestCase):
    def test_status_and_expiry(self):
        today = date(2026, 12, 15)
        def status(*items):
            return classify_company_dates(items, today=today, days=30)
        assert status() is None
        assert status(None, today + timedelta(days=1)) is None
        assert status(today - timedelta(days=30)) == 'old'
        assert status(today - timedelta(days=29)) == 'new'
        assert status(today - timedelta(days=45), today) == 'new'
        assert status(today, today - timedelta(days=45)) == 'new'

    def test_status_validation(self):
        for item in ('all', 'new', 'old'):
            assert validate_company_age(item) == item
        for item in ('All', 'unknown', '', [], None, False):
            with self.assertRaises(ValueError):
                validate_company_age(item)
