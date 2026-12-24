from unittest import TestCase
from unittest.mock import patch

from WEOS.factory import tenant_catalogue as cat


class TestExportCatalogueReads(TestCase):
    def test_memo_is_export_and_tenant_scoped(self):
        token = cat.vendor_gst.set("DEMO_FIRST")
        try:
            @cat.memoize_export_catalogue_reads
            def render():
                first = cat.read("products", "same")
                first["nested"][0] = "mutated"
                self.assertEqual(cat.read("products", "same")["nested"], ["DEMO_FIRST"])
                other = cat.vendor_gst.set("DEMO_SECOND")
                try:
                    self.assertEqual(cat.read("products", "same")["nested"], ["DEMO_SECOND"])
                    self.assertEqual(cat.read("products", "same")["nested"], ["DEMO_SECOND"])
                finally:
                    cat.vendor_gst.reset(other)

            def fake_get(key):
                return {"nested": [key.split(":")[1]]}

            with patch.object(cat, "get_json", side_effect=fake_get) as db:
                render()
                self.assertEqual(db.call_count, 2)
                render()
                self.assertEqual(db.call_count, 4)
                self.assertEqual(cat.read("products", "same")["nested"], ["DEMO_FIRST"])
                self.assertEqual(db.call_count, 5)
        finally:
            cat.vendor_gst.reset(token)

    def test_nested_scope_reuses_reads_and_later_exports_refresh(self):
        token = cat.vendor_gst.set("DEMO")
        try:
            @cat.memoize_export_catalogue_reads
            def inner():
                return cat.read("products", "P")
            @cat.memoize_export_catalogue_reads
            def outer():
                return cat.read("products", "P"), inner()
            with patch.object(cat, "get_json", side_effect=[{"rate": 10}, {"rate": 11}]) as db:
                self.assertEqual(outer(), ({"rate": 10}, {"rate": 10}))
                self.assertEqual(outer(), ({"rate": 11}, {"rate": 11}))
                self.assertEqual(db.call_count, 2)
        finally:
            cat.vendor_gst.reset(token)
