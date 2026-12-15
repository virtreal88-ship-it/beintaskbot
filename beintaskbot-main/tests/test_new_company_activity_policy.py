from datetime import date, timedelta
import unittest

from tenant_new_company_activity_policy import material_changes, qualifies


class CompanyActivityPolicyTests(unittest.TestCase):
    def test_only_material_fields_and_real_transitions(self):
        self.assertEqual(material_changes("task", None, {"status": "open"}, baseline=True, created=True), ())
        self.assertEqual(material_changes("task", {"text": "old"}, {"text": "new"}), ())
        self.assertEqual(material_changes("support", {}, {"assigned_to": None}), ())
        self.assertEqual(material_changes("task", {}, {}, created=True), ("created",))
        self.assertEqual(material_changes("order", {"status": "in_progress", "responsible_id": 12},
                                          {"status": "done", "responsible_id": 13}, completed=True),
                         ("completed", "responsible"))
        self.assertEqual(material_changes("deal", {"stage_id": "2", "pipeline_id": "a"},
                                          {"stage_id": "5", "pipeline_id": "b"}), ("stage",))
        self.assertEqual(material_changes("linear", {"state_id": "a", "assignee_id": 12},
                                          {"state_id": "a", "assignee_id": None}), ("responsible",))

    def test_explicit_company_and_date_boundaries(self):
        today = date(2026, 12, 15)
        companies = {"today": today, "old": today - timedelta(days=30),
                     "future": today + timedelta(days=1), "unknown": None}
        self.assertTrue(qualifies(companies, today=today, days=30))
        for selected in ("old", "future", "unknown", "unlinked"):
            self.assertFalse(qualifies(companies, selected_company_id=selected, today=today, days=30))
        self.assertFalse(qualifies({}, today=today, days=30))
