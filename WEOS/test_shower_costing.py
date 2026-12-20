
import unittest
try:
    from WEOS.factory.shower_costing import (
        shower_glass_thickness, shower_hardware_rows, shower_price_totals, shower_stock_glass,
    )
except ModuleNotFoundError as error:
    if error.name not in ('WEOS', 'WEOS.factory', 'WEOS.factory.shower_costing'):
        raise
    from shower_costing import (
        shower_glass_thickness, shower_hardware_rows, shower_price_totals, shower_stock_glass,
    )

class ShowerCostingTests(unittest.TestCase):
    fixed = {"role":"fix"}
    slide = {"role":"sliding"}
    hinge = {"role":"openable"}

    def by_key(self, cfg, panels, frameless=True):
        return {r["key"]: r for r in shower_hardware_rows(cfg, panels, frameless=frameless)}

    def test_frameless_sliding_rates(self):
        for finish, a1, a2, bracket in (
            ("ss_matt",2200,3200,80), ("chrome_matt",2200,3200,80), ("chrome_gloss",2200,3200,None),
            ("gold",3200,4500,150), ("rose_gold",3200,4500,200), ("black",None,None,150),
        ):
            for kit, price in [("A1",a1),("A2",a2)]:
                with self.subTest(finish=finish,kit=kit):
                    rows=self.by_key({"hardwareFinish":finish,"slidingKit":kit}, [self.fixed,self.slide])
                    self.assertEqual(rows["slidingKit"]["amount"],price)
                    self.assertEqual(rows["fixedConnector"]["rate"],bracket)
                    self.assertEqual(rows["fixedConnector"]["qty"],4)
                    self.assertNotIn("hinge",rows)

    def test_hinge_custom_and_set(self):
        rows=self.by_key({"hardwareFinish":"rose_gold_glossy","hingeType":"glass-to-glass",
                          "rates":{"hingePerPc":825,"doorCloserPerDoor":1250,"floorSpringPerDoor":2100},
                          "doorCloser":True, "floorSpring":False,
                          "lock":{"name":"A lock","rate":600},
                          "customHardware":[{"name":"Bracket","qty":2,"rate":90,"basis":"set"},
                                            {"name":"Latch","qty":1,"rate":100,"basis":"door"}]},
                          [self.fixed,self.hinge,self.hinge])
        self.assertEqual((rows["hinge"]["qty"],rows["hinge"]["amount"]), (6,4950))
        self.assertEqual(rows["lock"]["amount"],1200)
        self.assertEqual(rows["doorCloser"]["amount"],2500)
        self.assertNotIn("floorSpring",rows)
        self.assertEqual((rows["customShowerHardware_0"]["qty"],rows["customShowerHardware_1"]["qty"]),(2,2))

    def test_framed_and_fixed_only(self):
        r=self.by_key({"hingeType":"flap"},[self.hinge,self.fixed],False)
        self.assertEqual(set(r),{"hinge"})
        self.assertEqual(r["hinge"]["qty"],3)
        self.assertEqual(r["hinge"]["amount"],2250)
        self.assertEqual(set(self.by_key({"doorCloser":True,"lock":True},[self.fixed,self.fixed])),{"fixedConnector"})

    def test_unknown_and_zero_override(self):
        r=self.by_key({"hardwareFinish":"black","rates":{"slidingKitPerSet":0}},[self.fixed,self.slide])
        self.assertEqual(r["slidingKit"]["amount"],0)
        self.assertFalse(r["slidingKit"]["needsRate"])
        r=self.by_key({},[self.fixed,self.slide,self.slide])
        self.assertTrue(r["slidingKit"]["needsRate"])

    def test_glass_and_stock(self):
        self.assertEqual(shower_glass_thickness({}, frameless=False),8)
        self.assertEqual(shower_glass_thickness({}, frameless=True),10)
        self.assertEqual(shower_glass_thickness({"glassKind":"ready nano"}, frameless=False),10)
        self.assertEqual(shower_glass_thickness({"glassThicknessMm":12,"glassTreatment":"nano coating"}, frameless=True),12)
        with self.assertRaises(ValueError):
            shower_glass_thickness({"glassKind":"ready nano","glassThicknessMm":12},frameless=True)
        with self.assertRaises(ValueError):
            shower_glass_thickness({"glassThicknessMm":8},frameless=True)
        stock=shower_stock_glass({"widthMm":915,"heightMm":2100,"glassHeightMm":1000})
        self.assertAlmostEqual(stock["stockWidthMm"],1066.8)
        self.assertAlmostEqual(stock["stockAreaSqft"],28)
        self.assertEqual(stock["heightMm"],1000)
        with self.assertRaises(ValueError):
            shower_stock_glass({"widthMm":1900,"heightMm":1000})
        with self.assertRaises(ValueError):
            shower_stock_glass({"widthMm":900,"heightMm":2480})

    def test_totals_and_unpriced(self):
        rows=list(self.by_key({},[self.fixed,self.slide]).values())
        cfg={"saleUnit":"set","qty":2,"rates":{"labourPerSqft":100,"installationPerSet":1000},"includeInstallation":True}
        price=shower_price_totals(cfg,rows,area_sqft=20,extras_total=100)
        self.assertEqual(price["hardwareSubtotal"],2520)
        self.assertEqual(price["costTotal"],11240)
        self.assertEqual(price["sellingTotal"],11240)
        self.assertEqual(price["sellingPerUnit"],5620)
        manual=shower_price_totals({"qty":2,"saleUnit":"sqft","sellingRate":550},rows,area_sqft=20)
        self.assertEqual(manual["sellingTotal"],22000)
        unknown=self.by_key({"lock":True},[self.fixed,self.slide])
        price=shower_price_totals({},list(unknown.values()),area_sqft=20)
        self.assertEqual(price["missingRateKeys"],["lock"])
        self.assertIsNone(price["costTotal"])
        self.assertIsNone(price["sellingTotal"])

if __name__=="__main__":
    unittest.main()
