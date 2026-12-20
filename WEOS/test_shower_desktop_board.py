"""Keep the independent shower views and their annotations in separate boxes."""
from itertools import combinations
from unittest import TestCase
from xml.etree import ElementTree

from WEOS.factory.shower_engine import compute_shower, shower_svg


class ShowerDesktopBoard(TestCase):
    def test_front_return_and_plan_do_not_overlap(self):
        cfg = {
            "shape": "L", "heightMm": 2100, "showerDesigner": True,
            "frameKind": "profile", "returnSide": "right",
            "showerRuns": [
                {"panels": [{"role": "fix", "widthMm": 900, "heightMm": 636}],
                 "wallWidthMm": 900, "wallHeightMm": 1464},
                {"panels": [{"role": "openable", "widthMm": 720}, {"role": "fix", "widthMm": 650}]},
            ],
        }
        q = compute_shower(cfg)
        self.assertEqual((q["widthMm"], q["depthMm"]), (900, 1370))
        self.assertEqual(q["showerRuns"][0]["panels"][0]["sillMm"], 1464)
        board = ElementTree.fromstring(shower_svg(cfg, quote=q))
        views = {c.get("data-shower-view"): c for c in board if c.get("data-shower-view")}
        self.assertEqual(set(views), {"elevation", "plan", "side"})
        _, _, bw, bh = map(float, board.get("viewBox").split())
        bounds = []
        for view in views.values():
            x, y, w, h = (float(view.get(k)) for k in ("x", "y", "width", "height"))
            self.assertTrue(0 <= x < x + w <= bw and 0 <= y < y + h <= bh)
            bounds.append((x, y, x + w, y + h))
        for a, b in combinations(bounds, 2):
            self.assertTrue(a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])
