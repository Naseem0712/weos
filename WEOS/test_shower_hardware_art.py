import io
from unittest import TestCase
from unittest.mock import patch
from xml.etree import ElementTree as ET

from reportlab.pdfgen.canvas import Canvas

from WEOS.factory.marqt_pdf import draw_line_elevation
from WEOS.factory.shower_engine import compute_shower, shower_svg


class ShowerHardwareArt(TestCase):
    base=dict(widthMm=1600,heightMm=2100,shape="straight",frameKind="profile",showerDesigner=True)

    def test_hinges_reuse_round_window_hinge_symbol(self):
        for side in ("left","right"):
            cfg={**self.base,"operation":"hinged","halfWall":True,"halfWallSide":side,
                 "halfWallWidthMm":800,"halfWallHeightMm":1050,"hingesPerDoor":7}
            q=compute_shower(cfg)
            for pdf in (False,True):
                doc=ET.fromstring(shower_svg(cfg,quote=q,for_pdf=pdf))
                hinges=doc.findall(".//*[@data-part='hinge']")
                self.assertEqual(len(hinges),7)
                self.assertEqual(len(doc.findall(".//*[@data-hinge-bar]")),14)
                self.assertTrue(all(float(h.get("rx"))>0 for h in hinges))
            buf=io.BytesIO()
            c=Canvas(buf)
            line=dict(product="shower_partition",system="shower",width=1600,height=2100,
                      options=dict(shower=cfg,showerQuote=q))
            with patch.object(c,"roundRect",wraps=c.roundRect) as rounds:
                self.assertTrue(draw_line_elevation(c,line,10,10,500,300))
                self.assertGreaterEqual(rounds.call_count,7)

    def test_concealed_only_on_framed_sliding_and_handle_toggle_is_respected(self):
        for frame,handle,wanted in (("profile",True,True),("profile",False,False),("frameless",True,False)):
            cfg={**self.base,"operation":"sliding","frameKind":frame,"handleName":"Concealed touch pull","handle":handle}
            q=compute_shower(cfg)
            doc=ET.fromstring(shower_svg(cfg,quote=q,for_pdf=True))
            self.assertEqual(doc.find(".//*[@data-part='concealed-handle-pocket']") is not None,wanted)
            self.assertEqual(doc.find(".//*[@data-part='pull-grip']") is not None,handle and frame=="frameless")
            self.assertEqual(any(i["key"]=="handle" for i in q["items"]),handle)

    def test_towel_handle_draws_rail_and_back_pull_with_matching_label(self):
        for op in ("hinged","sliding","folding"):
            cfg={**self.base,"operation":op,"handle":True,"handleName":"Towel Handle","rates":{"handlePerPc":700}}
            q=compute_shower(cfg)
            self.assertEqual(next(i for i in q["items"] if i["key"]=="handle")["label"],"Handle · Towel Handle")
            for pdf in (False,True):
                doc=ET.fromstring(shower_svg(cfg,quote=q,for_pdf=pdf))
                self.assertEqual(len(doc.findall(".//*[@data-part='towel-handle-rail']")),1)
                self.assertEqual(len(doc.findall(".//*[@data-part='towel-handle-pull']")),1)
