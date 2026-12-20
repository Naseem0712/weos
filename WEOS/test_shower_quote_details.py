"""Designer specs and amounts stay separate from purchasing details."""
import unittest

from WEOS.factory.marqt_pdf import _spec_rows
from WEOS.factory.shower_engine import compute_shower, shower_svg


def describe(cfg, quote):
    return dict(_spec_rows(dict(product="shower_partition", system="shower",
                                width=cfg["widthMm"], height=cfg["heightMm"],
                                options=dict(shower=cfg, showerQuote=quote))))


class ShowerQuoteDetails(unittest.TestCase):
    base = dict(widthMm=1600, heightMm=2100, shape="straight", frameKind="profile",
                showerDesigner=True, handle=False, halfWall=True, halfWallSide="left",
                halfWallWidthMm=800, halfWallHeightMm=1050)

    def test_profile_chokhat_label_only_when_applied(self):
        cfg={**self.base,"operation":"hinged","outerChokhat":True}
        rows=describe(cfg,compute_shower(cfg))
        self.assertIn("Outer Door Frame (Profile Chokhat): 22×50 mm",rows["ALUMINIUM SECTIONS"])
        no_frame={**cfg,"outerChokhat":False}
        self.assertNotIn("Profile Chokhat",str(describe(no_frame,compute_shower(no_frame))))

    def test_hinges_and_optional_hardware(self):
        cfg = {**self.base, "operation":"hinged","hingeType":"flap", "hingeCount":9, "lock":True,
               "doorCloser":True, "profileOrigin":"indian", "glassOrigin":"indian",
               "hardwareBrand":"Vendor test", "hardwareOrigin":"imported", "markupPercent":25,
               "rates":{"lockPerDoor":500,"doorCloserPerDoor":1000}}
        q = compute_shower(cfg)
        rows = describe(cfg, q)
        self.assertIn("9 pc", rows["HINGES"])
        self.assertIn("Flap", rows["HINGES"])
        self.assertEqual(shower_svg(cfg, quote=q).count('data-part="hinge"'), 9)
        self.assertIn("16×45", rows["ALUMINIUM SECTIONS"])
        self.assertIn("22×50", rows["ALUMINIUM SECTIONS"])
        self.assertIn("Indian", rows["ALUMINIUM SECTIONS"])
        self.assertEqual(rows["HARDWARE SOURCE"], "Vendor test · Imported")
        self.assertNotIn("stock", str(rows).lower())
        self.assertIn("625.00", rows["INCLUDED IN QUOTED AMOUNT"])
        self.assertIn("1,250.00", rows["INCLUDED IN QUOTED AMOUNT"])

    def test_sliding_soft_close_and_default(self):
        cfg = {**self.base,"operation":"sliding","frameKind":"frameless","softCloseMode":"addon",
               "sellingRate":1600,"rates":{"softClosePerDoor":900}}
        q = compute_shower(cfg)
        self.assertEqual(next(r for r in q["items"] if r["key"]=="softClose")["amount"],900)
        rows = describe(cfg, q)
        self.assertIn("Soft-close", rows["CLOSING"])
        self.assertNotIn("INCLUDED IN QUOTED AMOUNT",rows)
        self.assertNotIn("900.00",str(rows))
        self.assertEqual(rows["LOCK"], "Not included")
        normal = {**cfg,"softCloseMode":"standard"}
        q = compute_shower(normal)
        self.assertNotIn("softClose",{r["key"] for r in q["items"]})
        self.assertEqual(describe(normal,q)["CLOSING"],"Normal closing")


if __name__ == "__main__":
    unittest.main()
