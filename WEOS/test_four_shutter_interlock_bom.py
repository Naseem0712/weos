"""Four sash physical stiles must agree with preview and workshop quantities."""
from unittest import TestCase
from copy import deepcopy
from WEOS.factory.product_setup import assign_sliding_interlocks
from WEOS.factory.product_loader import load_product
from WEOS.factory.design_cost import compute_design_cost
from WEOS.factory.materials_list import build_quote_materials_list
from WEOS.factory.glass_catalogue import seed_default_glass

def line(series="40mm_prestige", *, track=4, opening="side", height=2100, qty=1):
    return dict(product=series, sectionSeries=series, system="sliding", width=2800,
        height=height, qty=qty, trackCount=track, glassShutters=4,
        glass="10mm_toughened", opening=opening, serial="TEST")

class FourShutterInterlockBom(TestCase):
    @classmethod
    def setUpClass(cls):
        seed_default_glass(sync_products=False)

    def test_four_track_each_mating_pair_cost_cut_list_and_material_export(self):
        for opening in ("side","center"):
            for height, slim, renf in ((1200,6,0),(2100,3,3)):
                with self.subTest(opening=opening,height=height):
                    spec=line(opening=opening,height=height)
                    result=compute_design_cost(spec)
                    assignment=result["interlocks"]
                    self.assertEqual((assignment["slim"],assignment["renf"]),(slim,renf))
                    expect={"shutter_handle":2,"interlock_slim":slim,"interlock_renf":renf}
                    for use,n in expect.items():
                        self.assertEqual(sum(p["pcs"] for p in result["profiles"] if p["use"]==use),n)
                        self.assertEqual(sum(c["use"]==use for c in result["cutSpecs"]),n)
                    self.assertFalse(any(p["use"]=="meeting" for p in result["profiles"]))
                    self.assertFalse(any(p["use"]=="glass_reducer" for p in result["profiles"]))
                    pack=build_quote_materials_list([dict(spec,qty=2)],customer="Synthetic test")
                    mats=pack["lines"][0]["materials"]
                    for use,n in expect.items():
                        self.assertEqual(sum(x["pcs"] for x in mats if x["use"]==use),n)
                    ids={p["sectionId"] for p in result["profiles"] if p["use"].startswith("interlock")}
                    self.assertEqual(sum(r["qty"] for r in pack["materialsSummary"] if r["sectionId"] in ids),12)

    def test_center_2_or_3_track_stays_four_interlocks_and_meeting(self):
        for track in (2,3):
            result=compute_design_cost(line(track=track,opening="center"))
            c={p["use"]:p["pcs"] for p in result["profiles"]}
            self.assertEqual((c["shutter_handle"],c["interlock_slim"],c["interlock_renf"],c["meeting"]),(4,2,2,1))
        # A four-track stack must never be passed off as a two-track workshop drawing.
        result=compute_design_cost(line(track=2,opening="side"))
        self.assertFalse(result["geometryVerified"])
        self.assertIn("Four-shutter side stacking requires a defined 4-track section", " ".join(result["costIssues"]))

    def test_minimul_center_interlock_counts_with_real_profile_ids(self):
        prod=deepcopy(load_product("minimul"))
        # Synthetic fixture: verify plumbing, not actual supplier deductions.
        c=prod["minimulRules"]["cutInputs"]
        c.update({k:5 for k in c if k.endswith("Mm")})
        c.update(topShutterSection=8,meetingSection=8)
        prod["minimulRules"]["rates"].update(aluminiumPerKg=400,topShutterPlainPerRft=15,meetingPlainPerRft=15,hardwarePack4=11000)
        for height,slim,renf in ((1200,4,0),(2100,2,2)):
            result=compute_design_cost(line("minimul",track=2,opening="center",height=height),product=prod)
            self.assertTrue(result["costComplete"],result["costIssues"])
            for role,count in (("shutter_handle",4),("interlock_slim",slim),("interlock_renf",renf),("meeting",1)):
                self.assertEqual(sum(x["pcs"] for x in result["profiles"] if x["use"]==role),count)
                self.assertEqual(sum(x["use"]==role for x in result["cutSpecs"]),count)
        result=compute_design_cost(line("minimul",track=2,opening="side"),product=prod)
        self.assertEqual(result["issueType"],"configuration")

    def test_other_series_and_public_quote_not_changed(self):
        self.assertEqual(assign_sliding_interlocks(glass_count=4,track_count=4,opening="side",section_series="35mm_gulf")["totalInterlocks"],4)
        result=compute_design_cost(line(),public_quote=True)
        self.assertEqual(result["interlocks"]["totalInterlocks"],4)
