from unittest import TestCase
from xml.etree import ElementTree as ET

from WEOS.factory.gate_engine import gate_svg
from WEOS.factory.glass_partition_engine import compute_partition, partition_svg
from WEOS.factory.pipeline import generate_job
from WEOS.factory.svg_export import render_svg_string


def motions(svg):
    root = ET.fromstring(svg)
    rows = root.get('data-motion-layout', '').split('|') if root.get('data-motion-layout') else [
        node.get('data-motion-leaf') for node in root.iter() if 'data-motion-leaf' in node.attrib
    ]
    return root, {key: tuple(map(float, values)) for key, *values in (row.split() for row in rows)}


class SlidePreviewTest(TestCase):
    def test_telescopic_both_stack_sides_and_centre(self):
        for layout in ('1+1', '1+5', '2+2'):
            for side in ('left', 'right'):
                with self.subTest(layout=layout, side=side):
                    quote = compute_partition(dict(widthMm=5950 if layout=='1+5' else 1830,
                        heightMm=2400, partitionConfig=layout, doorSide=side, glassThicknessMm=8), geometry_only=True)
                    root, leaves = motions(partition_svg(quote))
                    self.assertTrue(root.get('data-sliding-demo').startswith('telescopic '))
                    fixed = {a for a, _, dx, _ in leaves.values() if dx==0}
                    self.assertEqual(len(fixed), 2 if layout=='2+2' else 1)
                    for key, (a,b,dx,rank) in leaves.items():
                        nodes = [n for n in root.iter() if n.get('data-motion-part') == key]
                        if dx:
                            self.assertEqual(len(nodes), 3) # elevation, rollers and plan
                            self.assertLess(min(abs(a+dx-x) for x in fixed), .01)
                        else:
                            self.assertEqual(nodes, [])

    def test_iron_moves_whole_assembly_not_independent_infill_bays(self):
        for kind in ('sliding_gate', 'sliding_swing_gate'):
            for side in ('L', 'R'):
                with self.subTest(kind=kind, side=side):
                    root, leaves = motions(gate_svg(dict(bayType=kind, widthMm=3962, heightMm=2400, handleSide=side)))
                    _, _, _, a, b, _ = root.get('data-sliding-demo').split()
                    shifts = {dx for _, _, dx, _ in leaves.values() if dx}
                    self.assertEqual(len(shifts), 1)
                    self.assertAlmostEqual(abs(shifts.pop()), float(b)-float(a), places=1)
                    if kind=='sliding_swing_gate':
                        self.assertTrue(any(dx==0 for _,_,dx,_ in leaves.values()))
        root, leaves = motions(gate_svg(dict(bayType='fixed_louvers', widthMm=1800,heightMm=1900)))
        self.assertNotIn('data-sliding-demo',root.attrib)
        self.assertFalse(leaves)

    def test_window_tracks_unchanged_and_pdf_has_no_animation(self):
        for tracks, count, mesh in ((2,2,False),(3,2,True),(2,4,False)):
            with self.subTest(tracks=tracks, count=count):
                model = generate_job(2400,1800,'29mm_premium',track_count=tracks,glass_count=count,
                                     mesh=mesh,opening='center').drawing
                root, leaves = motions(render_svg_string(model))
                _, _, _, a, b, _ = root.get('data-sliding-demo').split()
                self.assertTrue(any(dx for _,_,dx,_ in leaves.values()))
                for key,(x0,x1,dx,_) in leaves.items():
                    self.assertGreaterEqual(x0+dx,float(a)-.1)
                    self.assertLessEqual(x1+dx,float(b)+.1)
                    if dx:
                        self.assertGreater(sum(n.get('data-motion-part')==key for n in root.iter()),1)
                self.assertNotIn('data-sliding-demo',render_svg_string(model,style='pdf'))
