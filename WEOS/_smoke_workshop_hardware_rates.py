"""Database seed and workspace rate edits for fabrication hardware."""
import unittest

from fastapi.testclient import TestClient
from WEOS.api.server import app
from WEOS.db.durable_store import get_json
from WEOS.factory.tenant_catalogue import vendor_gst
from WEOS.factory.workshop_hardware_rates import DB_PREFIX, ID_PREFIX, seed_workshop_hardware_defaults, workshop_rate


class WorkshopHardwareRates(unittest.TestCase):
    def test_catalogue_quotes_read_current_scoped_rate_after_seed(self):
        seed_workshop_hardware_defaults()
        self.assertEqual(get_json(DB_PREFIX+ID_PREFIX+"sliding_cleat")["rate"], 20)
        row = ID_PREFIX+"casement_cleat"
        with TestClient(app) as client:
            self.assertFalse(any(r["id"].startswith(ID_PREFIX)
                                 for r in client.get("/api/hardware/library").json()["hardware"]))
            def register(gst):
                response=client.post("/api/company/workspace/open", json={
                    "gstNo":gst, "name":"Synthetic Fabricator", "companyName":"Synthetic Fabricator",
                    "email":"vendor@example.test", "pin":"1234", "create":True,
                })
                self.assertEqual(response.status_code, 200)
                return {"X-WEOS-Session":response.json()["sessionToken"]}
            a="36HHHHH0000H1Z1"
            h1=register(a)
            h2=register("36IIIIIA000I1Z1")
            result=client.patch("/api/hardware/library/"+row+"/rate", json={"rate":62.5}, headers=h1)
            self.assertEqual(result.status_code, 200)
            seed_workshop_hardware_defaults()
            for headers, expected in ((h1,62.5),(h2,45)):
                result=client.get("/api/hardware/library", headers=headers)
                found=next(h for h in result.json()["hardware"] if h["id"]==row)
                self.assertTrue(found["editableRate"])
                self.assertEqual(found["rate"],expected)
            role=vendor_gst.set(a)
            try:
                self.assertEqual(workshop_rate("casement_cleat"),62.5)
            finally:
                vendor_gst.reset(role)
            self.assertEqual(workshop_rate("casement_cleat"),45)
