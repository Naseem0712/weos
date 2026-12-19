import os
import unittest
from io import BytesIO
from unittest.mock import patch

from pypdf import PdfReader

from WEOS.factory.marqt_pdf import _draw_catalogue_icon, render_marqt_pdf
from WEOS.factory.tenant_catalogue import vendor_gst

OWNER = "36ABCDE1234F1Z5"
VENDOR = "36FGHIJ1234K1Z5"
LABELS = ("Windows", "Pergolas", "Railings", "Grills", "Louvers", "Shower Partitions")


class QuoteCatalogueIconsTest(unittest.TestCase):
    def _pdf(self, scope, company, brand="marqt"):
        token = vendor_gst.set(scope)
        try:
            with (patch.dict(os.environ, {"WEOS_PLATFORM_OWNER_GST": OWNER}),
                  patch("WEOS.factory.marqt_pdf._draw_catalogue_icon", wraps=_draw_catalogue_icon) as icon):
                blob = render_marqt_pdf({}, {"companyGst": company, "brand":brand,
                                            "customer": "Synthetic quote", "quoteNumber": "ICON-SAMPLE", "lines":[]})
            return blob, [args[0][1] for args in icon.call_args_list]
        finally:
            vendor_gst.reset(token)

    def test_only_owner_quote_gets_icons_and_preserves_all_links(self):
        owner, names = self._pdf(OWNER, OWNER)
        self.assertEqual(names, list(LABELS))
        vendor, names = self._pdf(VENDOR, VENDOR, "allukraft")
        self.assertEqual(names, [])
        def links(blob):
            p = PdfReader(BytesIO(blob)).pages[-1]
            self.assertIn("Explore our product ranges", p.extract_text())
            for label in LABELS:
                self.assertIn(label, p.extract_text())
            return [anno.get_object()["/A"]["/URI"] for anno in p.get("/Annots", [])]
        self.assertEqual(len(links(owner)),6)
        self.assertEqual(links(owner),links(vendor))

    def test_missing_scope_and_mismatched_workspace_cannot_show_icons(self):
        for scope, company in ((None,OWNER),(VENDOR,OWNER),(OWNER,VENDOR),(OWNER,None)):
            with self.subTest(scope=scope,company=company):
                self.assertEqual(self._pdf(scope,company)[1],[])
