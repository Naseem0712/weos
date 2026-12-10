"""Product listing uses one vendor read, without sharing data between requests."""

from contextvars import copy_context
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch

from WEOS.api.calculate import _build_products_catalog, products_catalog
from WEOS.factory import tenant_catalogue as tenant


class ProductCatalogueBatchTest(TestCase):
    def test_batched_rows_equal_legacy_remain_current_and_preserve_isolation(self):
        shared = products_catalog()
        target, hidden = [r["id"] for r in shared if not r.get("error")][:2]
        catalogues = {
            "A": {
                target: {"id": target, "displayName": "A override", "files": {
                    "product.json": '{"category":"Windows","tagline":"A only"}'
                }},
                hidden: {"id": hidden, "_hidden": True},
            },
            "B": {
                target: {"id": target, "displayName": "B override", "files": {
                    "product.json": '{"category":"Windows","tagline":"B only"}'
                }},
            },
        }

        def list_rows(kind, *, prefix):
            self.assertEqual(kind, "vendor_catalogue")
            self.assertEqual(prefix, tenant._prefix("products"))
            return [
                {"key": prefix + key, "payload": value}
                for key, value in catalogues[tenant.vendor_gst.get()].items()
            ]

        def get_row(key):
            return catalogues[tenant.vendor_gst.get()].get(key.removeprefix(tenant._prefix("products")))

        def in_workspace(gst, fn):
            ctx = copy_context()

            def run():
                tenant.vendor_gst.set(gst)
                return fn()

            return ctx.run(run)

        with TemporaryDirectory() as tmp, patch.dict("os.environ", {"WEOS_DATA_DIR": tmp}), \
            patch.object(tenant, "list_payloads", side_effect=list_rows) as listing, \
            patch.object(tenant, "get_json", side_effect=get_row) as point:
            old = in_workspace("A", _build_products_catalog)
            self.assertGreater(point.call_count, 1)
            print(f"Vendor DB reads per catalogue: {listing.call_count + point.call_count} -> 1")
            point.reset_mock()
            listing.reset_mock()
            current = in_workspace("A", products_catalog)
            self.assertEqual(old, current)
            self.assertNotIn(hidden, {row["id"] for row in current})
            self.assertEqual(listing.call_count, 1)
            point.assert_not_called()

            row = next(r for r in in_workspace("B", products_catalog) if r["id"] == target)
            self.assertEqual(row["tagline"], "B only")
            catalogues["A"][target]["files"]["product.json"] = '{"tagline":"A after edit"}'
            row = next(r for r in in_workspace("A", products_catalog) if r["id"] == target)
            self.assertEqual(row["tagline"], "A after edit")
            self.assertEqual(in_workspace(None, products_catalog), shared)
            self.assertEqual(listing.call_count, 3)
            point.assert_not_called()


if __name__ == "__main__":
    main()
