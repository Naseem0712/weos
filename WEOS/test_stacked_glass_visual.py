# All four real native panes remain; artwork is a closed/open visual swap.
from unittest import TestCase
from xml.etree import ElementTree as ET

from WEOS.factory.pipeline import generate_job
from WEOS.factory.svg_export import render_svg_string, strip_window_motion_art, is_stale_sliding_joint_svg


def has_attr_ancestor(node, parent, attr):
    while node in parent:
        node=parent[node]
        if attr in node.attrib:
            return True
    return False


class StackedGlassVisualTest(TestCase):
    def test_all_four_drawing_layers_and_labels_are_preserved(self):
        configurations=(("minimul",2,"center","right"),("40mm_prestige",2,"center","right"),
                        ("40mm_prestige",3,"center","right"),("40mm_prestige",4,"center","right"),
                        ("40mm_prestige",4,"side","right"),("40mm_prestige",4,"side","left"))
        for product, tracks, opening, side in configurations:
            with self.subTest(product=product,tracks=tracks,opening=opening,side=side):
                job=generate_job(4100,2400,product,track_count=tracks,glass_count=4,
                                 opening=opening,opening_side=side)
                svg=render_svg_string(job.drawing,colour="black",annotations=True,include_plan=True)
                root=ET.fromstring(svg)
                self.assertEqual(root.get("data-weos-four-motion"),"v3")
                layers=[n for n in root.iter() if n.get("data-window-full-art")]
                self.assertEqual(len(layers),1)
                layer=layers[0]
                self.assertEqual(layer.get("display"),"none")
                physical=job.drawing.metadata.get("motionPhysicalShutters") or job.drawing.metadata["shutters"]
                glass=[s for s in physical if s["role"]=="glass"]
                expected=[s["index"] for s in sorted(glass,key=lambda s:-s["depth"])]
                self.assertEqual([int(n.get("data-window-full-sash")) for n in layer],expected)
                for sash in layer:
                    rects=[n for n in sash if n.tag.endswith("rect")]
                    self.assertGreaterEqual(len(rects),2)
                    self.assertEqual(rects[1].get("fill"),"#ecf4f9")
                    self.assertTrue(all(float(r.get("width"))>0 and float(r.get("height"))>0 for r in rects[:2]))
                # Both moving and stationary A labels and arrows are closed-only.
                parents={c:p for p in root.iter() for c in p}
                annotation=[n for n in root.iter() if n.tag.endswith("text") and n.text in ("A1","A2","A3","A4","SLIDING")]
                self.assertCountEqual([n.text for n in annotation],["A1","A2","A3","A4"]+["SLIDING"]*4)
                self.assertTrue(all(has_attr_ancestor(n,parents,"data-window-closed-art") for n in annotation))
                expected_handles=sum(bool(row.get("handle")) for row in glass)
                self.assertEqual(sum(bool(n.get("data-handle")) for n in layer.iter()),expected_handles)
                self.assertFalse(any(n.tag.endswith("text") for n in layer.iter()))
                # Native PDF source and stripping remain free of open art.
                pdf=render_svg_string(job.drawing,style="pdf",annotations=True,include_plan=True)
                self.assertNotIn("data-window-full-art",pdf)
                self.assertNotIn("data-window-full-art",strip_window_motion_art(svg))
                self.assertCountEqual([n.text for n in ET.fromstring(pdf).iter()
                    if n.tag.endswith("text") and n.text in ("A1","A2","A3","A4","SLIDING")],
                    ["A1","A2","A3","A4"]+["SLIDING"]*4)

    def test_open_joint_art_respects_real_square_and_interlock_policy(self):
        for product in ("minimul","27mm_domal","29mm_premium","35mm_gulf","35mm_prestige"):
            with self.subTest(product=product):
                model=generate_job(4100,2400,product,track_count=2,glass_count=4,opening="center").drawing
                root=ET.fromstring(render_svg_string(model))
                ends={(e["index"],e["side"]) for e in model.metadata.get("slidingInterlockEnds",[])}
                names={s.name for s in model.segments}
                layer=next(n for n in root.iter() if n.get("data-window-full-art"))
                square_all=model.metadata.get("motionSquareJoinery")
                square_interlock=model.metadata.get("motionInterlockSquareJoinery")
                for sash in layer:
                    idx=int(sash.get("data-window-full-sash"))
                    prefix="shutter" if next(s for s in model.metadata["shutters"] if s["index"]==idx)["operable"] else "fix_shutter"
                    joints=[n for n in sash if n.tag.endswith("line")][:4]
                    self.assertEqual(len(joints),4)
                    for tag,j in zip(("bl","br","tr","tl"),joints):
                        side="left" if tag in ("bl","tl") else "right"
                        vertical=j.get("x1")==j.get("x2")
                        if model.metadata.get("motionAllMiterJoinery"):
                            self.assertFalse(vertical,(product,idx,tag))
                        elif f"{prefix}_{idx}_slim_butt_{tag}" in names or square_all or (square_interlock and (idx,side) in ends):
                            self.assertTrue(vertical,(product,idx,tag))
                        elif f"{prefix}_{idx}_miter_{tag}" in names:
                            self.assertFalse(vertical,(product,idx,tag))

    def test_joint_revision_for_every_affected_two_and_three_shutter_series(self):
        for product in ("27mm_domal","29mm_premium","35mm_gulf","35mm_prestige"):
            for count in (2,3,4):
                with self.subTest(product=product,count=count):
                    model=generate_job(4100,2400,product,track_count=2,glass_count=count,opening="center").drawing
                    fresh=render_svg_string(model)
                    revision = "v3" if product in ("27mm_domal","29mm_premium") else "v2"
                    self.assertIn(f'data-weos-sliding-joints="{revision}"',fresh)
                    old=fresh.replace(f'data-weos-sliding-joints="{revision}" ','')
                    self.assertTrue(is_stale_sliding_joint_svg({"sectionSeries":product},old))
                    self.assertTrue(is_stale_sliding_joint_svg({"options":{"sectionSeries":product}},old))
                    self.assertFalse(is_stale_sliding_joint_svg({"product":product},fresh))
                    self.assertFalse(is_stale_sliding_joint_svg({"sectionSeries":"40mm_prestige"},old))

    def test_strip_cached_animated_svg_restores_closed_elevation_and_labels(self):
        job=generate_job(4100,2400,"40mm_prestige",track_count=2,glass_count=4,opening="center")
        original=render_svg_string(job.drawing)
        open_svg=(original.replace('data-window-closed-art="1"', 'data-window-closed-art="1" display="none"')
                  .replace('data-motion-part="w1"', 'data-motion-part="w1" data-motion-offset="1" transform="translate(-200 0)"')
                  .replace('data-motion-slide-meeting="w1 w2"', 'data-motion-slide-meeting="w1 w2" visibility="hidden" display="none"')
                  .replace('</svg>', '<path data-motion-tape="1" d="M0,0H100"></path></svg>'))
        cleaned=strip_window_motion_art(open_svg)
        self.assertNotIn("data-window-full-art",cleaned)
        self.assertNotIn("data-motion-offset",cleaned)
        self.assertNotIn("data-motion-tape",cleaned)
        self.assertNotIn('data-window-closed-art="1" display="none"',cleaned)
        self.assertNotIn('data-motion-slide-meeting="w1 w2" visibility="hidden"',cleaned)
        self.assertEqual(cleaned,strip_window_motion_art(original))
