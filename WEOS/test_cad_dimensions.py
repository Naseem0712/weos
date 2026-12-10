"""Width/height CAD annotations use clear openings without modifying geometry."""
from unittest import TestCase
from unittest.mock import patch
import xml.etree.ElementTree as ET

from WEOS.factory.marqt_pdf import _line_canvas_svg
from WEOS.factory.svg_export import (
    _cad_dimension_marks, _panel_height_dim_spans, _panel_width_dim_spans,
    elevation_svg_for_line,
)


def bay(x0, x1, y0, y1, band):
    return dict(role="glass", nomX0=x0, nomX1=x1, nomY0=y0, nomY1=y1, bandIndex=band,
                x0=x0-10, x1=x1+10, y0=y0-10, y1=y1+10)


def four_leaf_line():
    return {"width":2914,"height":1497,"qty":1,"product":"50mm_casement_prestige",
            "sectionSeries":"50mm_casement_prestige","system":"casement",
            "casementPanels":[{"role":"openable"} for _ in range(4)],
            "sellingRate":1880.8,"saleUnit":"sqft","glass":"5mm_clear_toughened"}


class CadDimensionTest(TestCase):
    def test_openings_do_not_include_frame_mullion_transom_or_sash_overlap(self):
        meta = {"system":"casement", "shutters":[bay(40, 440, 640, 1160, 0),
                 bay(480, 960, 640, 1160, 0), bay(40, 960, 40, 590, 1)]}
        self.assertEqual(_panel_width_dim_spans(meta,1000), [(40,440),(480,960)])
        self.assertEqual(_panel_height_dim_spans(meta,1200), [(40,590),(640,1160)])

    def test_single_band_shows_separate_inner_height(self):
        meta = {"system":"casement","shutters":[bay(40,960,40,1160,0)]}
        self.assertEqual(_panel_width_dim_spans(meta,1000), [(40,960)])
        self.assertEqual(_panel_height_dim_spans(meta,1200), [(40,1160)])

    def test_sliding_width_is_still_nominal(self):
        meta = {"system":"sliding","shutters":[bay(0,500,0,800,0),bay(500,1000,0,800,0)]}
        self.assertEqual(_panel_width_dim_spans(meta,1000), [(0,500),(500,1000)])
        self.assertFalse(_panel_height_dim_spans(meta,800))

    def test_arrow_tips_land_on_both_endpoints(self):
        for start,end in (((0,0),(100,0)), ((0,90),(0,0))):
            heads = _cad_dimension_marks(*start,*end,10)
            self.assertEqual([h[1] for h in heads], [start,end])
            self.assertTrue(all(head[0] != head[-1] for head in heads))

    def test_four_leaf_render_and_stale_preview(self):
        line = four_leaf_line()
        svg = elevation_svg_for_line(line)
        self.assertTrue(svg and 'data-weos-dimension-style="cad-arrows-v1"' in svg)
        xml = ET.fromstring(svg)
        groups = [g for g in xml if g.get("stroke-linejoin") == "round"
                  and g.get("stroke") == "#8b1e1a"]
        horizontals = [g[0] for g in groups if g[0].get("y1") == g[0].get("y2")]
        panel_dims = sorted((float(g.get("x1")),float(g.get("x2"))) for g in horizontals
                            if g.get("y1") == horizontals[-1].get("y1"))
        self.assertEqual(len(panel_dims),4)
        self.assertTrue(all(a[1] < b[0] for a,b in zip(panel_dims, panel_dims[1:])))
        self.assertTrue(all(sum(1 for child in g if child.tag.endswith("polyline")) == 2 for g in groups))
        old = svg.replace('data-weos-dimension-style="cad-arrows-v1"', '', 1)
        self.assertIn('cad-arrows-v1', _line_canvas_svg(dict(line,preview={"svg":old})))
        with patch("WEOS.factory.svg_export.elevation_svg_for_line", return_value=None):
            self.assertEqual(_line_canvas_svg(dict(line, preview={"svg":old})), old)
