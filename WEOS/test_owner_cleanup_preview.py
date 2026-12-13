from datetime import datetime, timezone
from unittest import TestCase

from WEOS.factory.owner_cleanup_preview import (
    CUSTOMER_CHECKS, QUOTE_CHECKS, customer_candidate, quote_candidate,
)


class OwnerCleanupPreviewTest(TestCase):
    gst = "36AAAAA0000A1Z5"
    other = "36BBBBB0000B1Z5"
    now = datetime(2026, 12, 13, 19, tzinfo=timezone.utc)
    stamp = "2026-12-06T19:00:00+00:00"

    def quote(self, **changes):
        return {"companyGst": self.gst, "projectId": "P1", "quotationId": "Q1", "status": "draft",
                "createdAt": self.stamp, "updatedAt": self.stamp, "lines": [], **changes}

    def customer(self, **changes):
        return {"companyGst": self.gst, "recordId": "C1", "name": "Demo Buyer",
                "phone": "9999999999", "email": "buyer@example.invalid", "createdAt": self.stamp,
                "updatedAt": self.stamp, **changes}

    def check_quote(self, row, evidence=None, **scope):
        return quote_candidate(row, **{"active_gst": self.gst, "owner_gst": self.gst, **scope},
                               evidence=evidence, now=self.now)

    def check_customer(self, row, keeper, evidence=None):
        return customer_candidate(row, keeper, active_gst=self.gst, owner_gst=self.gst,
                                  evidence=evidence, now=self.now)

    def test_zero_rupees_does_not_make_a_quote_empty(self):
        clear = dict.fromkeys(QUOTE_CHECKS, "clear")
        self.assertEqual(self.check_quote(self.quote(), clear)["state"], "candidate_for_review")
        for data in ({"lines": [{"name": "Saved job"}]}, {"quoteVersions": [{"lines": [{}]}]},
                     {"_undoStack": [{"lines": [{}]}]}, {"lastPdfExport": {"exportedAt": self.stamp}},
                     {"lastCalculation": {"lines": [{}]}}, {"status": "approved"},
                     {"importMeta": {"source": "Excel"}}, {"publicAccessGrants": [{"id": "grant"}]},
                     {"orderTerms": {"approvedAmount": 0}}, {"approvalHistory": [{"status": "approved"}]}):
            with self.subTest(data=data):
                self.assertEqual(self.check_quote(self.quote(grandTotal=0, **data), clear)["state"], "keep")

    def test_missing_share_history_is_not_empty_proof(self):
        evidence = dict.fromkeys(QUOTE_CHECKS - {"share_export_delivery_history"}, "clear")
        row = self.quote(shareToken="auto-minted-token")
        result = self.check_quote(row, evidence)
        self.assertEqual(result["state"], "keep")
        self.assertIn("share_export_delivery_history: not independently verified", result["reasons"])

    def test_scope_and_six_days_are_protected(self):
        evidence = dict.fromkeys(QUOTE_CHECKS, "clear")
        for changes in ({"companyGst": self.other}, {"companyGst": ""},
                        {"updatedAt": "2026-12-06T19:00:01+00:00"},
                        {"updatedAt": "2026-12-06T19:00:00"}, {"updatedAt": "2026-12-03T00:00:00Z"}):
            self.assertEqual(self.check_quote(self.quote(**changes), evidence)["state"], "keep")
        self.assertEqual(self.check_quote(self.quote(), evidence, active_gst=self.other)["id"], "")
        self.assertEqual(self.check_quote(self.quote(), {**evidence, "quote_number_uniqueness": "present"})["state"], "keep")

    def test_duplicate_contact_alone_cannot_erase_customer(self):
        clear = dict.fromkeys(CUSTOMER_CHECKS, "clear")
        canonical = self.customer(recordId="C2")
        self.assertEqual(self.check_customer(self.customer(), canonical, clear)["state"], "candidate_for_review")
        for row in (self.customer(createdAt=None), self.customer(email=""), self.customer(site="Real site"),
                    self.customer(phone="8888888888"), self.customer(companyGst=self.other)):
            self.assertEqual(self.check_customer(row, canonical, clear)["state"], "keep")
        self.assertEqual(self.check_customer(self.customer(), self.customer(), clear)["state"], "keep")
        for evidence in (None, {**clear, "financials_orders_and_packs": "present"},
                         {**clear, "all_projects_including_archived_and_revisions": "unknown"}):
            self.assertEqual(self.check_customer(self.customer(), canonical, evidence)["state"], "keep")
