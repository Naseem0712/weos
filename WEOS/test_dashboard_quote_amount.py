from unittest import TestCase
from unittest.mock import patch

from WEOS.factory.company_index import hub_customer_rows
from WEOS.factory.fy import current_fy


class TestDashboardQuoteAmounts(TestCase):
    gst = "36DEMOA0001X1Z5"

    def test_recovery_uses_saved_quote_amounts_and_does_not_merge_other_customers(self):
        base = dict(companyGst=self.gst, totalGrand=0, lineCount=1, fy=current_fy())
        priced = dict(base, projectId="PRJ-2026-00101", quotationId="QUOTE-1", customer="Customer One")
        pending = dict(base, projectId="PRJ-2026-00102", quotationId="QUOTE-2", customer="Pending Rate")
        foreign = dict(base, projectId="PRJ-2026-00103", quotationId="QUOTE-3", customer="Mismatched Workspace")
        wrong_version = dict(base, projectId="PRJ-2026-00104", quotationId="QUOTE-4", customer="Pinned Old Quote")
        priced_doc = {"lines": [{"width":1000, "height":1000, "qty":2, "sellingRate":2500, "saleUnit":"opening"}]}
        docs = {
            priced["projectId"]: {**priced, **priced_doc},
            pending["projectId"]: {**pending, "lines": [{"width":1000, "height":1000, "price":{"total":4321}}], "lastPdfExport":{"total":5678}},
            foreign["projectId"]: {**foreign, **priced_doc, "companyGst":"36DEMOA0002X1Z4"},
            wrong_version["projectId"]: {**wrong_version, **priced_doc, "version":3, "approvedVersion":1, "status":"approved"},
        }
        aliases = {"items": [{"name": "Customer 1", "phone":"9000000000"}, {"name":"Customer One", "phone":"9000000000"}]}
        with (
            patch("WEOS.factory.company_index.query_customers", return_value=aliases),
            patch("WEOS.factory.company_index.all_project_rows", return_value=[priced, pending, foreign, wrong_version]),
            patch("WEOS.factory.ledger_store.list_advances_for_projects", return_value=[]),
            patch("WEOS.factory.project_store.read_project_for_public_share", side_effect=docs.__getitem__),
        ):
            rows = {row["name"]:row for row in hub_customer_rows(self.gst)["items"]}
        self.assertEqual(rows["Customer One"]["totalGrand"], 5900)
        self.assertEqual(rows["Customer One"]["totalGst"], 900)
        self.assertEqual(rows["Customer 1"]["projectCount"], 0)
        for name in ("Pending Rate", "Mismatched Workspace", "Pinned Old Quote"):
            self.assertEqual(rows[name]["quoteRatePendingCount"], 1)
            self.assertEqual(rows[name]["totalGrand"], 0)
        self.assertEqual(priced["totalGrand"], 0)  # no index or approved turnover mutation
