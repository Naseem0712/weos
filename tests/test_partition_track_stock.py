import unittest

from WEOS.factory.glass_partition_engine import compute_partition, plan_track_stock
from WEOS.factory.woodenmax_telescopic import WoodenMaxTelescopicPreviewBody, telescopic_public_preview


class TrackStockTests(unittest.TestCase):
    def test_equal_cuts_reuse_stock_only_when_full_width_fits(self):
        stock = [8, 10, 12, 15]
        for width_ft, lanes, bars in [
            (5, 2, [(10, 2)]), (5, 3, [(15, 3)]),
            (6, 2, [(12, 2)]), (6, 3, [(12, 2), (8, 1)]),
            (8, 2, [(8, 1), (8, 1)]), (12, 4, [(12, 1)] * 4),
        ]:
            with self.subTest(width_ft=width_ft, lanes=lanes):
                self.assertEqual(plan_track_stock(width_ft * 304.8, lanes, stock), bars)
        self.assertEqual(plan_track_stock(1524.01, 2, stock), [(12, 2)])
        self.assertEqual(plan_track_stock(1524, 2, [8]), [(8, 1), (8, 1)])
        with self.assertRaisesRegex(ValueError, "largest configured stock"):
            plan_track_stock(4572.01, 2, stock)

    def test_workshop_cuts_and_public_quote_use_same_optimized_stock(self):
        base = {
            "partitionConfig": "1+1", "widthMm": 1524, "heightMm": 2438.4, "qty": 2,
            "glassId": "fluted_8_clear", "glassThicknessMm": 8, "colour": "brush_gold",
            "partitionSupplyOnly": True, "saleUnit": "opening",
            "partitionSetup": {"markupPercent": 60},
        }
        native = compute_partition(base)
        track = next(row for row in native["items"] if row["key"] == "track")
        self.assertEqual(track["stockPlan"], [{"stockLengthFt": 10, "trackCuts": 2}])
        self.assertEqual((track["qty"], track["stockCount"], track["amount"], track["totalAmount"]),
                         (10, 1, 1300, 2600))
        cut = next(row for row in native["cuts"] if row["profile"] == "Top track · full width")
        self.assertEqual((cut["length_mm"], cut["quantity"]), (1524, 2))
        self.assertEqual(native["trackCount"], 2)
        public = telescopic_public_preview(WoodenMaxTelescopicPreviewBody(
            width=1524, height=2438.4, configuration="1+1", qty=2, serviceArea="outside_telangana",
        ))
        self.assertEqual(public["supplyAmount"], native["sellingTotal"])
        self.assertTrue(public["trackVerified"])
        self.assertNotIn("stockPlan", public)
