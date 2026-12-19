from contextlib import contextmanager
from unittest import TestCase
from unittest.mock import patch

from WEOS.api.server import api_admin_meta
from WEOS.factory.product_brand import product_brand_for_read, product_brand_for_write
from WEOS.factory.tenant_catalogue import vendor_gst

@contextmanager
def workspace(gst):
    token = vendor_gst.set(gst)
    try:
        yield
    finally:
        vendor_gst.reset(token)

class ProductBrandScope(TestCase):
    def test_vendor_defaults_and_no_shared_owner_brands(self):
        with workspace("vendor"), patch("WEOS.factory.platform_usage.owner_gst", return_value="owner"), patch(
            "WEOS.factory.company_store.load_company_by_gst", return_value={"companyName": "Acme Frames"}
        ), patch("WEOS.factory.product_brand.read", side_effect=lambda kind, pid: {} if pid == "shared" else {"id":pid}):
            self.assertEqual(api_admin_meta()["brands"], ["Acme Frames"])
            self.assertEqual(api_admin_meta()["defaultBrand"], "Acme Frames")
            self.assertTrue(api_admin_meta()["canEnterCustomBrand"])
            for brand in (None, "AlluKraft™", "Wooden Max", "marqt"):
                self.assertEqual(product_brand_for_write(brand), "Acme Frames")
                self.assertEqual(product_brand_for_read("owned", brand), "Acme Frames")
            self.assertEqual(product_brand_for_read("shared", "Shared Manufacturing"), "Acme Frames")
            self.assertEqual(product_brand_for_write("  Westline Own Brand  "), "Westline Own Brand")
            self.assertEqual(product_brand_for_read("owned", "Westline Own Brand"), "Westline Own Brand")

    def test_owner_and_global_keep_existing_options(self):
        for gst in (None, "owner"):
            with workspace(gst), patch("WEOS.factory.platform_usage.owner_gst", return_value="owner"):
                self.assertIn("woodenmax", api_admin_meta()["brands"])
                self.assertFalse(api_admin_meta()["canEnterCustomBrand"])
                self.assertEqual(product_brand_for_write(None), "woodenmax")
                self.assertEqual(product_brand_for_read("shared", "allkraft"), "allkraft")

    def test_registered_company_name_is_not_removed_by_legacy_filter(self):
        with workspace("vendor"), patch("WEOS.factory.platform_usage.owner_gst", return_value="owner"), patch(
            "WEOS.factory.company_store.load_company_by_gst",
            return_value={"companyName": "WoodenMax Architectural Elements"},
        ):
            self.assertEqual(api_admin_meta()["brands"], ["WoodenMax Architectural Elements"])
            self.assertEqual(product_brand_for_write("allkraft"), "WoodenMax Architectural Elements")

    def test_anonymous_http_metadata_does_not_reveal_owner_defaults(self):
        from fastapi.testclient import TestClient
        from WEOS.api.server import app
        r = TestClient(app).get("/api/admin/meta")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["brands"], [])
        self.assertEqual(r.json()["defaultBrand"], "")
