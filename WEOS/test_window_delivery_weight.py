"""Size/quantity coverage for the WEOS quotation and delivery weight."""
from unittest import TestCase
from unittest.mock import patch

from WEOS.factory.design_cost import _window_unit_weight
from WEOS.factory.live_pricing import live_price
from WEOS.factory.marqt_pdf import render_marqt_pdf
from WEOS.factory.window_weight import project_window_weight

LINE = dict(width=1500, height=1800, qty=2, glass="6mm_toughened", sellingRate=500)


class WindowDeliveryWeight(TestCase):
    def test_public_catalogued_window_series_coverage(self):
        samples = ("25mm_eco_gulf", "25mm_prestige", "27mm_domal", "27mm_high_end_domal",
                   "29mm_premium", "29mm_premium_euro", "29mm_sliding", "31mm_gulf_lux_slim",
                   "32mm_dual_euro", "35mm_gulf", "35mm_gulf_slim", "35mm_prestige",
                   "35mm_sliding", "40mm_prestige", "minimul", "40mm_casement_standard",
                   "50mm_casement_prestige", "fixed_stub", "folding_stub")
        for series in samples:
            with self.subTest(series=series):
                system = ("fixed" if series == "fixed_stub" else "bifold" if series == "folding_stub"
                          else "casement" if "casement" in series else "sliding")
                result = live_price(dict(LINE, system=system, product=series, sectionSeries=series,
                                         trackCount=2 if system == "sliding" else None, glassShutters=2))
                weight = result["windowUnitWeight"]
                self.assertEqual(weight["hardwareKg"], 2)
                if series == "35mm_sliding" and not weight.get("totalKg") and not weight.get("knownSubtotalKg"):
                    # This linked profile may lack a matching 2-track setup.
                    self.assertTrue(weight["missingComponents"])
                else:
                    self.assertGreater(weight.get("totalKg") or weight.get("knownSubtotalKg") or 0, 2)
                self.assertEqual(weight, live_price(dict(LINE, qty=1, system=system, product=series,
                    sectionSeries=series, trackCount=2 if system == "sliding" else None, glassShutters=2))["windowUnitWeight"])

    def test_delivery_totals_hide_incomplete_mass_and_ignore_non_window(self):
        full = dict(LINE, product="35mm_gulf", system="sliding", windowUnitWeight={"totalKg":29, "estimatedGeometry":True})
        partial = dict(LINE, product="25mm_prestige", system="sliding", qty=3,
                       designCost={"windowUnitWeight":{"knownSubtotalKg":21, "totalKg":None}})
        pending = dict(LINE, product="50mm_casement_prestige", system="casement", qty=1)
        gate = dict(LINE, product="gates_privacy", qty=5, windowUnitWeight={"totalKg":50})
        cancelled = dict(full, cancelled=True)
        lines = [full, partial, pending, gate, cancelled]
        self.assertEqual(project_window_weight(lines),
                         {"qty":6, "incompleteQty":4, "knownKg":121, "estimatedGeometry":True})
        import fitz
        with fitz.open(stream=render_marqt_pdf({}, {"customer":"Weight fixture", "lines":[full,partial,pending]}),
                       filetype="pdf") as doc:
            txt = "".join(p.get_text() for p in doc)
            self.assertIn("Partial window/door weight: 121.00 kg", txt)
            self.assertIn("excludes packing and racks", txt)

    def test_dgu_glass_counts_solid_layers_only_and_keeps_known_pane(self):
        pane = {"widthMm":1000,"heightMm":1000}
        with patch("WEOS.factory.glass_catalogue.get_glass", return_value={
            "makeup":"dgu","layersMm":[5,6],"thicknessMm":23,"airGapMm":12}):
            w = _window_unit_weight([{"lengthM":2, "weightKgPerM":1.5}],
                                    [pane, {"widthMm":0,"heightMm":1000}], "unit-dgu", estimated=True)
            self.assertEqual(w["knownGlassKg"], 27.5)
            self.assertEqual(w["knownSubtotalKg"], 32.5)
            self.assertIsNone(w["totalKg"])
