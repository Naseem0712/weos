"""Live website prices re-read durable WEOS inputs and ignore other vendors."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient
from WEOS.api.main import app
from WEOS.factory import tenant_catalogue
from WEOS.factory.glass_catalogue import get_glass, save_glass
from WEOS.factory.hardware_catalogue import get_hardware, save_hardware
from WEOS.factory.product_loader import product_dir
from WEOS.factory.woodenmax_rate_source import WOODENMAX_CATALOGUE_GST as OWNER

OTHER = "27AAAPA0000A1ZA"
RAIL = "hw_accessory_track_rail_aluminium_270"


class WoodenMaxRateSyncTest(TestCase):
    def test_owner_saves_update_public_rate_without_deploy_or_workspace_session(self):
        records = {}
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.enterContext(patch.object(tenant_catalogue, "data_dir", return_value=Path(scratch.name)))
        self.enterContext(patch.object(tenant_catalogue, "get_json", side_effect=records.get))
        self.enterContext(patch.object(tenant_catalogue, "list_payloads", side_effect=lambda kind, prefix: [
            {"key":key, "payload":v} for key,v in records.items() if key.startswith(prefix)
        ]))
        def write(key, kind, data):
            records[key] = data
            return True
        self.enterContext(patch.object(tenant_catalogue, "put_json", side_effect=write))
        self.enterContext(patch("WEOS.factory.company_store.gst_for_session_token", side_effect=lambda value: OWNER if value == "owner-fixture" else OTHER))
        client = TestClient(app)

        def price(page="domal-window-price", glass="8mm_toughened", market="IN", with_session=False):
            response = client.post("/api/public/woodenmax/window-preview", json={
                "page":page, "width":1219.2, "height":1219.2, "qty":1, "market":market,
                "glass":glass, "finish":"black"
            }, headers={"X-WEOS-Session":"fixture"} if with_session else {})
            self.assertEqual(response.status_code, 200, response.text[:150])
            data = response.json()
            self.assertNotIn("designCost", data)
            self.assertNotIn("costIssues", data)
            return data["priceBeforeGst"]["unitPrice"]

        domal = price()
        abroad = price(market="AE")
        s29 = price("aluminium-sliding-window")
        s35_dgu = price("system-sliding-window-price", "dgu_5_8_5")
        base_dir = product_dir("27mm_domal")
        files = {str(path.relative_to(base_dir)):path.read_text(encoding="utf-8")
                 for path in base_dir.rglob("*.json")}
        saved_product = json.loads(files["product.json"])
        token = tenant_catalogue.vendor_gst.set(OTHER)
        try:
            spec = get_glass("8mm_toughened")
            save_glass({**spec, "rate":9000})
            tenant_catalogue.write("products", "27mm_domal", {"id":"27mm_domal","files":files.copy()})
        finally:
            tenant_catalogue.vendor_gst.reset(token)
        self.assertEqual(price(with_session=True),domal)
        denied = client.patch("/api/glass/library/8mm_toughened/rate", json={"rate":1})
        self.assertEqual(denied.status_code,401)

        token = tenant_catalogue.vendor_gst.set(OWNER)
        try:
            costing = saved_product["setup"]["sliding"]["costing"]
            costing.update(labourPerSft=95, installationPerSft=20)
            files["product.json"] = json.dumps(saved_product)
            tenant_catalogue.write("products", "27mm_domal", {"id":"27mm_domal","files":files.copy()})
        finally:
            tenant_catalogue.vendor_gst.reset(token)
        self.assertAlmostEqual(price() - domal, 15*16*1.5, delta=.03)
        self.assertAlmostEqual(price(market="AE") - abroad, 15*16*1.5, delta=.03)
        self.assertEqual(price("aluminium-sliding-window"),s29)

        before = price()
        seated = price("aluminium-sliding-window")
        token = tenant_catalogue.vendor_gst.set(OWNER)
        try:
            rail = get_hardware(RAIL)
            response = client.patch(f"/api/hardware/library/{RAIL}/rate", json={"rate":rail["rate"]-20},
                                    headers={"X-WEOS-Session":"owner-fixture"})
            self.assertEqual(response.status_code, 200, response.text)
        finally:
            tenant_catalogue.vendor_gst.reset(token)
        self.assertEqual(price(), before)  # Domal has no separate rail.
        self.assertAlmostEqual(price("aluminium-sliding-window") - seated, -20*8*1.5, delta=.03)

        before = price()
        token = tenant_catalogue.vendor_gst.set(OWNER)
        try:
            glass = get_glass("8mm_toughened")
            save_glass({**glass, "rate":glass["rate"]+15})
            response = client.patch("/api/glass/library/dgu_5_8_5/rate", json={"rate":1500},
                                    headers={"X-WEOS-Session":"owner-fixture"})
            self.assertEqual(response.status_code, 200, response.text)
        finally:
            tenant_catalogue.vendor_gst.reset(token)
        self.assertGreater(price(),before)
        self.assertGreater(price("system-sliding-window-price", "dgu_5_8_5"),s35_dgu)
        self.assertEqual(price(with_session=True),price())

        before = price()
        token = tenant_catalogue.vendor_gst.set(OWNER)
        try:
            track = saved_product["setup"]["sliding"]["trackOptions"][0]
            def bump(node):
                if isinstance(node, dict):
                    if node.get("name") == "2 track" and node.get("rateUnit") == "kg":
                        node["rate"] += 25
                        node["coatingCost"] += 1
                        return
                    for v in node.values(): bump(v)
                if isinstance(node, list):
                    for v in node: bump(v)
            bump(track)
            files["product.json"] = json.dumps(saved_product)
            tenant_catalogue.write("products", "27mm_domal", {"id":"27mm_domal","files":files.copy()})
        finally:
            tenant_catalogue.vendor_gst.reset(token)
        self.assertGreater(price(),before)

    def test_casement_plural_series_costing_uses_owner_inputs(self):
        from WEOS.factory.woodenmax_rate_source import service_rates
        p = {"productType":"casements", "setup":{"casement":{"costing":{
            "labourPerSft":138, "installationPerSft":28
        }}}}
        base = {"labourPerSft":120, "installationPerSft":30}
        self.assertEqual(service_rates(p, base, market="IN"),
                         {"labourPerSft":138, "installationPerSft":28})
        self.assertEqual(service_rates(p, base, market="AE"),
                         {"labourPerSft":138, "installationPerSft":0})
