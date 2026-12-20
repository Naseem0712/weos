import io
from unittest import TestCase
from unittest.mock import patch
from xml.etree import ElementTree as ET

from reportlab.pdfgen.canvas import Canvas

from WEOS.factory.marqt_pdf import _spec_rows, draw_line_elevation, render_marqt_pdf
from WEOS.factory.shower_engine import compute_shower, shower_svg
from WEOS.factory.shower_geometry import shower_towel_layout


class ShowerHardwareArt(TestCase):
    base=dict(widthMm=1600,heightMm=2100,shape="straight",frameKind="profile",showerDesigner=True)

    def test_shower_run_handles_default_to_latch_side_and_only_bill_manual_rate(self):
        cfg={**self.base,"shape":"L","frameKind":"frameless","returnSide":"right",
             "outerChokhat":False,"handleName":"Naseem satin pull","handleType":"pull",
             "showerRuns":[{"panels":[{"role":"openable","widthMm":800,"hingeSide":"left"}]},
                           {"panels":[{"role":"openable","widthMm":750,"hingeSide":"right"}]}]}
        q=compute_shower(cfg)
        charges=lambda quote: next(i for i in quote["items"] if i["key"]=="handle")
        self.assertEqual((charges(q)["qty"],charges(q)["amount"],charges(q)["needsRate"]),(2,0,False))
        self.assertTrue(charges(q)["optionalRateBlank"])
        self.assertEqual(charges(compute_shower({**cfg,"rates":{"handlePerPc":450}}))["amount"],900)
        disabled=compute_shower({**cfg,"handle":False,"rates":{"handlePerPc":450}})
        self.assertNotIn("handle",{i["key"] for i in disabled["items"]})
        for pdf in (False,True):
            root=ET.fromstring(shower_svg(cfg,quote=q,for_pdf=pdf))
            handles=root.findall(".//*[@data-part='shower-handle']")
            self.assertEqual([h.get("data-handle-side") for h in handles],["right","left"])
        line=dict(product="shower_partition",system="shower",width=800,height=2100,
                  options=dict(shower=cfg,showerQuote=q))
        self.assertIn("Naseem satin pull",dict(_spec_rows(line))["HARDWARE"])
        from pypdf import PdfReader
        pdf=render_marqt_pdf({},{"customer":"Synthetic customer","lines":[line]})
        self.assertTrue(any("Naseem satin pull" in p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages))

    def test_run_handle_style_and_print_name_are_separate(self):
        cfg={**self.base,"handleName":"Custom pull name","showerRuns":[{"panels":[
            {"role":"fix","widthMm":800},{"role":"sliding","widthMm":800,"direction":"left"}]}]}
        for style in ("concealed","towel"):
            selected={**cfg,"handleType":style}
            q=compute_shower(selected)
            self.assertEqual(q["handleName"],"Custom pull name")
            root=ET.fromstring(shower_svg(selected,quote=q))
            self.assertIsNotNone(root.find(f".//*[@data-handle-style='{style}']"))
            if style=="concealed":
                self.assertIsNotNone(root.find(".//*[@data-handle-symbol='touch']"))

    def test_integrated_profile_pull_and_hidden_wheel_are_not_separate_parts(self):
        cfg={**self.base,"handleName":"Wardrobe grip P16","handleType":"integrated",
             "verticalProfile":"16×45 mm slim","hiddenWheelName":"Recessed R2",
             "rates":{"handlePerPc":900}, "showerRuns":[{"panels":[
                 {"role":"fix","widthMm":800},{"role":"sliding","widthMm":800,"direction":"left"}]}]}
        q=compute_shower(cfg)
        self.assertNotIn("handle",{i["key"] for i in q["items"]})
        self.assertIn("track",{i["key"] for i in q["items"]})
        root=ET.fromstring(shower_svg(cfg,quote=q))
        self.assertIsNotNone(root.find(".//*[@data-integrated-handle='1']"))
        self.assertIsNone(root.find(".//*[@data-part='shower-handle']"))
        line=dict(product="shower_partition",system="shower",width=1600,height=2100,
                  options=dict(shower=cfg,showerQuote=q))
        rows=dict(_spec_rows(line))
        self.assertEqual(rows["HANDLE"],"Wardrobe grip P16 · Vertical profile: 16×45 mm slim")
        self.assertEqual(rows["WHEELS"],"Recessed R2")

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
                group=doc.find(".//*[@data-shower-towel='l']")
                self.assertEqual(group.get("data-level-from-bottom-mm"),"1000")
                self.assertIsNotNone(group.find(".//*[@data-towel-face='outside']"))
                self.assertIsNotNone(group.find(".//*[@data-towel-face='inside']"))

    def test_l_towel_handle_joins_at_the_bottom_end_on_both_hands(self):
        for side in ("left","right"):
            near,far,y,grip,t=shower_towel_layout(0,0,750,2100,side,1)
            self.assertEqual((abs(far-near),grip,2100-y),(350,200,1000))
            cfg={**self.base,"frameKind":"frameless","handleType":"towel","handleName":"Custom L grip",
                 "showerRuns":[{"panels":[{"role":"openable","widthMm":750,"hingeSide":side}]}]}
            q=compute_shower(cfg)
            for pdf in (False,True):
                doc=ET.fromstring(shower_svg(cfg,quote=q,for_pdf=pdf))
                group=doc.find(".//*[@data-shower-towel='l']")
                inner=next(iter(group.find(".//*[@data-towel-face='inside']")))
                outer=next(iter(group.find(".//*[@data-towel-face='outside']")))
                center=lambda e,k,d:float(e.get(k))+float(e.get(d))/2
                near_x=center(inner,"x","width")
                start,end=float(outer.get("x")),float(outer.get("x"))+float(outer.get("width"))
                stroke=float(outer.get("height"))
                self.assertAlmostEqual(near_x,(end-stroke/2 if side=="left" else start+stroke/2),places=2)
                self.assertAlmostEqual(float(inner.get("y"))+float(inner.get("height"))-stroke/2,
                                       center(outer,"y","height"),places=2)
                self.assertIsNotNone(doc.find(".//*[@data-towel-plan-face='outside']"))
                self.assertIsNotNone(doc.find(".//*[@data-towel-plan-face='inside']"))

    def test_front_plan_and_side_stay_independent_when_handle_is_drawn(self):
        for operation in ("hinged", "sliding", "folding"):
            cfg = {**self.base, "operation": operation, "halfWall": True, "halfWallWidthMm": 800,
                   "halfWallHeightMm": 1050, "handle": True}
            q = compute_shower(cfg)
            doc = ET.fromstring(shower_svg(cfg, quote=q))
            front = doc.find("./*[@data-shower-view='elevation']")
            plan = doc.find("./*[@data-shower-view='plan']")
            side = doc.find("./*[@data-shower-view='side']")
            self.assertIsNone(front.find(".//*[@data-part='side-half-wall']"))
            self.assertIsNone(plan.find(".//*[@data-part='side-half-wall']"))
            self.assertIsNotNone(side.find(".//*[@data-part='side-half-wall']"))
            self.assertEqual(len(doc.findall(".//*[@data-part='side-half-wall']")),1)
            pdf = ET.fromstring(shower_svg(cfg, quote=q,for_pdf=True))
            self.assertEqual(len(pdf.findall(".//*[@data-part='side-half-wall']")),1)
            if operation=="sliding":
                self.assertEqual(q["handleName"], "Concealed touch pull")
                self.assertIsNotNone(front.find(".//*[@data-part='concealed-handle-pocket']"))
                self.assertEqual(compute_shower({**cfg,"handleName":"Towel Handle"})["handleName"],"Towel Handle")
