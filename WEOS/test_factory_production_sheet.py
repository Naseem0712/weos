import shutil
import subprocess
from unittest import TestCase, skipUnless
from unittest.mock import patch

from fastapi.testclient import TestClient

from WEOS.api.server import app
from WEOS.factory.pdf_engine import build_factory_pdf_bytes


def extract(pdf):
    assert pdf.startswith(b"%PDF")
    return subprocess.run(["pdftotext", "-layout", "-", "-"], input=pdf, capture_output=True,
                          check=True).stdout.decode().strip()


@skipUnless(shutil.which("pdftotext"), "PDF text extraction requires poppler")
class FactorySheetTest(TestCase):
    def test_real_cart_route_keeps_each_drawing_and_cuts_with_the_correct_opening(self):
        line = dict(product="35mm_gulf", sectionSeries="35mm_gulf", system="sliding",
                    width=1500, height=1200, qty=2, glass="6mm_toughened", trackCount=2,
                    glassShutters=2, colour="matt_black")
        shower = dict(showerDesigner=True, halfWall=True, halfWallWidthMm=800, halfWallHeightMm=1050,
                      widthMm=1600, heightMm=2100, qty=1, operation="hinged", frameKind="profile",
                      glassThicknessMm=8, outerChokhat=True, verticalProfile="16×45 mm slim",
                      colour="matt_black", chokhat="Slim Chokhat")
        cart = dict(customer="Synthetic customer", customerAddress="18 Sample Lane, Hyderabad",
                    quotationId="SHOP-126", lines=[
                        dict(line, lineId="GL1", locationName="Kitchen"),
                        dict(line, lineId="GL2", locationName="Bedroom", width=1200, height=1000, qty=1),
                        dict(lineId="SH1", product="shower_partition", productType="shower_partition",
                             locationName="Bath", width=1600, height=2100, qty=1, options={"shower": shower}),
                   ])
        with patch("WEOS.factory.company_store.gst_for_session_token", return_value="36ABCDE1234F1Z9"):
            response = TestClient(app).post("/api/quote/cart-pdf/factory", json=cart,
                                            headers={"X-WEOS-Session": "synthetic"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"],"private, no-store")
        text = extract(response.content)
        self.assertNotIn("₹",text)
        a,b,c = text.split("\f")
        for p in (a,b,c):
            for word in ("SHOP-126","Synthetic customer","18 Sample Lane","Design preview"):
                self.assertIn(word, p)
        self.assertIn("38.75 sq ft total",a)
        self.assertIn("Head (top track) + Sill (bottom track)",a)
        self.assertIn("2 pcs x 1448 mm",a)
        self.assertIn("4 pcs x 686 mm",a)
        self.assertIn("HOLD - bottom rail",a)
        self.assertNotIn("Bedroom",a)
        self.assertIn("Bedroom",b)
        self.assertIn("2 pcs x 1148 mm",b)
        self.assertIn("Lock / handle",b)
        self.assertIn("Slim Chokhat",c)
        self.assertIn("767 x 2063 mm",c)
        self.assertIn("777 x 1027 mm",c)

    def test_different_members_are_not_combined_and_order_header_is_explicit(self):
        line = dict(width=1100, height=1200, qty=1, product="sample",
                    designCost={"profiles":[
                      {"catalogueName":"Profile A","use":"track_top","lengthM":1.2,"pcs":1,"ends":"90°"},
                      {"catalogueName":"Profile A","use":"track_bottom","lengthM":1.3,"pcs":1,"ends":"90°"},
                      {"catalogueName":"Profile B","use":"shutter_top","lengthM":.6,"pcs":2,"ends":"90°"},
                      {"catalogueName":"Profile C","use":"shutter_bottom","lengthM":.6,"pcs":2,"ends":"45°"},
                    ]})
        text = extract(build_factory_pdf_bytes(dict(customer="Sample", orderNumber="ORDER-12",
                                                    orderDate="2026-12-20", lines=[line])))
        self.assertIn("Order no.: ORDER-12", text)
        self.assertIn("Order date: 20-12-2026", text)
        self.assertIn("1 pcs x 1200 mm", text)
        self.assertIn("1 pcs x 1300 mm", text)
        self.assertNotIn("Head (top track) + Sill (bottom track)", text)
        self.assertIn("Profile B",text)
        self.assertIn("Profile C",text)
