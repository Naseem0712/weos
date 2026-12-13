import unittest
from xml.etree import ElementTree as ET

from WEOS.api.server import PreviewRequest, api_preview
from WEOS.factory.mesh_addon import mesh_addon_for_line, mesh_screen_geometry, mesh_screen_wires
from WEOS.factory.svg_export import is_stale_mesh_addon_svg, elevation_svg_for_line


BASE = dict(product="35mm_gulf", sectionSeries="35mm_gulf", system="sliding", width=3550,
            height=2650, trackCount=2, glassShutters=2, mesh=True, qty=1,
            glass="8mm_toughened", colour="white")
NS = {"s": "http://www.w3.org/2000/svg"}


class MeshElevation(unittest.TestCase):
    def test_all_screen_configurations_on_preview_route_and_quote(self):
        for kind, placement, collapse, sides, angle in [
            ("rolling", "left", None, ["left"], "vertical"),
            ("rolling", "right", None, ["right"], "vertical"),
            ("collapsible", None, "center", ["left", "right"], "vertical"),
            ("collapsible", None, "top", ["top"], "horizontal"),
        ]:
            with self.subTest(kind=kind, place=placement, style=collapse):
                line = dict(BASE, meshType=kind, meshPlacement=placement, meshCollapseStyle=collapse)
                response = api_preview(PreviewRequest(**line))
                self.assertEqual(response["trackCount"], BASE["trackCount"])
                old = response["svg"].replace("inside-plan-v2", "old-solid")
                self.assertTrue(is_stale_mesh_addon_svg(old))
                quote = elevation_svg_for_line(dict(line, preview={"svg": old}))
                for svg in (response["svg"], quote):
                    self.assertFalse(is_stale_mesh_addon_svg(svg))
                    root = ET.fromstring(svg)
                    layer = root.find('.//s:g[@data-weos-mesh-style="inside-plan-v2"]', NS)
                    self.assertIsNotNone(layer)
                    plan = root.find('.//s:g[@data-plan-mesh="inside"]', NS)
                    self.assertIsNotNone(plan)
                    self.assertEqual([e.get("data-mesh-plan-side") for e in plan.findall("s:line", NS)], sides)
                    self.assertLess(float(layer.find("s:text", NS).get("y")),
                                    float(root.get("data-model-maxy")) - BASE["height"])
                    self.assertNotIn("3550", layer.find("s:text", NS).text)
                    self.assertEqual([e.get("data-mesh-side") for e in layer.findall("s:g", NS)], sides)
                    self.assertEqual(len(layer.findall('.//s:path[@data-mesh-fabric="wire"]', NS)), len(sides))
                    bars = layer.findall("s:rect[@data-mesh-member]", NS)
                    self.assertEqual([(e.get("data-mesh-member"), e.get("fill")) for e in bars],
                                     [(angle, "none")] * len(sides))
                self.assertEqual(mesh_addon_for_line(line)["rate"], 450 if kind == "rolling" else 480)

    def test_each_wire_stays_in_fabric_between_edge_and_bar(self):
        for side, orient in (("left", "vertical"), ("right", "vertical"), ("top", "horizontal")):
            row = {"x0": 30, "y0": 42, "x1": 250, "y1": 450,
                   "side": side, "memberMm": 38, "memberOrient": orient}
            _, _, fabric, bar = next(mesh_screen_geometry({"rects":[row]}))
            x0, y0, x1, y1 = fabric
            self.assertEqual({"left": (x0, x1), "right": (x1, x0), "top": (y1, y0)}[side],
                             {"left": (row["x0"], bar[0]), "right": (row["x1"], bar[2]),
                              "top": (row["y1"], bar[3])}[side])
            wires = list(mesh_screen_wires(fabric, 3550))
            self.assertGreater(len(wires), 4)
            self.assertLess(len(wires), 200)
            for a,b,c,d in wires:
                self.assertTrue(x0 <= a <= x1 and x0 <= c <= x1 and y0 <= b <= y1 and y0 <= d <= y1)
