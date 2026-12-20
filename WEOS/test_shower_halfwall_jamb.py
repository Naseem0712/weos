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
            self.assertEqual(item["qty"],2)  # 1,600 and 1,050 fit one 3,048 mm bar.
            self.assertAlmostEqual(item["installedRft"],4750/304.8,places=3)
            for for_pdf in (False,True):
                plan = ET.fromstring(shower_svg(cfg, quote=q, for_pdf=for_pdf))
                path = plan.find(".//*[@data-part='outer-frame']")
                self.assertEqual({j: float(path.get(f"data-{j}-jamb-mm")) for j in expected},expected)
                numbers=path.get("d").split()
                self.assertEqual(float(numbers[2 if side=="left" else 8]),192)  # 316 floor minus 124 mm on SVG
                self.assertEqual(float(numbers[8 if side=="left" else 2]),316)
            shop=shower_workshop_row({"width":1600,"height":2100,"qty":1}, cfg,include_elevations=True)
            lengths={m["role"]:m["lengthMm"] for m in shop["materials"] if m["key"]=="chokhat"}
            self.assertEqual(lengths,{"Left jamb":expected["left"],"Right jamb":expected["right"],"Head":1600})

    def test_clear_opening_keeps_full_jambs_and_no_chokhat_remains_optional(self):
        cfg = dict(widthMm=1600,heightMm=2100,operation="hinged",shape="straight",
                   frameKind="profile",showerDesigner=True)
        self.assertEqual(compute_shower(cfg)["outerJambsMm"],dict(left=2100,right=2100))
        self.assertEqual(compute_shower({**cfg,"outerChokhat":False})["outerJambsMm"],{})

    def test_full_width_wall_clips_both_fixed_jambs(self):
        cfg = dict(widthMm=1600,heightMm=2100,operation="fixed",shape="straight",
                   frameKind="profile",showerDesigner=True,halfWall=True,halfWallWidthMm=1600,
                   halfWallHeightMm=1050)
        self.assertEqual(compute_shower(cfg)["outerJambsMm"],dict(left=1050,right=1050))
