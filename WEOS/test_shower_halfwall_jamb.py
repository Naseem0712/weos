from unittest import TestCase
from xml.etree import ElementTree as ET

from WEOS.factory.shower_engine import compute_shower, shower_svg
from WEOS.factory.shower_workshop import shower_workshop_row


class HalfWallJamb(TestCase):
    def test_jamb_stops_at_wall_only_on_glazing_side(self):
        for side in ("left", "right"):
            cfg = dict(widthMm=1600,heightMm=2100,operation="hinged",shape="straight",
                       frameKind="profile",showerDesigner=True,halfWall=True,
                       halfWallWidthMm=800,halfWallHeightMm=1050,halfWallSide=side)
            q = compute_shower(cfg)
            expected = {j: 1050 if j==side else 2100 for j in ("left","right")}
            self.assertEqual(q["outerJambsMm"],expected)
            item = next(x for x in q["items"] if x["key"]=="chokhat")
            self.assertEqual(item["qty"],3)  # Includes the separate full-height meeting jamb.
            self.assertAlmostEqual(item["installedRft"],6830/304.8,places=3)
            self.assertEqual(q["hingedLeaf"],dict(side_inset_mm=10,top_inset_mm=10,bottom_gap_mm=10,width_mm=780,height_mm=2080))
            self.assertEqual(q["meetingChokhat"],{"side":side,"face_mm":16,"length_mm":2080})
            for for_pdf in (False,True):
                plan = ET.fromstring(shower_svg(cfg, quote=q, for_pdf=for_pdf))
                path = plan.find(".//*[@data-part='outer-frame']")
                self.assertEqual({j: float(path.get(f"data-{j}-jamb-mm")) for j in expected},expected)
                numbers=path.get("d").split()
                self.assertEqual(float(numbers[2 if side=="left" else 8]),192)  # 316 floor minus 124 mm on SVG
                self.assertEqual(float(numbers[8 if side=="left" else 2]),316)
                fixed=plan.find(".//*[@data-part='fixed-profile']")
                door=plan.find(".//*[@data-part='door-profile']")
                jamb=plan.find(".//*[@data-part='meeting-chokhat']")
                self.assertIsNotNone(fixed)
                self.assertIsNotNone(door)
                self.assertIsNotNone(jamb)
                self.assertAlmostEqual(float(jamb.get("width"))/ (248/2100),16,places=1)
                self.assertAlmostEqual((316-float(door.get("y"))-float(door.get("height")))/(248/2100),10,places=1)
            shop=shower_workshop_row({"width":1600,"height":2100,"qty":1}, cfg,include_elevations=True)
            door_members={m["role"]:m["lengthMm"] for m in shop["materials"]
                          if m["key"]=="vertical" and "Hinged door" in m["position"]}
            self.assertEqual(door_members,{"Left / right stiles":2080,"Top / bottom":780})
            lengths={m["role"]:m["lengthMm"] for m in shop["materials"] if m["key"]=="chokhat"}
            self.assertEqual(lengths,{"Left jamb":expected["left"],"Right jamb":expected["right"],"Head":1600,"Fixed-to-door meeting jamb":2080})

    def test_clear_opening_keeps_full_jambs_and_no_chokhat_remains_optional(self):
        cfg = dict(widthMm=1600,heightMm=2100,operation="hinged",shape="straight",
                   frameKind="profile",showerDesigner=True)
        self.assertEqual(compute_shower(cfg)["outerJambsMm"],dict(left=2100,right=2100))
        bare={**cfg,"outerChokhat":False}
        bare_q=compute_shower(bare)
        self.assertEqual(bare_q["outerJambsMm"],{})
        self.assertIsNone(bare_q["meetingChokhat"])
        self.assertEqual(bare_q["hingedLeaf"]["bottom_gap_mm"],10)
        self.assertIsNone(ET.fromstring(shower_svg(bare,quote=bare_q)).find(".//*[@data-part='meeting-chokhat']"))

    def test_full_width_wall_clips_both_fixed_jambs(self):
        cfg = dict(widthMm=1600,heightMm=2100,operation="fixed",shape="straight",
                   frameKind="profile",showerDesigner=True,halfWall=True,halfWallWidthMm=1600,
                   halfWallHeightMm=1050)
        self.assertEqual(compute_shower(cfg)["outerJambsMm"],dict(left=1050,right=1050))
