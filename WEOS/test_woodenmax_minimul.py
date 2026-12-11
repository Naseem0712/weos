"""Public luxury-window estimate remains non-payable; private inputs stay private."""
from unittest import TestCase
from xml.etree import ElementTree

from fastapi.testclient import TestClient
from WEOS.api.main import app
from WEOS.factory.mesh_addon import DEFAULT_MESH_RATES, SQFT_PER_MM2
from WEOS.factory.window_handle_symbol import TOUCH_HANDLE_REVISION, symbol_dimensions
from WEOS.factory.woodenmax_minimul import minimul_public_preview


class MinimulPublic(TestCase):
    def test_default_and_mesh_add_full_opening_at_existing_rate(self):
        w,h=3048,2438.4
        a=minimul_public_preview(width=w,height=h)
        m=minimul_public_preview(width=w,height=h,qty=2,rollingMesh=True)
        self.assertEqual(a["status"],"budget")
        self.assertEqual(a["description"],"MINIMUL Luxury Sliding Window")
        self.assertIn({"label":"Glass","value":"10 mm clear toughened"},m["specifications"])
        self.assertIn(TOUCH_HANDLE_REVISION,m["svg"])
        self.assertEqual(symbol_dimensions("touch")[2:4],(24.0,110.0))
        ElementTree.fromstring(m["svg"])
        self.assertAlmostEqual(m["priceBeforeGst"]["unitPrice"]-a["priceBeforeGst"]["unitPrice"],
                               w*h*SQFT_PER_MM2*DEFAULT_MESH_RATES["rolling"],delta=.02)
        self.assertAlmostEqual(m["priceWithGst"]["amount"],m["priceBeforeGst"]["amount"]*1.18,delta=.011)
        self.assertNotIn("aluminiumCost",m)
        self.assertNotIn("cutSpecs",m)
        self.assertNotIn("designCost",m)
        self.assertEqual(m["serviceScope"],"supply_only")
        self.assertIn("non-payable",str(m["specifications"]))
        self.assertEqual(m["installationGeometry"], dict(trackDepthMm=76, interlockDepthMm=99,
                          fixingDepthMm=175, bottomTrackRecessed=True))
        short = minimul_public_preview(width=1200, height=1200)
        self.assertLess(short["installationGeometry"]["fixingDepthMm"], 175)

    def test_markup_is_shared_and_hardware_is_charged_once_before_markup(self):
        from unittest.mock import patch
        from WEOS.factory import woodenmax_minimul
        original = woodenmax_minimul.compute_design_cost
        for shutters, amount in ((2, 6000), (4, 12000)):
            calc = {}
            def capture(*args, **kwargs):
                calc.update(original(*args, **kwargs))
                return calc

            with patch.object(woodenmax_minimul, "compute_design_cost", side_effect=capture):
                result = minimul_public_preview(width=3048, height=2438.4, glassShutters=shutters)
            package_rows = [h for h in calc["hardware"] if h["unit"] in ("PC","SET")]
            self.assertEqual(sum(h["amount"] for h in package_rows), amount)
            self.assertAlmostEqual(result["priceBeforeGst"]["unitPrice"],
                                   calc["budgetEstimatePerWindow"] * 1.50, delta=.00501)
            self.assertNotIn("hardwareCost", result)

    def test_height_limit_and_invalid_glass(self):
        c=TestClient(app)
        path="/api/public/woodenmax/minimul-preview"
        for height, expected in ((12*304.8,"budget"),(14*304.8,"custom")):
            d=c.post(path,json={"width":16*304.8,"height":height,"glassShutters":4}).json()
            self.assertEqual(d["status"],expected,d)
            if expected=="custom":
                self.assertIsNone(d["priceBeforeGst"])
        self.assertEqual(c.post(path,json={"width":3048,"height":2438,"glass":"dgu_5_12_5"}).status_code,422)
