from unittest import TestCase, main
from WEOS.factory.order_account import account_rows,build_account
from WEOS.factory.quote_share import render_scan_html


class ApprovedDealTest(TestCase):
    doc={"status":"approved", "lastCalculation":{"commercialBreakdown":{"grandTotal":227846.70,"gstAmount":34756.28}},
         "orderTerms":{"approvedAmount":185000,"includedGst":0}}

    def test_negotiated_amount_visible_without_reducing_the_balance_twice(self):
        account=build_account(self.doc,[{"amount":10000,"paymentMode":"UPI"}])
        self.assertEqual(account["deal"],{"original":227846.70,"approved":185000.0,
            "difference":42846.70,"percent":18.81,"kind":"discount"})
        self.assertEqual(account["total"],185000)
        self.assertEqual(account["balance"],175000)
        self.assertIn("18.81%",dict(account_rows(account))["Negotiated discount"])
        page=render_scan_html({"approved":True,"status":"approved","value":{"totalGrand":227846.70},
                               "orderAccount":account,"verifiedOrderStatus":"Approved"})
        self.assertIn("Approved deal",page)
        self.assertIn("Negotiated discount",page)
        self.assertIn("18.81%",page)

    def test_no_false_discount_for_drafts_equal_or_higher_deals(self):
        self.assertIsNone(build_account({**self.doc,"status":"draft"},[])["deal"])
        for amount,kind in [(227846.70,"unchanged"),(230000,"increase")]:
            account=build_account({**self.doc,"orderTerms":{"approvedAmount":amount,"includedGst":0}},[])
            self.assertEqual(account["deal"]["kind"],kind)
            self.assertNotIn("Negotiated discount",dict(account_rows(account)))


if __name__ == "__main__":
    main()
