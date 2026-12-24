from unittest import TestCase
from xml.etree import ElementTree as ET

from WEOS.factory.gate_engine import compute_gate, gate_customer_spec_rows, gate_svg
from WEOS.factory.pipeline import generate_job
from WEOS.factory.svg_export import render_svg_string


class TestFoldingPreview(TestCase):
    def check(self, markup, left, right):
        svg = ET.fromstring(markup)
        self.assertTrue(svg.get("data-sliding-demo", "").startswith("fold "))
        items = [row.split() for row in svg.get("data-fold-layout").split("|")]
        self.assertEqual([item[3] for item in items], ["L"]*left + ["R"]*right)
        moving = {node.get("data-motion-part") for node in svg.iter()}
        self.assertTrue(all(item[0] in moving for item in items))
        self.assertFalse(any(node.get("data-motion-offset") for node in svg.iter()))

    def test_aluminium_handed_packs_and_static_pdf(self):
        for l,r in ((2,2),(3,1),(0,3),(3,0)):
            with self.subTest(l=l,r=r):
                # Three leaves cannot span 4m under the new 4ft per-leaf limit.
                # Preserve the handed-pack/animation test with a feasible opening.
                width = 3400 if l+r == 3 else 4000
                draw = generate_job(width,2200,"29mm_premium",system="bifold",fold_left=l,fold_right=r,drawing_only=True).drawing
                self.check(render_svg_string(draw), l,r)
                self.assertNotIn("data-fold-layout", render_svg_string(draw,style="pdf"))

    def test_iron_packs_keep_customer_specs_working(self):
        for kind in ("folding_door","folding_privacy"):
            for l,r in ((2,2),(3,1),(0,3),(3,0)):
                with self.subTest(kind=kind,l=l,r=r):
                    cfg=dict(bayType=kind,widthMm=4000,heightMm=2200,foldLeft=l,foldRight=r)
                    q=compute_gate(cfg)
                    self.check(gate_svg(cfg,q), l,r)
                    self.assertTrue(any(key=="PANELS" for key,_ in gate_customer_spec_rows(q)))

    def test_swing_and_sliding_are_not_treated_as_folding(self):
        for kind in ("sliding_gate","sliding_swing_gate","swing_gate","fixed_louvers"):
            cfg=dict(bayType=kind,widthMm=4000,heightMm=2200)
            q=compute_gate(cfg)
            self.assertNotIn("data-fold-layout",gate_svg(cfg,q))
            self.assertTrue(gate_customer_spec_rows(q))
