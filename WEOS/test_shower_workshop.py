"""Validate site and purchasing reports through both paths without writing inventory."""
from unittest import TestCase
from unittest.mock import patch
from base64 import b64decode
import re

from WEOS.factory.materials_list import build_quote_materials_list
from WEOS.factory.workshop_export import render_workshop_export


def shower(i, finish="matt_black", origin="indian"):
    cfg = dict(widthMm=700,heightMm=700,operation="fixed",shape="straight",
               frameKind="profile",showerDesigner=True,profileOrigin=origin,
               outerChokhat=False,colour=finish)
    return dict(lineId=f"shower-test-{i}",product="shower_partition",width=700,height=700,
                qty=1,options={"shower":cfg},amount=123456.78)


class ShowerWorkshopTest(TestCase):
    def test_offcuts_reduce_purchase_and_do_not_cross_finish_or_origin(self):
        lines = [shower(1), shower(2), shower(3, "brush_gold"), shower(4, origin="imported")]
        pack = build_quote_materials_list(lines, customer="Synthetic")
        self.assertEqual(3, len(pack["showerPurchasePlan"]))
        shared, *others = pack["showerPurchasePlan"]
        self.assertEqual(2, shared["bars"])
        self.assertEqual(8, sum(len(b["cuts"]) for b in shared["allocations"]))
        # 700 mm stock pieces fit 4/bar; use a smaller cut to show real saved bars
        self.assertTrue(all(p["standalone"]==p["bars"]==1 for p in others))
        lines = [shower(1),shower(2),shower(3)]
        for l in lines:
            l.update(width=300,height=600)
        plan = build_quote_materials_list(lines,customer="Synthetic")["showerPurchasePlan"][0]
        self.assertLess(plan["bars"],plan["standalone"])
        self.assertTrue(any(len({c[0] for c in b["cuts"]})>1 for b in plan["allocations"]))
        self.assertTrue(all(b["left"]>=0 for b in plan["allocations"]))

    def test_shower_never_enters_window_nesting_in_a_mixed_estimate(self):
        shower_line = shower(1)
        legacy = dict(lineId="old-shower", product="shower_partition", width=800, height=2000)
        window = dict(product="window_2track", width=1200, height=1500, amount=40000)
        window_cost = {"lineId": "L2", "cost": {"ok": True, "total": 123, "nestGroups": []}}
        window_stock = dict(key="window_2track|interlock|black", sectionName="Slim interlock",
                            stdLengthFt=16, bars=1)
        with patch("WEOS.factory.design_cost.compute_quote_design_costs",
                   return_value={"lines": [window_cost], "purchaseList": [window_stock]}) as nesting:
            pack = build_quote_materials_list([shower_line, window, legacy], customer="Synthetic")
            sent = nesting.call_args.args[0]
            self.assertEqual([{**window, "lineId": "L2"}], sent)
        shower_row, window_row, legacy_row = pack["lines"]
        self.assertEqual(123, window_row["designCost"])
        self.assertNotEqual(123, shower_row.get("designCost"))
        self.assertFalse(legacy_row["geometryVerified"])
        self.assertIn("Reopen this shower", legacy_row["procurementIssues"][0])
        self.assertEqual([window_stock], pack["purchaseList"])
        self.assertEqual(1, len(pack["showerPurchasePlan"]))

    def test_specialty_line_cannot_use_stale_window_fallback(self):
        from WEOS.factory.line_kind import specialty_materials_world
        from WEOS.factory.design_cost import compute_design_cost, compute_quote_design_costs
        for product in ("shower_partition", "iron_fabrication", "glass_pergola",
                        "staircase_railing", "aluminium_louvers", "acp_cladding"):
            with self.subTest(product=product):
                line = {"product": product, "width": 900, "height": 2100, "system": "sliding",
                        "sectionSeries": "s35_gulf"}
                self.assertIsNotNone(specialty_materials_world(line))
                cost = compute_design_cost(line)
                self.assertEqual("specialty-materials", cost["reason"])
                self.assertFalse(cost.get("cutSpecs"))
                self.assertFalse(compute_quote_design_costs([line])["purchaseList"])
        railing = dict(product="glass_railing", system="sliding", sectionSeries="s35_gulf",
                       width=1000, height=1000, amount=10000)
        with patch("WEOS.factory.design_cost.compute_quote_design_costs") as nesting, \
                patch("WEOS.factory.design_cost.compute_design_cost") as compute:
            pack = build_quote_materials_list([railing], customer="Synthetic")
            nesting.assert_not_called()
            compute.assert_not_called()
        self.assertFalse(pack["purchaseList"])
        self.assertIn("No verified material list", pack["lines"][0]["procurementIssues"][0])

    def test_stale_window_series_does_not_change_shower_quote_price(self):
        from WEOS.factory.project_engine import _shower_line_result
        line = shower(1)
        line["options"]["shower"].update(saleUnit="opening", sellingRate=12000)
        clean = _shower_line_result(line, include_preview=False)
        stale = _shower_line_result(dict(line, system="sliding", sectionSeries="s35_gulf",
                                         trackCount=3), include_preview=False)
        self.assertEqual(clean["price"], stale["price"])
        self.assertGreater(stale["price"]["total"], 0)

    def test_shower_only_export_uses_its_own_stock_and_wider_bar_plan(self):
        a = shower(1)
        a.update(width=1600,height=2100)
        a["options"]["shower"].update(operation="hinged", halfWall=True,
            halfWallWidthMm=800, halfWallHeightMm=1050, outerChokhat=True)
        b = shower(2)
        with patch("WEOS.factory.design_cost.compute_quote_design_costs") as nesting:
            pack = build_quote_materials_list([a, b], customer="Synthetic")
            nesting.assert_not_called()
        html = render_workshop_export(pack, part="order")
        self.assertFalse(pack["purchaseList"])
        for bogus in ("Slim interlock", "Glass reducer", "<h2>Profile stock</h2>"):
            self.assertNotIn(bogus, html)
        self.assertIn("Profiles / full stock", html)
        self.assertIn('class="shower-reuse"', render_workshop_export(pack, part="cuts"))
        self.assertIn('data-label="Pieces in cutting order"', render_workshop_export(pack, part='cuts'))
        self.assertIn("Offcut left (mm)", render_workshop_export(pack, part="cuts"))

    def test_no_chokhat_exact_hinge_and_fixed_profiles_and_glass(self):
        for use_runs in (False, True):
            with self.subTest(use_runs=use_runs):
                line = shower(1)
                line.update(width=1600, height=2100, qty=2)
                cfg = line["options"]["shower"]
                cfg.update(operation="hinged", doorWidthMm=800)
                if use_runs:
                    cfg["showerRuns"] = [{"panels": [{"role": "fix", "widthMm": 800},
                                                   {"role": "openable", "widthMm": 800}]}]
                pack = build_quote_materials_list([line], customer="Synthetic")
                row = pack["lines"][0]
                self.assertTrue(row["geometryVerified"])
                self.assertEqual([2097, 797, 2089, 793], [m["lengthMm"] for m in row["materials"]])
                self.assertTrue(all(m["cutVerified"] and m["pcs"] == 2 for m in row["materials"]))
                self.assertEqual({(777, 2077, 2), (773, 2069, 2)},
                                 {(p["widthMm"], p["heightMm"], p["pieces"]) for p in pack["glassPanes"]})
                cuts = [c[2] for b in pack["showerPurchasePlan"][0]["allocations"] for c in b["cuts"]]
                self.assertEqual(sorted([2097, 797, 2089, 793]*4), sorted(cuts))
                report = render_workshop_export(pack)
                self.assertIn("773 × 2069", report)
                self.assertIn("777 × 2077", report)
                self.assertNotIn("ESTIMATE ONLY", report)

    def test_wall_sill_and_reserved_door_gap_are_not_double_deducted(self):
        line = shower(1)
        line.update(width=1600, height=2100)
        cfg = line["options"]["shower"]
        cfg["showerRuns"] = [{"panels": [{"role": "fix", "widthMm": 800, "baseMm": 1000},
                                       {"role": "openable", "widthMm": 800, "baseMm": 8}]}]
        pack = build_quote_materials_list([line], customer="Synthetic")
        panes = pack["lines"][0]["glass"]["panes"]
        self.assertEqual([(777, 1077), (773, 2069)], [(p["widthMm"], p["heightMm"]) for p in panes])

    def test_mixed_slim_rule_fixed_bay_and_one_door_side_deduction(self):
        for fixed_width, door_width, fixed_first in ((800,800,True), (700,900,False)):
            with self.subTest(fixed_width=fixed_width, door_width=door_width, fixed_first=fixed_first):
                line = shower(1)
                line.update(width=1600, height=2100)
                fixed = dict(role="fix", widthMm=fixed_width)
                door = dict(role="openable", widthMm=door_width, hingeSide="right" if fixed_first else "left")
                cfg = line["options"]["shower"]
                cfg.update(operation="hinged", outerChokhat=True, chokhatCutProfile="slim",
                    showerRuns=[dict(panels=[fixed,door] if fixed_first else [door,fixed],
                        wallSide="left" if fixed_first else "right", wallWidthMm=fixed_width, wallHeightMm=1050)])
                pack = build_quote_materials_list([line],customer="Synthetic")
                row = pack["lines"][0]
                self.assertTrue(row["geometryVerified"])
                self.assertEqual({(fixed_width-23,1027),(door_width-33,2063)},
                                 {(p["widthMm"],p["heightMm"]) for p in pack["glassPanes"]})
                stock = {p["spec"]:(p["stock"],p["bars"]) for p in pack["showerPurchasePlan"]}
                self.assertEqual((3000, 4), stock["16×45 mm slim"])
                self.assertEqual((3000, 3), stock["Slim Chokhat"])
                self.assertEqual([("Door head",door_width,1),("Door jambs",2100,2)],
                                 [(m["role"],m["lengthMm"],m["pcs"]) for m in row["materials"] if m["key"]=="chokhat"])
                hw = {h["name"]:h["qty"] for h in row["hardware"]}
                self.assertEqual(8, hw["45° connectors: door + fixed frames"])
                self.assertEqual(2, hw["45° connectors: Slim Chokhat"])
                self.assertNotIn("Outer door frame (chokhat) deductions pending", render_workshop_export(pack))

    def test_three_sided_chokhat_deducts_before_hinge_and_glass(self):
        for model, label, expected in (
            ("35mm", "35 mm Chokhat", (743, 2064, 723, 2044)),
            ("slim", "Slim Chokhat", (781, 2083, 761, 2063)),
        ):
            for runs in ((True,) if model == "slim" else (False, True)):
                with self.subTest(model=model, runs=runs):
                    line = shower(1)
                    line.update(width=800 if runs else 1600, height=2100)
                    cfg = line["options"]["shower"]
                    cfg.update(operation="hinged", doorWidthMm=800, outerChokhat=True, chokhatCutProfile=model)
                    if runs:
                        cfg["showerRuns"] = [{"panels": [{"role": "openable", "widthMm": 800}]}]
                    pack = build_quote_materials_list([line], customer="Synthetic")
                    row = pack["lines"][0]
                    self.assertEqual([expected[1], expected[0]],
                                     [m["lengthMm"] for m in row["materials"] if m["cutVerified"]])
                    self.assertEqual([(expected[2], expected[3])],
                                     [(p["widthMm"], p["heightMm"]) for p in pack["glassPanes"]])
                    html = render_workshop_export(pack)
                    self.assertIn(label, html)
                    self.assertIn(f"{expected[2]} × {expected[3]}", html)
                    self.assertIn("Confirm outer chokhat member fit", html)
                    self.assertNotIn("deductions pending", html)

    def test_named_rule_is_not_guessed_and_two_sided_corner_stays_on_hold(self):
        line = shower(1)
        line.update(width=1600, height=2100)
        cfg = line["options"]["shower"]
        cfg.update(operation="hinged", outerChokhat=True, chokhat="22×50 mm", doorWidthMm=800)
        pack = build_quote_materials_list([line], customer="Synthetic")
        self.assertFalse(pack["glassPanes"])
        cfg["chokhat"] = "Slim Chokhat"
        pack = build_quote_materials_list([line], customer="Synthetic")
        self.assertIn(767, [pane["widthMm"] for pane in pack["glassPanes"]])
        cfg["showerRuns"] = [{"panels": [{"role": "openable", "widthMm": 800}]},
                              {"panels": [{"role": "openable", "widthMm": 800}]}]
        pack = build_quote_materials_list([line], customer="Synthetic")
        self.assertFalse(pack["glassPanes"])
        self.assertIn("No verified three-sided", str(pack["lines"][0]["incomplete"]))

    def test_chokhat_cut_selector_preserves_quote_pricing(self):
        from WEOS.factory.project_engine import _shower_line_result
        line = shower(1)
        line.update(width=800, height=2100)
        cfg = line["options"]["shower"]
        cfg.update(operation="hinged", outerChokhat=True, doorWidthMm=800, saleUnit="opening", sellingRate=12000)
        baseline = _shower_line_result(line, include_preview=False)["price"]
        for model in ("35mm", "slim"):
            cfg["chokhatCutProfile"] = model
            self.assertEqual(baseline, _shower_line_result(line, include_preview=False)["price"])

    def test_clad_outer_frame_or_custom_profile_is_not_cut_ready(self):
        for options in ({"outerChokhat": True}, {"verticalProfile": "20×55 mm custom"},
                        {"frameKind": "frameless"}):
            with self.subTest(options=options):
                line = shower(1)
                line.update(width=1600, height=2100)
                line["options"]["shower"].update(operation="hinged", **options)
                pack = build_quote_materials_list([line], customer="Synthetic")
                self.assertFalse(pack["lines"][0]["geometryVerified"])
                self.assertEqual([], pack["glassPanes"])
                self.assertIn("ESTIMATE ONLY", render_workshop_export(pack))

    def test_telescopic_saved_catalogue_dimensions_and_mixed_track_stock(self):
        line = shower(1)
        line.update(width=2200, height=2100, qty=2)
        line["options"]["shower"] = {"partitionConfig": "1+2", "glassThicknessMm": 8}
        pack = build_quote_materials_list([line], customer="Synthetic")
        row = pack["lines"][0]
        self.assertTrue(row["geometryVerified"])
        p1 = [m for m in row["materials"] if m.get("sides") == "P1 · Fixed"]
        self.assertEqual([(2006,2),(743,2)], [(round(m["cutLengthM"]*1000),m["pcs"]) for m in p1])
        self.assertIn("projecting collar square (90°)", p1[1]["ends"])
        self.assertEqual({(723,1958,6)}, {(p["widthMm"],p["heightMm"],p["pieces"]) for p in pack["glassPanes"]})
        track_stock = [(m["stock"],m["pcs"]) for m in row["materials"]
                       if m["kind"] == "section_total" and m["name"].startswith("Top track")]
        self.assertEqual([("8 ft",1),("15 ft",1)], track_stock)
        html = render_workshop_export(pack)
        self.assertIn("723 × 1958", html)
        self.assertIn("2200", html)
        self.assertNotIn("Slim interlock", html)

    def test_generated_workshop_has_drawing_and_hardware_without_prices(self):
        line = shower(1)
        line.update(width=1600,height=2100)
        line["options"]["shower"].update(operation="hinged",halfWall=True,halfWallWidthMm=800,
                                          halfWallHeightMm=1050,hingesPerDoor=5,hingeType="flap",outerChokhat=True)
        pack=build_quote_materials_list([line],customer="Synthetic",include_elevations=True)
        self.assertTrue(pack["lines"][0]["glass"]["panes"][0]["templateRequired"])
        self.assertFalse(pack["lines"][0]["geometryVerified"])
        pages=[render_workshop_export(pack,part=p) for p in (None,"cuts","order")]
        for body in pages:
            self.assertNotIn("123456.78",body)
            self.assertNotIn("₹",body)
            self.assertIn("Flap hinge",body)
        self.assertIn("<td>5</td>",pages[1])
        self.assertIn("Cut / nominal span",pages[1])
        self.assertIn("sill 1050 mm",pages[1])
        self.assertIn("Shower bar reuse plan",pages[1])
        diagram=b64decode(re.search(r'data:image/svg\+xml;base64,([^"]+)',pages[1])[1]).decode()
        self.assertIn('data-quote-view="plan"',diagram)
        self.assertIn('data-quote-view="side"',diagram)

    def test_saved_workshop_keeps_owner_revision_and_approval_checks(self):
        from fastapi.testclient import TestClient
        from WEOS.api import server
        doc = dict(companyGst="36ABCDE1234F1Z9", quotationId="DEMO", customer="Synthetic",
                   status="approved", version=3, lines=[shower(1)])
        with patch("WEOS.factory.company_store.gst_for_session_token", return_value=doc["companyGst"]), \
                patch("WEOS.api.server.load_project", return_value=doc):
            client=TestClient(server.app)
            headers={"X-WEOS-Session":"synthetic"}
            base="/api/projects/synthetic/workshop/"
            self.assertEqual(409,client.get(base+"order",headers=headers,params={"version":2}).status_code)
            material=client.post("/api/quote/materials-list",json={"lines":doc["lines"],"customer":"Synthetic"})
            self.assertEqual(200,material.status_code,material.text[:150])
            self.assertIn("Profiles / full stock",material.text)
            self.assertIn("Dimensioned quote design",material.text)
            good=client.get(base+"order",headers=headers,params={"version":3})
            self.assertEqual(200,good.status_code,good.text[:150])
            self.assertIn("Profiles / full stock",good.text)
            self.assertNotIn("Dimensioned quote design", good.text)
            self.assertNotIn("Project ID", good.text)
            self.assertEqual("private, no-store",good.headers["cache-control"])
            doc["status"]="draft"
            self.assertEqual(409,client.get(base+"order",headers=headers).status_code)
