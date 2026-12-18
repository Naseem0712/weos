from unittest import TestCase
from xml.etree import ElementTree as ET

from WEOS.factory.gate_engine import gate_svg
from WEOS.factory.pipeline import generate_job
from WEOS.factory.shower_engine import shower_svg
from WEOS.factory.svg_export import render_svg_string
from WEOS.factory.ventilator_engine import ventilator_svg


class OperablePreviewTest(TestCase):
    def assertPivot(self, svg, expected):
        root = ET.fromstring(svg)
        rows = [row.split() for row in root.get("data-pivot-layout", "").split("|") if row]
        self.assertEqual({row[0]:row[-1] for row in rows}, expected)
        for key, a,b,top,bottom,_ in rows:
            self.assertGreater(float(b),float(a))
            self.assertGreater(float(bottom),float(top))
            self.assertTrue(any(el.get("data-motion-part")==key for el in root.iter()))
        return root

    def test_gate_hinges_and_mixed_floor_track(self):
        cfg=dict(widthMm=3500,heightMm=2200,foldLeft=1,foldRight=1)
        self.assertPivot(gate_svg(cfg|dict(bayType="swing_gate")), {"g0":"L","g1":"R"})
        mix=self.assertPivot(gate_svg(cfg|dict(bayType="sliding_swing_gate")), {"g0":"L"})
        self.assertTrue(mix.get("data-sliding-demo").startswith("gate "))
        self.assertPivot(gate_svg(cfg|dict(bayType="sliding_gate")), {})

    def test_casement_and_top_hung_in_same_frame(self):
        job=generate_job(2300,1600,"50mm_casement_prestige",system="casement",drawing_only=True,
                         casement_panels=[{"role":"top_hung"},{"role":"openable"},{"role":"fix"}])
        root=self.assertPivot(render_svg_string(job.drawing),{"w0":"T","w1":"L"})
        self.assertFalse(any(n.get("data-motion-part")=="w2" for n in root.iter()))
        self.assertPivot(render_svg_string(job.drawing,style="pdf"),{})

    def test_casement_frame_reveal_and_finish(self):
        job = generate_job(2050, 1950, "50mm_casement_prestige", system="casement",
                           drawing_only=True, casement_panels=[
                               {"role":"openable","handleSide":"right"},
                               {"role":"openable","handleSide":"left"}])
        self.assertEqual(len(job.drawing.metadata["casementFrameReveal"]), 4)
        for colour, applied in (("black_texture", True), ("interpon_sda53n__t1", True),
                                ("interpon_sda53n__t0", False)):
            with self.subTest(colour=colour):
                root = self.assertPivot(render_svg_string(job.drawing, colour=colour), {"w0":"L","w1":"R"})
                reveal = root.find(".//*[@data-motion-reveal]")
                self.assertEqual(reveal.get("visibility"), "hidden")
                self.assertIsNone(reveal.get("data-motion-part"))
                self.assertGreaterEqual(len(reveal), 2)
                self.assertEqual(bool(root.findall(".//*[@data-powder-face]")), applied)
        pdf = ET.fromstring(render_svg_string(job.drawing, style="pdf"))
        self.assertIsNone(pdf.find(".//*[@data-motion-reveal]"))

    def test_bathroom_vent_and_hinged_shower(self):
        hood=ventilator_svg(dict(widthMm=650,heightMm=450))
        self.assertPivot(hood,{"vright":"T"})
        self.assertPivot(ventilator_svg(dict(widthMm=650,heightMm=450,mode="full_cutout")), {})
        self.assertPivot(shower_svg(dict(widthMm=1700,heightMm=2100,operation="hinged",shape="L")),{"showdoor":"R"})
        self.assertPivot(shower_svg(dict(widthMm=1700,heightMm=2100,operation="sliding")), {})
