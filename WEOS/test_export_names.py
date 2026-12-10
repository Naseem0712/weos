"""Filename regressions for downloads and the two workshop print actions."""
from unittest import TestCase
from urllib.parse import unquote

from WEOS.api.server import _pdf_disposition, _pdf_filename
from WEOS.factory.export_names import export_stem
from WEOS.factory.workshop_export import render_workshop_export


class ExportNamesTest(TestCase):
    def test_consistent_quote_and_factory_names(self):
        customer = "Sameer Ji"
        number = "AK-26/00042/A1"
        self.assertEqual(_pdf_filename(number, customer, "PRJ-1", "customer"), "Sameer Ji - AK-26-00042-A1.pdf")
        self.assertEqual(_pdf_filename(number, customer, "PRJ-1", "factory", "Different project"), "Sameer Ji - Factory.pdf")
        self.assertEqual(export_stem("customer", customer=customer, number=number) + ".xlsx",
                         "Sameer Ji - AK-26-00042-A1.xlsx")

    def test_header_safe_with_accent_and_slashes(self):
        name = _pdf_filename("AK/01", "Élodie / Ji", "PRJ-1", "customer")
        header = _pdf_disposition("attachment", name)
        self.assertEqual(unquote(header.split("UTF-8''", 1)[-1]), "Élodie - Ji - AK-01.pdf")
        self.assertLessEqual(len(_pdf_filename("Q", "Élodie " * 200, "PRJ-1", "customer").encode()), 244)

    def test_order_and_cutlist_titles_come_from_customer_not_project(self):
        report = render_workshop_export({"customer": "Sameer Ji", "projectName": "Other project"})
        self.assertIn('data-order-title="Sameer Ji - Order"', report)
        self.assertIn('data-cutlist-title="Cutlist - Sameer Ji"', report)
        self.assertIn("dataset.orderTitle : document.body.dataset.cutlistTitle", report)
        self.assertIn("document.title = reportTitle", report)
        escaped = render_workshop_export({"customer": 'A & B "quoted"', "projectName": "Other project"})
        self.assertIn('data-order-title="A &amp; B -quoted - Order"', escaped)
