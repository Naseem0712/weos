"""Tests use fake tenant storage and mail transport; no production writes or email."""
from uuid import uuid4
import unittest
from unittest.mock import patch
from WEOS.factory import counterparty_accounts as cp
from WEOS.factory import document_mail as dm
from WEOS.factory import advance_costs as ac


class CounterpartyDocumentTest(unittest.TestCase):
    def setUp(self):
        self.records = {}
        def get(key, *, strict=False):
            return self.records.get(key)
        def mutate(key,kind,edit,*,create=False):
            self.records[key]=edit(self.records.get(key),None)
            return self.records[key]
        self.patcher1=patch.object(cp.durable_store,"get_json",side_effect=get)
        self.patcher2=patch.object(cp.durable_store,"mutate_json",side_effect=mutate)
        self.patcher1.start(); self.patcher2.start()
        self.addCleanup(self.patcher1.stop); self.addCleanup(self.patcher2.stop)

    def test_defaults_private_and_payment_independent(self):
        worker=str(uuid4())
        with patch.object(cp,"get_labour_account",side_effect=lambda scope,w:{"name":"Worker"} if scope=="tenant-a" and w==worker else None), \
             patch("WEOS.factory.company_store.load_company_by_gst",return_value={"currency":"INR"}):
            self.assertEqual(cp.save_defaults("tenant-a",{"iron":worker,"aluminium":None,"glass":None})["defaults"],{"iron":worker})
            self.assertEqual(cp.settings("tenant-b")["defaults"],{})
            with self.assertRaises(ac.AdvanceConflict):
                cp.save_defaults("tenant-b",{"iron":worker,"aluminium":None,"glass":None})
            body={"workerId":worker,"requestId":str(uuid4()),"amount":"1000","currency":"INR","date":"2026-12-22","mode":"cash","note":"Independent payment"}
            cp.add_independent_payment("tenant-a",body)
            cp.add_independent_payment("tenant-a",body)
            result=cp.settings("tenant-a")
            self.assertEqual(len(result["independentPayments"]),1)
            self.assertEqual(result["independentTotals"][worker]["INR"],1000)
            self.assertEqual(cp.settings("tenant-b")["independentPayments"],[])
            with self.assertRaises(ac.AdvanceConflict):
                cp.add_independent_payment("tenant-a",dict(body,amount="1200"))
            self.assertFalse(any(key.startswith("advance-costs:") for key in self.records))

    def test_suggestion_mixed_not_automatically_assigned(self):
        self.assertEqual(ac.suggested_counterparty_category({"lines":[{"productType":"iron_fabrication"}]}),"iron")
        self.assertEqual(ac.suggested_counterparty_category({"lines":[{"productType":"sliding_window"}]}),"aluminium")
        self.assertEqual(ac.suggested_counterparty_category({"lines":[{"productType":"sliding_window"},{"productType":"iron_fabrication"}]}),"")

    def test_optin_mail_and_distinct_text_and_dedupe(self):
        self.assertFalse(dm.copy_enabled("a"))
        self.assertTrue(dm.set_enabled("a",True)["enabled"])
        self.assertFalse(dm.copy_enabled("b"))
        company={"companyName":"Factory","email":"company@example.test"}
        doc={"quotationId":"Q-1","customer":"Buyer"}
        recipient="buyer@example.test"
        quote=dm.draft(company,doc,recipient=recipient,party=True)
        advance=dm.draft(company,doc,recipient=recipient,party=True,receipt_id=1,amount=100)
        final=dm.draft(company,doc,recipient=recipient,party=True,receipt_id=2,amount=100,final=True)
        self.assertIn("Quotation",quote["subject"])
        self.assertIn("Thank you for your payment",advance["message"])
        self.assertIn("Final payment",final["subject"])
        self.assertIn("completing your payment",final["message"])
        with patch("WEOS.factory.company_mail.mail_configured",return_value=True), patch("WEOS.factory.company_mail.send_email",return_value=True) as send:
            for _ in range(2):
                self.assertTrue(dm.send_once("a",["receipt",2],final,("receipt.pdf",b"%PDF-"))["sent"])
            send.assert_called_once()
            self.assertTrue(dm.send_once("b",["receipt",2],final,("receipt.pdf",b"%PDF-"))["sent"])
            self.assertEqual(send.call_count,2)
        with patch("WEOS.factory.company_mail.mail_configured",return_value=True), patch("WEOS.factory.company_mail.send_email",return_value=False) as send:
            for _ in range(2):
                self.assertFalse(dm.send_once("a",["receipt",3],final,("receipt.pdf",b"%PDF-"))["sent"])
            send.assert_called_once()


if __name__ == "__main__":
    unittest.main()
