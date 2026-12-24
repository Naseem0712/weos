"""Verify new editor validation while preserving historical calculation behavior."""
from unittest import TestCase
from WEOS.factory.layout_options import validate_sliding_fixed_input, normalize_fixed_shutters
from WEOS.api.main import app
from fastapi.testclient import TestClient

class FixedDraftValidation(TestCase):
    def test_validation_and_legacy_normalization(self):
        for raw in (None, "", "1", "2", "1,2", "1;2", [1,2]):
            validate_sliding_fixed_input(raw, 2)
        for raw in ("0","3","1,2,3,4,5,8","1.5","nonsense","1,"):
            with self.assertRaises(ValueError):
                validate_sliding_fixed_input(raw, 2)
        # Old quotations remain readable and are not silently rewritten.
        self.assertEqual(normalize_fixed_shutters("1,2,3,4,5,8", 2), [0,1])

    def test_interactive_live_api(self):
        line = dict(product="25mm_prestige",sectionSeries="25mm_prestige",
                    system="sliding",width=1875,height=1465,qty=3,
                    glass="5mm_clear_toughened",colour="white",glassShutters=2,
                    trackCount=2,mesh=False,editorPricingOnly=True)
        client = TestClient(app)
        costs=[]
        for fixed in ("","1","1,2"):
            response=client.post("/api/quote/live",json=dict(line,fixShutters=fixed))
            self.assertEqual(response.status_code,200,response.text[:600])
            costs.append(response.json()["designCost"]["total"])
        self.assertGreater(costs[0],costs[1])
        self.assertGreater(costs[1],costs[2])
        future=client.post("/api/quote/live",json=dict(line,fixShutters="1,2,3,4,5,8"))
        self.assertEqual(future.status_code,422)
        legacy=client.post("/api/quote/live",json=dict(line,editorPricingOnly=False,fixShutters="1,2,3,4,5,8"))
        self.assertEqual(legacy.status_code,200)
        self.assertEqual(legacy.json()["designCost"]["total"],costs[2])
