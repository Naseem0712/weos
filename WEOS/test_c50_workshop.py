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
        self.assertEqual(p["state"], "sized", p)
        self.assertEqual(len(p["panes"]), 4)
        self.assertEqual([x["position"] for x in p["panes"]],
                         ["R1P1 (fix)", "R2P1 (door)", "R2P2.1 (fix)", "R2P2.2 (door)"])
        dividers = [x for x in p["cuts"] if x["sectionId"] == "20702"]
        self.assertEqual(len(dividers), 3)
        self.assertAlmostEqual(dividers[0]["lengthM"] * 1000, 1548.88)
        self.assertTrue(all(x["clearSpanMm"] is None for x in dividers))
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
        self.assertTrue(pack["purchaseList"])
        self.assertTrue(all(x["buyBlocked"] and x["bars"] is None and x["proposedBars"] for x in pack["purchaseList"]))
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


class C40WorkshopTests(TestCase):
    def test_c40_sgu_clipless_sash_uses_twelve_mm_bite(self):
        from WEOS.factory.c50_workshop import C40_SERIES, build_casement_workshop_plan as workshop
        line = job(product=C40_SERIES, sectionSeries=C40_SERIES)
        for role in ("casement", "door", "top_hung"):
            result = workshop(dict(line, system=role))
            self.assertEqual(result["state"], "sized", result)
            self.assertEqual((result["openingHeightMm"], result["openingWidthMm"]), (951, 451))
            self.assertEqual([round(c["lengthM"] * 1000) for c in result["cuts"]], [1000, 500, 963, 463])
            self.assertEqual([(g["heightMm"], g["widthMm"]) for g in result["panes"]], [(878, 378)])
            self.assertFalse(any(c["use"] == "glass_clip" for c in result["cuts"]))

    def test_fixed_and_mixed_keep_clip_and_mullion_checks_isolated(self):
        from WEOS.factory.c50_workshop import C40_SERIES, build_casement_workshop_plan as workshop
        line = job(product=C40_SERIES, sectionSeries=C40_SERIES)
        fixed = workshop(dict(line, system="fixed"))
        self.assertEqual((fixed["panes"][0]["heightMm"], fixed["panes"][0]["widthMm"]), (946, 446))
        self.assertEqual([c["sectionId"] for c in fixed["cuts"][-2:]], ["20509", "20509"])
        self.assertAlmostEqual(fixed["cuts"][-1]["lengthM"] * 1000, 421.8)
        mixed = dict(line, width=1600, casementLayout={"panels": [{"role":"fix"}, {"role":"door"}]})
        with_sgu = workshop(mixed)
        self.assertEqual(len(with_sgu["panes"]), 2)
        self.assertEqual([c["sectionId"] for c in with_sgu["cuts"] if c["use"] == "mullion"], ["20518"])
        with_dgu = workshop(dict(mixed, glass="dgu_6_12_6"))
        self.assertEqual(len(with_dgu["panes"]), 2)
        self.assertFalse(any("DGU sash profile" in reason for reason in with_dgu["checks"]))
        pack = build_quote_materials_list([line], customer="Synthetic C40")
        html = render_workshop_export(pack)
        self.assertIn("378 × 878",html)
        self.assertIn("20519 Outer frame",html)
        self.assertNotIn("Glass clip (SGU)",html)
        self.assertTrue(pack["purchaseList"])
        self.assertTrue(all(x["source"] == "exact-workshop" for x in pack["purchaseList"]))
        import fitz
        from WEOS.factory.pdf_engine import build_factory_pdf_bytes
        with fitz.open(stream=build_factory_pdf_bytes({"lines":[line]}),filetype="pdf") as doc:
            pdf = " ".join(p.get_text() for p in doc)
        self.assertIn("378 x 878 mm",pdf)
        self.assertNotIn("Glass clip (SGU)",pdf)

    def test_c40_dgu_specific_sash_clip_glass_and_weight(self):
        from WEOS.factory.c50_workshop import C40_SERIES, build_casement_workshop_plan as workshop
        line = job(product=C40_SERIES, sectionSeries=C40_SERIES, glass="dgu_6_12_6")
        result = workshop(line)
        self.assertEqual(result["state"], "sized")
        self.assertEqual(result["glazingUnit"], "DGU")
        self.assertEqual([c["sectionId"] for c in result["cuts"]], ["20519", "20519", "20525", "20525", "c40-dgu-clip", "c40-dgu-clip"])
        self.assertEqual([round(c["lengthM"] * 1000, 1) for c in result["cuts"]], [1000, 500, 963, 463, 851.8, 322.6])
        self.assertEqual((result["panes"][0]["heightMm"], result["panes"][0]["widthMm"]), (847, 347))
        self.assertAlmostEqual(result["glassKgPerWindow"], .847 * .347 * 30, delta=.001)
        fixed = workshop(dict(line, system="fixed"))
        self.assertEqual(fixed["cuts"][-1]["name"], "DGU clip")
        self.assertAlmostEqual(fixed["cuts"][-1]["lengthM"] * 1000, 421.8)
        pack = build_quote_materials_list([line], customer="Synthetic C40")
        html = render_workshop_export(pack)
        for label in ("20525 Door sash", "DGU clip", "347 × 847", "322.6"):
            self.assertIn(label, html)
        self.assertNotIn("20509 Glass clip", html)
        import fitz
        from WEOS.factory.pdf_engine import build_factory_pdf_bytes
        with fitz.open(stream=build_factory_pdf_bytes({"lines": [line]}), filetype="pdf") as doc:
            pdf = " ".join(p.get_text() for p in doc)
        for label in ("20525 Door sash", "DGU clip", "347 x 847 mm", "322.6 mm"):
            self.assertIn(label, pdf)

    def test_mullion_cuts_use_the_two_actual_support_faces(self):
        from WEOS.factory.c50_workshop import SERIES, C40_SERIES, build_casement_workshop_plan as workshop
        def lengths(result):
            return [round(c["lengthM"]*1000, 2) for c in result["cuts"] if c["use"]=="mullion"]
        for series, outer, face in ((SERIES,25.56,33),(C40_SERIES,24.5,25.2)):
            line = job(product=series,sectionSeries=series,width=1600,height=1800)
            def pair():
                return {"panels":[{"role":"fix"},{"role":"fix"}]}
            # In a single band, the vertical mullion is between two outer faces.
            p = workshop(dict(line,casementLayout={"bands":[pair()]}))
            self.assertEqual(lengths(p), [round(1800-2*outer,2)])
            # Middle band's vertical meets two transoms; top/bottom meet outer
            # plus transom. At every adjacency the layout removed the faces once.
            p = workshop(dict(line,casementLayout={"bands":[pair(),pair(),pair()]}))
            h=round((1800-2*outer-2*face)/3,2)
            tr=round(1600-2*outer,2)
            self.assertEqual(lengths(p), [h,tr,h,tr,h])
            # Unequal top/bottom bays stated as actual clear heights. The
            # middle bay takes exactly the balance between the bearing faces.
            top,bottom=pair(),pair()
            top["heightMm"],bottom["heightMm"]=450,500
            p = workshop(dict(line,casementLayout={"bands":[top,pair(),bottom]}))
            self.assertEqual(lengths(p),[450,tr,round(1800-2*outer-2*face-950,2),tr,500])

    def test_casement_stock_warning_is_separate_from_mullion_cut(self):
        from WEOS.factory.c50_workshop import C40_SERIES
        from WEOS.test_workshop_export import opening
        line = job(product=C40_SERIES, sectionSeries=C40_SERIES, width=1200, height=1200,
                   casementLayout={"panels":[{"role":"fix"},{"role":"fix"}]})
        pack = build_quote_materials_list([line,opening(2)],customer="Synthetic mixed")
        report = render_workshop_export(pack)
        self.assertIn("20518 Mullion / transom",report)
        self.assertIn("20518 Mullion / transom",report)
        self.assertIn("1151",report)
        self.assertNotIn("Clear span only; verify end engagement", report)
        self.assertFalse(pack["lines"][0]["stockPlanPending"])
        self.assertFalse(pack["lines"][1]["stockPlanPending"])
        self.assertTrue(pack["purchaseList"])
        self.assertTrue(any(item.get("sectionId") == "20518" and item.get("source") == "exact-workshop" for item in pack["purchaseList"]))
        self.assertTrue(any(not item["key"].startswith(C40_SERIES) for item in pack["purchaseList"]))

class CalculatedCasementFactoryTests(TestCase):
    def test_calculated_panes_do_not_replace_glass_selection(self):
        raw = job(glass="dgu_6_12_6")
        expected = plan(raw)
        calculated = dict(raw, glass=[{"name":"Glass 1", "width":340, "height":840, "qty":1}] * 12,
                          options={"glass":"dgu_6_12_6", "system":"casement"})
        actual = plan(calculated)
        self.assertEqual(actual["glazingUnit"], "DGU")
        self.assertEqual(actual["panes"], expected["panes"])
        self.assertEqual(actual["glassKgPerWindow"], expected["glassKgPerWindow"])
        # No saved glass selection means HOLD, not arbitrary SGU substitution.
        held = plan(dict(calculated, options={"system":"casement"}))
        self.assertEqual(held["state"], "hold")
        self.assertEqual(held["panes"], [])
