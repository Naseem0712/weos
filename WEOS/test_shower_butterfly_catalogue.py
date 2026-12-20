from unittest import TestCase
from xml.etree import ElementTree as ET

from WEOS.factory.shower_engine import compute_shower, shower_svg
from WEOS.factory.shower_workshop import shower_workshop_row


class ButterflyHardware(TestCase):
    cfg=dict(widthMm=1600,heightMm=2100,frameKind="profile",shape="straight",
             showerDesigner=True,operation="hinged",hingesPerDoor=4,hingeType="butterfly",handle=False)

    def test_hinge_grade_rates_and_exact_even_offsets(self):
        for grade, size, rate in (("normal",100,120),("premium",125,180),
                                  ("hydraulic",100,850),("premium_hydraulic",125,1250)):
            with self.subTest(grade=grade):
                cfg={**self.cfg,"butterflyTier":grade,"hingeHeightMm":size}
                q=compute_shower(cfg)
                item=next(x for x in q["items"] if x["key"]=="hinge")
                self.assertEqual(item["amount"],4*rate)
                self.assertIn(f"Butterfly hinge · {size} mm",item["label"])
                view=ET.fromstring(shower_svg(cfg,quote=q,for_pdf=True))
                offsets=[float(i.get("data-hinge-from-leaf-top-mm")) for i in view.findall(".//*[@data-part='hinge']")]
                self.assertEqual(offsets[0],150)
                self.assertEqual(q["hingedLeaf"]["height_mm"]-offsets[-1]-size,150)
                for x,y in zip(offsets,offsets[1:]):
                    self.assertAlmostEqual(y-x,(offsets[-1]-150)/3,places=2)
                shop=shower_workshop_row({},cfg,include_elevations=False)
                self.assertTrue(any("150 mm" in x for x in shop["showerSiteNotes"]))

    def test_lock_and_closer_are_optional_and_rates_can_be_overridden(self):
        cfg={**self.cfg,"butterflyTier":"normal","doorCloser":True,"closerModel":"slim_60","lock":True,"lockModel":"magnetic"}
        def rows(cfg):
            return {i["key"]:i for i in compute_shower(cfg)["items"]}
        for finish,rate in (("black",1550),("rose_gold",3500),("brushed_gold",3500)):
            r=rows({**cfg,"lockFinish":finish})
            self.assertEqual(r["lock"]["rate"],rate)
            self.assertEqual(r["doorCloser"]["rate"],3500)
            self.assertIn("60 kg",r["doorCloser"]["label"])
        r=rows({**cfg,"lockModel":"smart","lockName":"Vendor Smart X","rates":{"hingePerPc":100,"doorCloserPerDoor":3100,"lockPerDoor":8000}})
        self.assertEqual((r["hinge"]["rate"],r["doorCloser"]["rate"],r["lock"]["rate"]),(100,3100,8000))
        self.assertEqual(r["lock"]["label"],"Vendor Smart X")
        self.assertTrue(rows({**cfg,"lockModel":"smart"})["lock"]["needsRate"])
        self.assertNotIn("lock",rows({**cfg,"lock":False}))
        self.assertNotIn("doorCloser",rows({**cfg,"doorCloser":False}))
        self.assertEqual(rows(self.cfg)["hinge"]["rate"],750) # no grade in old saved quotes
