from unittest import TestCase
from unittest.mock import patch

from WEOS.factory.live_pricing import live_price

class FastEditorPrice(TestCase):
    def test_sliding_editor_only_uses_one_cost_and_matches_full_quote(self):
        cases=[
            ("35mm_gulf",2,2,2000,2000,"6mm_toughened"),
            ("35mm_prestige",3,3,2000,2000,"dgu_5_12_5"),
            ("40mm_prestige",2,2,2000,2000,"6mm_toughened"),
            ("27mm_domal",2,2,1500,1200,"5mm_toughened"),
            ("29mm_sliding",3,4,2600,1800,"8mm_toughened"),
            ("25mm_prestige",2,2,1500,1600,"6mm_toughened"),
            ("minimul",2,2,1200,1400,"6mm_toughened"),
        ]
        from WEOS.factory.design_cost import compute_design_cost
        for series,tracks,n,w,h,glass in cases:
            with self.subTest(series=series):
                req=dict(product=series,sectionSeries=series,system="sliding",productType="sliding_windows",
                         width=w,height=h,qty=2,trackCount=tracks,glassShutters=n,glass=glass,
                         colour="black",saleUnit="sqft",sellingRate=1050)
                full=live_price(req)
                with patch("WEOS.factory.design_cost.compute_design_cost", wraps=compute_design_cost) as called, \
                     patch("WEOS.factory.project_engine.calculate_line",side_effect=AssertionError("duplicate full job")):
                    fast=live_price({**req,"editorPricingOnly":True})
                    self.assertEqual(called.call_count,1)
                self.assertEqual(fast["designCost"],full["designCost"])
                self.assertEqual(fast["cost"]["total"],full["cost"]["total"])
                self.assertEqual(fast["selling"],full["selling"])
                self.assertEqual(fast["windowUnitWeight"],full["windowUnitWeight"])
