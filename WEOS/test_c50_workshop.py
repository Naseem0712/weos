from unittest import TestCase

from WEOS.factory.c50_workshop import SERIES, build_c50_workshop_plan as plan
from WEOS.factory.materials_list import build_quote_materials_list
from WEOS.factory.workshop_export import render_workshop_export


def job(**kw):
    return dict(dict(product=SERIES, sectionSeries=SERIES, system="casement",
                     height=1000, width=500, qty=2, glass="6mm_toughened",
                     sellingRate=1200, lineId="c50-test"), **kw)


class C50WorkshopTests(TestCase):
    def test_confirmed_openable_and_fixed_example(self):
        op = plan(job())
        self.assertEqual((op["openingWidthMm"], op["openingHeightMm"]), (448.88, 948.88))
        self.assertEqual(op["panes"], [dict(position="R1P1 (openable)", widthMm=342, heightMm=842, qty=1)])
        self.assertEqual([round(x["lengthM"] * 1000, 2) for x in op["cuts"]],
                         [1000, 500, 965, 465, 847.02, 305.42])
        fixed = plan(job(system="fixed"))
        self.assertEqual([(x["widthMm"], x["heightMm"]) for x in fixed["panes"]], [(444, 944)])
        self.assertEqual(len(fixed["cuts"]), 4)
        self.assertAlmostEqual(fixed["cuts"][-1]["lengthM"] * 1000, 407.28)
        self.assertEqual(plan(job(system="top_hung"))["panes"][0]["position"], "R1P1 (top_hung)")

    def test_mixed_transom_mullion_and_local_division(self):
        layout = {"bands": [
            {"heightMm": 450, "panels": [{"role": "fix"}]},
            {"heightMm": 1250, "panels": [{"role": "door"}, {"role": "fix", "subdivision":
                {"axis": "horizontal", "children": [{"role": "fix"}, {"role": "door"}]}}]},
        ]}
        p = plan(job(width=1600, height=1800, casementLayout=layout))
        self.assertEqual(p["state"], "review", p)
        self.assertEqual(len(p["panes"]), 4)
        self.assertEqual([x["position"] for x in p["panes"]],
                         ["R1P1 (fix)", "R2P1 (door)", "R2P2.1 (fix)", "R2P2.2 (door)"])
        dividers = [x for x in p["cuts"] if x["sectionId"] == "20702"]
        self.assertEqual(len(dividers), 3)
        self.assertEqual(dividers[0]["clearSpanMm"], 1548.88)
        self.assertTrue(all(x["lengthM"] is None for x in dividers))
        split = plan(job(width=1200, glassShutters=2, fixShutters="1"))
        self.assertEqual([x["position"] for x in split["panes"]], ["R1P1 (fix)", "R1P2 (openable)"])

    def test_unverified_configurations_do_not_export_nominal_cuts(self):
        for bad in (job(glass=""), job(width=110),
                    job(casementLayout={"panels": [{"role": "sliding"}]}),
                    job(frameType="with_grill")):
            self.assertEqual(plan(bad)["state"], "hold")
            self.assertFalse(plan(bad)["panes"])
        self.assertIsNone(plan(job(sectionSeries="40mm_casement_standard")))

    def test_workshop_and_factory_pdf_use_same_glass_and_clips(self):
        from WEOS.factory.pdf_engine import build_factory_pdf_bytes
        import fitz

        line = job(doorSize="slim")
        pack = build_quote_materials_list([line], customer="Test only")
        self.assertEqual(pack["glassPanes"][0]["pieces"], 2)
        self.assertEqual(pack["purchaseList"], [])
        report = render_workshop_export(pack)
        self.assertIn("305.42", report)
        self.assertIn("342 × 842", report)
        with fitz.open(stream=build_factory_pdf_bytes({"customer": "Test only", "lines": [line],
                       "optimization": {"purchaseList": [{"item": "Do not print legacy stock", "qty": 3}]}}),
                       filetype="pdf") as doc:
            result = "\n".join(page.get_text() for page in doc)
        self.assertIn("305.42", result)
        self.assertIn("342 x 842 mm", result)
        self.assertNotIn("Do not print legacy stock", result)

    def test_dgu_and_sgu_share_cut_dimensions_but_not_mass_or_label(self):
        for system in ("casement", "fixed", "top_hung"):
            sg = plan(job(system=system))
            dg = plan(job(system=system, glass="dgu_6_12_6"))
            self.assertEqual(sg["panes"], dg["panes"])
            self.assertEqual([c["lengthM"] for c in sg["cuts"]], [c["lengthM"] for c in dg["cuts"]])
            self.assertEqual(dg["glazingUnit"], "DGU")
            self.assertIn("DGU", dg["cuts"][-1]["name"])
            self.assertAlmostEqual(dg["glassKgPerWindow"], 2 * sg["glassKgPerWindow"], delta=.002)
        pack = build_quote_materials_list([job(glass="dgu_6_12_6")], customer="Demo")
        self.assertIn("DGU glass only: 8.639 kg/window", render_workshop_export(pack))
