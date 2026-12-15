from unittest import TestCase

from WEOS.factory.special_commercial import special_commercial


class SpecialCommercialTest(TestCase):
    def test_gate_per_kg_uses_verified_metal_and_counts_qty_once(self):
        q = {"qty": 2, "areaSft": 20, "weight": {"totalKg": 120},
             "cuts": [{"pieces": 3, "usedKg": 60}],
             "cost": {"total": 6000, "factoryReady": True}}
        c = special_commercial(q, {"saleUnit": "kg", "markupPercent": 25}, "gate")
        self.assertEqual((c["unitWeightKg"], c["weightScope"], c["billableQty"]), (60, "metal", 120))
        self.assertEqual((c["costPerUnit"], c["sellingRate"], c["sellingAmount"], c["marginAmount"]),
                         (50, 62.5, 7500, 1500))
        q["cuts"].append({"pieces": 1, "usedKg": None})
        blocked = special_commercial(q, {"saleUnit": "kg", "sellingRate": 65}, "gate")
        self.assertIsNone(blocked["sellingAmount"])
        self.assertIsNone(blocked["billableQty"])
        self.assertIn("Weight unavailable", blocked["errors"][0])
        c = special_commercial(q, {"saleUnit": "sqft", "sellingRate": 200}, "gate")
        self.assertEqual((c["billableQty"], c["sellingAmount"]), (40, 8000))

    def test_shower_manual_markup_and_one_time_package(self):
        partition = {"qty": 3, "partitionConfig": "1+1", "areaSqft": 10,
                     "costTotal": 7750, "packageCost": 1750, "costComplete": True,
                     "windowUnitWeight": {"totalKg": 40}}
        c = special_commercial(partition, {"saleUnit": "opening", "manualRatePerUnit": 3000}, "shower")
        self.assertEqual((c["billableQty"], c["sellingAmount"]), (3, 10750))
        c = special_commercial(partition, {"saleUnit": "kg", "markupPercent": 50}, "shower")
        self.assertEqual((c["billableQty"], c["sellingAmount"], c["weightScope"]),
                         (120, 11625, "estimated_assembly"))
        c = special_commercial(partition, {"saleUnit": "sqft"}, "shower")
        self.assertIsNone(c["sellingAmount"])
        standard = {"qty": 3, "areaSqft": 20, "bomTotal": 1000, "extrasTotal": 100}
        c = special_commercial(standard, {"saleUnit": "pc", "sellingRate": 1200}, "shower")
        self.assertEqual((c["costTotal"], c["sellingAmount"], c["billableQty"]), (2800, 3700, 3))
        self.assertIsNone(special_commercial(standard, {"saleUnit": "kg", "sellingRate": 50},
                                             "shower")["sellingAmount"])

    def test_saved_manual_partition_never_bills_package_twice(self):
        from WEOS.factory.special_commercial import apply_special_commercial, merge_special_inputs
        q = {"qty": 2, "partitionConfig": "1+1", "widthMm": 1200, "heightMm": 2100,
             "costTotal": 6200, "packageCost": 1200, "costComplete": True}
        cfg = {"commercialPricing": True, "saleUnit": "opening", "sellingRate": 7000}
        price = special_commercial(q, cfg, "shower")
        saved = apply_special_commercial({}, price)
        # Sale shown to the customer includes the one-time package; the
        # stored manual input must not become the marked-up effective rate.
        self.assertEqual(saved["sellingRate"], 7600)
        self.assertEqual(saved["specialInputRate"], 7000)
        self.assertEqual(special_commercial(q, merge_special_inputs(dict(cfg), saved), "shower"), price)

    def test_cannot_manually_price_an_impossible_fill(self):
        q = {"qty": 1, "areaSft": 20, "patternFits": False,
             "cost": {"total": 6000, "factoryReady": False}}
        c = special_commercial(q, {"saleUnit": "opening", "sellingRate": 8000}, "gate")
        self.assertIsNone(c["sellingAmount"])
        self.assertIn("does not fit", c["errors"][0])
