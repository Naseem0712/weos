import unittest

from WEOS.factory.design_cost import compute_design_cost
from WEOS.factory.materials_list import build_quote_materials_list
from WEOS.factory.mesh_addon import persist_mesh_addon_options, mesh_fabric_for_line
from WEOS.factory.product_setup import list_wheel_options_for_weight


class MeshGrades(unittest.TestCase):
    def test_same_sash_and_factory_quantities_while_rate_changes(self):
        for series in ("27mm_domal", "35mm_gulf", "40mm_prestige"):
            base = dict(product=series, sectionSeries=series, system="sliding",
                        width=1500, height=1200, trackCount=3, qty=2, glassShutters=2,
                        mesh=True, meshShutters=2, glass="6mm_toughened", colour="white")
            original = compute_design_cost(dict(base, meshType="standard"))
            for kind, rate in (("regular", 25), ("premium", 110), ("classic", 100), ("standard", 150)):
                with self.subTest(series=series, kind=kind):
                    line = dict(base, meshType=kind)
                    result = compute_design_cost(line)
                    fabric = result["mesh"]
                    self.assertEqual(fabric["rate"], rate)
                    self.assertEqual(fabric["fabricCutsMm"], original["mesh"]["fabricCutsMm"])
                    self.assertEqual(result["aluminiumCost"], original["aluminiumCost"])
                    self.assertEqual(result["coatingCost"], original["coatingCost"])
                    self.assertEqual(result["meshCost"], round(fabric["areaSqft"] * rate, 2) * base["qty"])
                    opts = persist_mesh_addon_options({}, line, None)
                    self.assertEqual(mesh_fabric_for_line({"options": opts, **base})["type"], kind)
                    mats = build_quote_materials_list([line])
                    mesh_rows = [r for r in mats["lines"][0]["materials"] if r["kind"] == "mesh"]
                    self.assertEqual(len(mesh_rows), 1)
                    self.assertEqual(mesh_rows[0]["unitRate"], rate)
                    wheels = [r for r in mats["hardwareSummary"] if r["name"].endswith("Domal mesh wheel")]
                    self.assertEqual(len(wheels), 1)
                    self.assertEqual(wheels[0]["qty"], 8)
                    hardware = [r for r in mats["lines"][0]["hardware"]
                                if r.get("source") == "sliding.hardwarePack.meshWheels"]
                    self.assertEqual([(r["qty"], r["unitRate"]) for r in hardware], [(4, 25)])
            addon = compute_design_cost(dict(base, meshType="rolling", meshShutters=0))
            self.assertIsNone(addon["selectedMeshWheel"])
            self.assertEqual(addon["mesh"]["rate"], 450)

    def test_glass_wheel_library_filter_unchanged(self):
        self.assertFalse(any(r["id"] == "hw_workshop_domal_wheel" for r in list_wheel_options_for_weight()))
        wheel = list_wheel_options_for_weight(for_mesh=True)[0]
        self.assertEqual((wheel["id"], wheel["unit"], wheel["qtyPerShutter"]),
                         ("hw_workshop_domal_wheel", "PC", 2))
