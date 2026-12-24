from collections import Counter
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from WEOS.factory import tenant_catalogue as cat
from WEOS.factory.materials_list import build_quote_materials_list


class LargeWorkshopCatalogueReads(TestCase):
    def test_native_builder_uses_fewer_catalogue_reads_without_changing_output(self):
        lines = [
            dict(lineId=f"W{i}", product="25mm_prestige", sectionSeries="25mm_prestige",
                 system="sliding", width=1875, height=1465, qty=3,
                 glass="5mm_clear_toughened", colour="white", sellingRate=635.80,
                 saleUnit="sqft", trackCount=2, glassShutters=2, opening="side", mesh=False)
            for i in range(1, 4)
        ]
        def run(builder):
            counts = Counter()
            def get(key, **kwargs):
                counts["exact"] += 1
                return None
            def many(keys, **kwargs):
                counts["batch"] += 1
                return {}
            def listing(*args, **kwargs):
                counts["list"] += 1
                return []
            with patch.object(cat,"get_json",get), patch.object(cat,"get_json_many",many), patch.object(cat,"list_payloads",listing):
                result = builder(deepcopy(lines), include_elevations=True)
            return result, counts
        token = cat.vendor_gst.set("synthetic_tenant")
        try:
            baseline, old = run(build_quote_materials_list.__wrapped__)
            improved, new = run(build_quote_materials_list)
        finally:
            cat.vendor_gst.reset(token)
        self.assertEqual(len(improved["lines"]), 3)
        self.assertEqual(improved, baseline)
        self.assertGreater(old["exact"], new["exact"])
        self.assertGreater(sum(old.values()), sum(new.values()))
