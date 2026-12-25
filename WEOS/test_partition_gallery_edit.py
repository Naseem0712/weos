"""Native gallery recipes, editable snapshots and public ready packages."""
from copy import deepcopy
from unittest import TestCase
from WEOS.factory.glass_partition_engine import compute_partition, partition_catalogue
from WEOS.factory.woodenmax_telescopic import (
    WoodenMaxTelescopicDesignBody, WoodenMaxTelescopicPreviewBody, telescopic_design_template,
    telescopic_public_options, telescopic_public_preview,
)

def cfg(key, width=2400, height=2100, **opts):
    return dict(partitionConfig=key,widthMm=width,heightMm=height,glassId="8mm_toughened",
                glassThicknessMm=8,colour="matt_black",**opts)

def template(preset,key,w=2400,h=2100):
    return telescopic_design_template(WoodenMaxTelescopicDesignBody(width=float(w),height=float(h),configuration=key,preset=preset))

class EditableGalleryTest(TestCase):
    def test_native_all_presets_all_layouts(self):
        presets=telescopic_public_options()["designPresets"]
        self.assertEqual(len(presets),30)
        for p in presets:
            for key,kit in partition_catalogue()["kits"].items():
                with self.subTest(preset=p["id"],layout=key):
                    q=compute_partition(cfg(key,partitionDesign=template(p["id"],key)))
                    self.assertEqual(len(q["panels"]),kit["fixed"]+kit["sliding"])
                    self.assertEqual(sum(x["role"]=="sliding" for x in q["panels"]),kit["sliding"])
                    self.assertTrue(q["costComplete"])
                    self.assertGreater(q["unitCost"],0)
                    self.assertEqual({x["widthMm"] for x in q["panels"]},{q["panelWidthMm"]})

    def test_edited_panel_keeps_recipe_and_new_leaves_repeat(self):
        source=template("geo-cross","1+1",1600,2000)
        source["panels"]["P1"]["dividers"][0]["start"]=40
        source["panels"]["P1"]["dividers"][0]["end"]=40
        source["galleryEditedPanels"]=["P1"]
        source["panels"]["P2"]["glass"]["1AA"]={"type":"plain","thickness":8,"colour":"clear"}
        first=compute_partition(cfg("1+1",1600,2000,partitionDesign=source))
        resized=compute_partition(cfg("1+3",3200,2200,partitionDesign=first["partitionDesignSnapshot"]))
        snap=resized["partitionDesignSnapshot"]
        self.assertEqual(len(resized["panels"]),4)
        self.assertEqual(snap["panels"]["P1"]["dividers"][0]["start"],40)
        self.assertEqual(snap["panels"]["P3"]["dividers"][0]["start"],50)
        self.assertEqual(snap["panels"]["P2"]["glass"]["1AA"]["type"],"plain")
        self.assertEqual(snap["galleryEditedPanels"],["P1"])
        self.assertEqual(snap["galleryConfiguration"],"1+3")
        self.assertTrue(resized["costComplete"])

    def test_whole_opening_path_remains_editable_and_scales(self):
        source=template("arch-full-opening","1+1",1600,2000)
        source["galleryAssemblyEdited"]=True
        path=source["assemblyPaths"][0]
        path["relativePoints"]=[[x, y*.92] for x,y in path["relativePoints"]]
        first=compute_partition(cfg("1+1",1600,2000,partitionDesign=source))
        q=compute_partition(cfg("1+3",3200,2200,partitionDesign=first["partitionDesignSnapshot"]))
        snap=q["partitionDesignSnapshot"]
        self.assertTrue(snap["galleryAssemblyEdited"])
        self.assertEqual(snap["assemblyPaths"][0]["relativePoints"],path["relativePoints"])
        self.assertEqual(snap["assemblyPaths"][0]["points"][31],[path["relativePoints"][31][0]*3200,path["relativePoints"][31][1]*2200])
        self.assertEqual(len(q["panels"]),4)

    def test_wider_vendor_leaf_can_use_two_bars(self):
        q=compute_partition(cfg("1+1",3300,2100))
        self.assertGreater(q["panelWidthMm"],1524)
        self.assertEqual(next(r for r in q["items"] if r["key"]=="horizontal")["qty"],4)
        self.assertTrue(q["costComplete"])

    def test_public_packages_auto_widths(self):
        options=telescopic_public_options()
        self.assertEqual(options["defaults"]["configuration"],"auto")
        for p in options["designPresets"]:
            for width,height in [(450,600),(1200,2000),(2400,2130),(3500,2100),(5200,2600),(7000,3048)]:
                with self.subTest(preset=p["id"],width=width,height=height):
                    package=deepcopy(p["readyPackage"])
                    self.assertEqual(package["configuration"],"auto")
                    q=telescopic_public_preview(WoodenMaxTelescopicPreviewBody(width=float(width),height=float(height),designPreset=p["id"],**package))
                    self.assertGreater(q["layoutDecision"]["panelWidthMm"],0)
                    self.assertGreater(q["layoutDecision"]["panelCount"],1)
