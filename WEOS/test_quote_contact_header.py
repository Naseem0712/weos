from tempfile import TemporaryDirectory
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import fitz
from PIL import Image

from WEOS.factory.pdf_engine import build_customer_pdf_bytes
from WEOS.factory.marqt_pdf import MARGIN


class QuoteContactHeaderTests(TestCase):
    def _cover(self, **branding):
        template = {"kind": "customer", "branding": {"companyName": "Example Fabrication"}}
        with patch("WEOS.factory.template_pdf.load_template", return_value=template), patch(
            "WEOS.factory.company_store.company_branding", return_value=branding
        ):
            pdf = build_customer_pdf_bytes({
                "companyGst": "fixture-workspace",
                "customer": "Example Customer",
                "description": "Custom description.",
                "terms": "Custom payment terms.",
            })
        doc = fitz.open(stream=pdf, filetype="pdf")
        self.addCleanup(doc.close)
        return doc[0]

    def test_contact_labels_are_bold_and_values_are_not(self):
        cover = self._cover(
            address="12 Example Road, Hyderabad", phone="+91 90000 00000",
            email="quote@example.com", website="www.example.com", gstNo="36ABCDE1234F1Z9",
        )
        spans = [s for b in cover.get_text("dict")["blocks"] if "lines" in b
                 for row in b["lines"] for s in row["spans"]]
        for label in ("Address:", "Phone:", "Email:", "Website:", "GSTIN:"):
            span = next(s for s in spans if s["text"].strip() == label)
            self.assertTrue(span["flags"] & 16, label)
        tax_id = next(s for s in spans if s["text"].strip() == "36ABCDE1234F1Z9")
        self.assertFalse(tax_id["flags"] & 16)
        self.assertIn("Custom description.", cover.get_text())

    def test_long_contact_details_wrap_beside_logo_and_skip_empty_fields(self):
        with TemporaryDirectory() as tmp:
            logo = Path(tmp) / "logo.png"
            Image.new("RGB", (600, 275), "#192d49").save(logo)
            cover = self._cover(
                logoPath=str(logo),
                address="Building 12, " + "Long industrial estate address, " * 5 + "Hyderabad",
                email="fabrication.quotation.department@" + "verylongdomainname" * 4 + ".example",
                website="https://www.example.com/" + "architectural-systems-" * 9,
                taxId="XX-123456",
            )
        content = cover.get_text()
        self.assertNotIn("Phone:", content)
        self.assertNotIn("GSTIN:", content)
        for label in ("Address:", "Email:", "Website:", "Tax ID:"):
            self.assertIn(label, content)
        customer_y = cover.search_for("EXAMPLE CUSTOMER")[0].y0
        text_rects = [fitz.Rect(w[:4]) for w in cover.get_text("words") if w[1] < customer_y - 2]
        self.assertTrue(all(r.x1 <= cover.rect.width - MARGIN + 1 for r in text_rects))
        self.assertLess(cover.search_for("XX-123456")[0].y1, customer_y)
