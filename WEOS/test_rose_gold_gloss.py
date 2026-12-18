from unittest import TestCase
from xml.etree import ElementTree as ET

from WEOS.factory.shower_engine import compute_shower, shower_svg
from WEOS.factory.woodenmax_telescopic import WoodenMaxTelescopicPreviewBody, telescopic_public_preview

NS = "{http://www.w3.org/2000/svg}"


class TestRoseGoldGloss(TestCase):
    def test_public_telescopic_gloss_preserves_price_geometry_and_glass(self):
        def preview(finish):
            return telescopic_public_preview(WoodenMaxTelescopicPreviewBody(
                width=2500, height=2400, configuration="1+2", finish=finish, designPreset="capsule"
            ))
        rose = preview("rose_gold")
        matte = preview("brush_gold")
        root = ET.fromstring(rose["svg"])
        other = ET.fromstring(matte["svg"])
        self.assertEqual(root.get("data-metal-sheen"), "glossy-rose-gold")
        self.assertIsNotNone(root.find(f".//{NS}linearGradient[@id='weosRoseGoldGloss']"))
        self.assertIsNone(other.get("data-metal-sheen"))
        dividers = root.findall(".//*[@data-divider-metal]")
        self.assertTrue(dividers)
        self.assertTrue(all(item.get("stroke") == "#ad6e60" for item in dividers))
        self.assertEqual(len(root.findall(".//*[@data-divider-glint]")), len(dividers))
        self.assertFalse(other.findall(".//*[@data-divider-glint]"))
        self.assertGreater(rose["supplyAmount"], 0)
        self.assertEqual(rose["widthMm"], matte["widthMm"])
        self.assertEqual(rose["trackCount"], matte["trackCount"])
        for root_node in (root, other):
            self.assertIsNotNone(root_node.find(".//*[@data-partition-plan]"))
        def glazing(root_node):
            return [(n.tag, n.attrib) for n in root_node.iter() if "data-glass-zone" in n.attrib]
        self.assertEqual(glazing(root), glazing(other))
        self.assertTrue(glazing(root))

    def test_shower_sheen_tracks_selected_colour_and_not_coded_finish(self):
        cfg = {"widthMm": 1500, "heightMm": 2100, "operation": "sliding"}
        rose = shower_svg(dict(cfg, colour="rose_gold"))
        matte = shower_svg(dict(cfg, colour="matt_black"))
        coded = shower_svg(dict(cfg, colour="rose_gold", powderCoatId="interpon_sn25an__t1"))
        self.assertIn('data-metal-sheen="glossy-rose-gold"', rose)
        self.assertNotIn('weosRoseGoldGloss', matte)
        self.assertNotIn('weosRoseGoldGloss', coded)
        self.assertIn('data-powder-coat="interpon_sn25an__t1"', coded)
