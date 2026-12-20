"""Independent shower side contract tests through the public quote and drawing engines."""
import unittest
from xml.etree import ElementTree

from WEOS.factory.shower_engine import compute_shower, shower_svg


def panel(role,w,**extra):
    return dict(role=role,widthMm=w,**extra)


def cfg(*runs,**extra):
    return {"showerDesigner":True,"shape":"L" if len(runs)==2 else "straight",
            "heightMm":2100,"frameKind":"profile","handle":False,
            "showerRuns":list(runs),**extra}


def items(q):
    return {item["key"]:item for item in q["items"]}


class ShowerRunTests(unittest.TestCase):
    def test_wall_return_and_hinged_front_width_derived(self):
        spec=cfg(dict(panels=[panel("fix",850),panel("openable",650)]),
                 dict(panels=[panel("fix",900)],wallHeightMm=1050),
                 widthMm=9999,depthMm=9999,butterflyTier="normal",hingeType="butterfly")
        q=compute_shower(spec)
        self.assertEqual((q["widthMm"],q["heightMm"],q["depthMm"]),(1500,2100,900))
        self.assertEqual((q["panels"][2]["heightMm"],q["panels"][2]["sillMm"]),(1050,1050))
        self.assertEqual(items(q)["hinge"]["qty"],3)
        self.assertEqual(items(q)["mitreConnector"]["qty"],14)
        self.assertEqual(items(q)["mitreConnector"]["rate"],100)
        self.assertEqual([m["lengthMm"] for m in q["showerRuns"][1]["outerFrameMembers"] if m["role"]=="Left jamb"],[1050])
        for for_pdf in (False,True):
            svg=shower_svg(spec,quote=q,for_pdf=for_pdf)
            tree=ElementTree.fromstring(svg)
            for rule in tree.iter("{http://www.w3.org/2000/svg}line"):
                if rule.get("y1")==rule.get("y2")=="475.000":
                    self.assertLess(float(rule.get("x2")),640)
            self.assertIn("Return elevation",svg)
            self.assertIn("Existing wall",svg)
            self.assertIn("Top view / plan",svg)

    def test_mixed_sides_keep_both_hardware_types_and_one_track(self):
        spec=cfg(dict(panels=[panel("fix",900),panel("openable",650)]),
                 dict(panels=[panel("sliding",700,direction="right"),panel("fix",700)]))
        q=compute_shower(spec)
        self.assertEqual(q["operation"],"mixed")
        self.assertEqual(q["showerRuns"][0]["trackLengthMm"],0)
        self.assertEqual(q["showerRuns"][1]["trackLengthMm"],1400)
        self.assertAlmostEqual(items(q)["track"]["qty"],1400/304.8,places=4)
        self.assertEqual(items(q)["hinge"]["qty"],3)
        self.assertEqual(items(q)["giConnector"]["qty"],4)
        # Three rectangular framed non-sliding leaves plus one wall jamb/head corner.
        self.assertEqual(items(q)["mitreConnector"]["qty"],13)
        self.assertFalse(q["showerRuns"][1]["outerChokhat"])

    def test_corner_doors_and_frontal_lift(self):
        spec=cfg(dict(panels=[panel("openable",820,hingeSide="left")],bottomGapMm=60),
                 dict(panels=[panel("openable",700,hingeSide="right")]),returnSide="right")
        q=compute_shower(spec)
        self.assertEqual([(p["sillMm"],p["heightMm"]) for p in q["panels"]],[(60,2040),(0,2100)])
        self.assertEqual(items(q)["hinge"]["qty"],6)
        self.assertEqual(q["showerRuns"][0]["outerFrameMembers"][1]["side"],"left")
        self.assertEqual(q["showerRuns"][1]["outerFrameMembers"][1]["side"],"right")

    def test_sliding_wall_and_all_sliding(self):
        q=compute_shower(cfg(dict(panels=[panel("sliding",750,direction="left")])))
        run=q["showerRuns"][0]
        self.assertEqual((run["widthMm"],run["trackLengthMm"],run["trackStartMm"]),(750,1500,-750))
        self.assertNotIn("mitreConnector",items(q))
        q=compute_shower(cfg(dict(panels=[panel("sliding",650,direction="right"),panel("sliding",700,direction="left")])))
        self.assertEqual(q["showerRuns"][0]["trackCount"],2)
        self.assertAlmostEqual(items(q)["track"]["qty"],2700/304.8,places=4)

    def test_frameless_catalogue_honest_multi_side_kits(self):
        side=dict(panels=[panel("fix",730),panel("sliding",670,direction="left")])
        q=compute_shower(cfg(side,side,frameKind="frameless"))
        self.assertEqual(items(q)["slidingKit"]["qty"],2)
        self.assertEqual(items(q)["slidingKit"]["rate"],2200)
        self.assertNotIn("track",items(q))
        self.assertNotIn("mitreConnector",items(q))
        q=compute_shower(cfg(dict(panels=[panel("sliding",750)]),frameKind="frameless"))
        self.assertIsNone(items(q)["slidingKit"]["rate"])
        self.assertIsNone(q["sellingTotal"])

    def test_no_masonry_door_and_no_bad_rail_direction(self):
        with self.assertRaisesRegex(ValueError,"Only fixed glass"):
            compute_shower(cfg(dict(panels=[panel("openable",750)],wallHeightMm=850)))
        with self.assertRaisesRegex(ValueError,"cannot move"):
            compute_shower(cfg(dict(panels=[panel("sliding",750,direction="left"),panel("fix",750)])))
        with self.assertRaisesRegex(ValueError,"at least the door width"):
            compute_shower(cfg(dict(panels=[panel("sliding",750)],trackExtensionMm=600)))

    def test_legacy_framed_shower_fixed_and_hinged_use_default_mitres(self):
        quote=compute_shower(dict(showerDesigner=True,heightMm=2100,widthMm=1600,doorWidthMm=650,
                                  operation="hinged",frameKind="profile",handle=False))
        self.assertEqual(items(quote)["mitreConnector"]["qty"],10)
        self.assertEqual(items(quote)["mitreConnector"]["rate"],100)

    def test_mitre_override_is_separate_from_sliding_gi(self):
        q=compute_shower(cfg(dict(panels=[panel("fix",750),panel("sliding",750,direction="left")]),
                             rates={"mitreConnectorPerPc":117,"giConnectorPerPc":42}))
        self.assertEqual(items(q)["mitreConnector"]["qty"],4)
        self.assertEqual(items(q)["mitreConnector"]["rate"],117)
        self.assertEqual(items(q)["giConnector"]["rate"],42)

    def test_frameless_overlap_costs_actual_glass_without_expanding_the_opening(self):
        fixed = {"panels":[panel("fix", 900)], "wallHeightMm": 1200}
        slider = {"panels":[panel("sliding",600,direction="right"),panel("fix",700)]}
        old = cfg(fixed,slider,frameKind="frameless",returnSide="right")
        current = {**old,"showerOverlapV1":True}
        a,b = compute_shower(old),compute_shower(current)
        self.assertEqual((b["widthMm"],b["depthMm"],b["areaSqft"]),(900,1300,a["areaSqft"]))
        self.assertEqual(b["showerRuns"][1]["trackLengthMm"],1300)
        p = b["showerRuns"][1]["panels"][0]
        self.assertEqual(p["widthMm"],600)
        self.assertEqual(p["glassWidthMm"],650.8)
        self.assertNotIn("glassOverlapMm",b["showerRuns"][0]["panels"][0])
        self.assertGreater(b["glassStockAreaSqft"],a["glassStockAreaSqft"])
        self.assertAlmostEqual(b["glassWeightKg"]-a["glassWeightKg"],50.8*2100*10*2.5/1000000,places=2)
        self.assertIn("650.8 mm",shower_svg(current,quote=b,for_pdf=True))
        self.assertNotIn("glassOverlapMm",a["showerRuns"][1]["panels"][0])
        self.assertNotIn("glassOverlapMm",compute_shower({**current,"frameKind":"profile"})["showerRuns"][1]["panels"][0])

    def test_no_wall_extension_or_perpendicular_overlap_and_one_credit_per_seam(self):
        wall = {"panels":[panel("sliding",750,direction="right")]}
        q = compute_shower(cfg(wall,wall,frameKind="frameless",showerOverlapV1=True))
        self.assertTrue(all("glassOverlapMm" not in p for p in q["panels"]))
        pair = {"panels":[panel("sliding",750,direction="right"),panel("sliding",750,direction="left")]}
        q = compute_shower(cfg(pair,frameKind="frameless",showerOverlapV1=True))
        self.assertEqual(sum(p.get("glassOverlapMm",0) for p in q["panels"]),50.8)


if __name__=="__main__":
    unittest.main()
