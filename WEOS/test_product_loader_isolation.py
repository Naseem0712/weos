"""A load owns its rule tree, including any borrowed engineering defaults."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from WEOS.factory import product_loader as loader


class TestProductLoaderIsolation(TestCase):
    def test_product_and_borrowed_defaults_are_fresh(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            default = root / loader.DEFAULT_PRODUCT_ID
            linked = root / "sliding-test"
            (default / "rules").mkdir(parents=True)
            linked.mkdir()
            (default / "product.json").write_text('{"id":"29mm_sliding"}', encoding="utf-8")
            (default / "rules" / "hardware.json").write_text(
                '[{"options":{"rate":250}}]', encoding="utf-8"
            )
            (linked / "product.json").write_text(
                '{"id":"sliding-test","status":"stub","catalogue":{"profiles":[{"width":40}]}}',
                encoding="utf-8"
            )
            with patch.object(loader, "PRODUCTS_DIR", root):
                first = loader.load_product("sliding-test", strict=False)
                first["hardware"][0]["options"]["rate"] = 0
                first["catalogue"]["profiles"][0]["width"] = 999
                second = loader.load_product("sliding-test", strict=False)
                base = loader.load_product(loader.DEFAULT_PRODUCT_ID, strict=False)
                self.assertEqual(second["hardware"][0]["options"]["rate"], 250)
                self.assertEqual(second["catalogue"]["profiles"][0]["width"], 40)
                self.assertEqual(base["hardware"][0]["options"]["rate"], 250)
