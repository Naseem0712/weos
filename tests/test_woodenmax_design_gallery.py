import unittest
from fastapi import HTTPException
from pydantic import ValidationError

from WEOS.api.server import api_woodenmax_telescopic_design
from WEOS.factory.glass_partition_engine import compute_partition
from WEOS.factory.tenant_catalogue import vendor_gst
from WEOS.factory.partition_gallery_patterns import VENDOR_LAYOUT_PRESETS
from WEOS.factory.woodenmax_telescopic import (
    PRESET_LABELS, DECORATIVE_PRESETS, WoodenMaxTelescopicDesignBody,
    telescopic_design_template,
)


class WoodenMaxDesignGalleryTest(unittest.TestCase):
    def body(self, preset):
        return WoodenMaxTelescopicDesignBody(
            width=2700, height=2438.4, configuration="1+2", preset=preset
        )

    def test_all_native_templates_render_and_have_no_prices(self):
        for preset in [*PRESET_LABELS, *DECORATIVE_PRESETS, *VENDOR_LAYOUT_PRESETS]:
            with self.subTest(preset=preset):
                template = telescopic_design_template(self.body(preset))
                self.assertEqual(set(template), {"panels"})
                self.assertEqual(set(template["panels"]), {"P1", "P2", "P3"})
                for rules in template["panels"].values():
                    self.assertEqual(set(rules), {"glass", "dividers"})
                    self.assertNotRegex(str(rules), r"(?i)rate|price|cost|markup|customer")
                q = compute_partition({"widthMm": 2700, "heightMm": 2438.4, "qty": 1,
                                       "partitionConfig": "1+2", "glassThicknessMm": 8,
                                       "glassId": "8mm_toughened", "partitionDesign": template,
                                       "colour":"matt_black"})
                self.assertEqual(len(q["panels"]), 3)

    def test_scope_and_rate_independence(self):
        with self.assertRaises(HTTPException) as e:
            api_woodenmax_telescopic_design(self.body("capsule"))
        self.assertEqual(e.exception.status_code, 401)
        results=[]
        for workspace, rate in [("36AAAAA0000A1Z1", 1400), ("36BBBBB0000B1Z1", 2800)]:
            token = vendor_gst.set(workspace)
            try:
                template = telescopic_design_template(self.body("capsule"))
                response = api_woodenmax_telescopic_design(self.body("capsule"))
                self.assertEqual(response.status_code, 200)
                quote = compute_partition({"widthMm":2700,"heightMm":2438.4,"qty":1,
                                           "partitionConfig":"1+2","glassThicknessMm":8,
                                           "glassId":"8mm_toughened","colour":"matt_black",
                                           "partitionDesign":template,
                                           "partitionSetup":{"verticalRate":rate}})
                results.append((response.body, quote["unitCost"]))
            finally:
                vendor_gst.reset(token)
        self.assertEqual(results[0][0], results[1][0])
        self.assertLess(results[0][1], results[1][1])
        with self.assertRaises(ValidationError):
            WoodenMaxTelescopicDesignBody(**self.body("capsule").model_dump(), sellingRate=1)
