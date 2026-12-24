from base64 import b64decode
from io import BytesIO
import re
from unittest import TestCase
from unittest.mock import patch

from WEOS.factory.workshop_export import supplier_order_data, render_workshop_export
from WEOS.factory.supplier_order_pdf import build_supplier_order_pdf


class SupplierOrderPdfTests(TestCase):
    @staticmethod
    def pack():
        return {
            "customer": "TEST CUSTOMER",
            "projectName": "Internal project secret",
            "quoteId": "INTERNAL-Q",
            "price": {"total": 975321, "profit": 123456},
            "lines": [{"geometryVerified": True, "qty": 2, "colour": "matt_black",
                       "cost": 56789, "materials": [
                           {"kind": "mesh", "name": "Mesh", "areaSft": 3.25},
                           {"kind": "section_total", "name": "Section L7",
                            "stock": "16 ft", "pcs": 5, "colour": "matt_black"},
                       ]}],
            "purchaseList": [
                {"sectionName":"Profile A","stdLengthFt":16,"bars":9, "key":"S25|A|matt_black"},
                {"sectionName":"Profile HOLD", "stdLengthFt":16, "bars":99,
                 "key":"S25|B|matt_black", "buyBlocked":True},
                {"sectionName":"Missing stock", "key":"S25|C|matt_black", "bars":None},
            ],
            "glassSummary": [{"name":"5mm clear", "areaSft":12.5,"rate":58901}],
            "hardwareSummary":[{"name":"Hinge","qty":6,"unit":"PC","rate":1200}],
        }

    def extract(self, pdf):
        from pypdf import PdfReader
        return "\n".join(p.extract_text() for p in PdfReader(BytesIO(pdf)).pages)

    def test_same_supplier_projection_and_downloaded_pdf(self):
        pack = self.pack()
        data = supplier_order_data(pack)
        pdf = build_supplier_order_pdf(pack)
        with patch("WEOS.factory.supplier_order_pdf.render_supplier_order_pdf", return_value=pdf):
            html = render_workshop_export(pack, part="order")
        text = self.extract(pdf)
        embedded = re.search(r'<script type="application/octet-stream" id="native-order-bytes">([A-Za-z0-9+/=]+)</script>', html)
        self.assertTrue(embedded)
        self.assertEqual(b64decode(embedded[1]), pdf)
        self.assertNotIn('href="data:application/pdf', html)
        self.assertIn('URL.createObjectURL(new Blob([bytes]', html)
        self.assertIn('Download PDF', html)
        self.assertIn('Open PDF', html)
        self.assertEqual(self.extract(b64decode(embedded[1])), text)
        for value in ("TEST CUSTOMER", "Profile A", "Profile HOLD", "Missing stock", "HOLD",
                      "12.5", "Section L7", "Hinge", "Full-stock profile quantities"):
            self.assertIn(value, text)
            if value not in ("Full-stock profile quantities",):
                self.assertIn(value, html)
        profiles = data["sections"][0][2]
        self.assertEqual(next(r for r in profiles if r[0].startswith("Profile A"))[-1], "9")
        self.assertEqual(next(r for r in profiles if r[0].startswith("Profile HOLD"))[-1], "HOLD")
        self.assertEqual(next(r for r in profiles if r[0].startswith("Missing stock"))[-1], "HOLD")
        for confidential in ("975321", "123456", "56789", "58901", "INTERNAL-Q", "Internal project secret", "99"):
            self.assertNotIn(confidential, text)

    def test_pending_without_profiles_is_explicit(self):
        pack = {"customer":"Test", "lines":[{"geometryVerified": True,"stockPlanPending":True}]}
        text = self.extract(build_supplier_order_pdf(pack))
        self.assertIn("Full-stock profile quantities are pending verification", text)
        self.assertIn("No supplier material quantities", text)
        self.assertNotIn("Full bars", text)

    def test_pdf_failure_leaves_html_and_reports_error(self):
        with patch("WEOS.factory.supplier_order_pdf.render_supplier_order_pdf", side_effect=ValueError("test")):
            html = render_workshop_export(self.pack(), part="order")
        self.assertIn("PDF generation failed", html)
        self.assertIn("Print / Save as PDF", html)
        self.assertIn("Profile A", html)

    def test_native_endpoint_returns_attachment_not_html(self):
        import asyncio
        from WEOS.api.server import api_quote_materials_list
        class Request:
            async def json(self):
                return {"lines":[{"qty":1}], "part":"order", "format":"pdf"}
        with patch("WEOS.factory.materials_list.build_quote_materials_list", return_value=self.pack()) as build:
            response = asyncio.run(api_quote_materials_list(Request()))
        self.assertEqual(response.media_type,"application/pdf")
        self.assertIn("attachment;", response.headers.get("content-disposition"))
        self.assertTrue(response.body.startswith(b"%PDF-"))
        self.assertFalse(build.call_args.kwargs["include_elevations"])

    def test_engine_builds_native_report_with_same_full_stock_quantities(self):
        from WEOS.factory.materials_list import build_quote_materials_list
        line = dict(lineId="W1", product="25mm_prestige", sectionSeries="25mm_prestige",
                    system="sliding", width=1875, height=1465, qty=3,
                    glass="5mm_clear_toughened", colour="white", sellingRate=635.8,
                    saleUnit="sqft", trackCount=2, glassShutters=2, opening="side", mesh=False)
        pack = build_quote_materials_list([line], customer="Synthetic Native Test", include_elevations=False)
        projection = supplier_order_data(pack)
        result = self.extract(build_supplier_order_pdf(pack))
        self.assertIn("Synthetic Native Test", result)
        self.assertIn("Profiles / full stock", result)
        self.assertTrue(any(heading == "Profiles / full stock" and rows for heading, _, rows in projection["sections"]))
        self.assertNotIn("635.8", result)
