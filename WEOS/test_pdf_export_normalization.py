from unittest import TestCase

from WEOS.factory.product_setup import normalize_setup, normalize_track_option
from WEOS.factory.tenant_catalogue import memoize_export_catalogue_reads, memoize_export_normalization, vendor_gst


class ExportNormalizationTest(TestCase):
    def test_reuses_only_exact_inputs_in_same_workspace_and_export(self):
        calls = []

        @memoize_export_normalization
        def build(raw):
            calls.append((vendor_gst.get(), repr(raw)))
            return {"items": list(raw.items())}

        @memoize_export_catalogue_reads
        def once():
            first = build({"a": 1, "b": 2})
            first["items"].clear()
            self.assertEqual(build({"a": 1, "b": 2})["items"], [("a", 1), ("b", 2)])
            self.assertEqual(build({"b": 2, "a": 1})["items"], [("b", 2), ("a", 1)])
            token = vendor_gst.set("WORKSPACE_B")
            try:
                build({"a": 1, "b": 2})
            finally:
                vendor_gst.reset(token)

        for count in (3, 6):
            once()
            self.assertEqual(len(calls), count)
        build({"a": 1, "b": 2})
        self.assertEqual(len(calls), 7)

    def test_normalized_series_results_equal_uncached_public_path(self):
        option = {"id": "3", "trackCount": 3, "sides": {"top": {"name": "Top", "faceMm": 41, "weightKgPerM": 1.4}}}
        raw = {"type": "sliding", "sliding": {"activeTrackOption": "3", "trackOptions": [option]}}
        expected = normalize_setup(raw)
        expected_track = normalize_track_option(option)

        @memoize_export_catalogue_reads
        def cached():
            self.assertEqual(normalize_setup(raw), expected)
            row = normalize_setup(raw)
            row["sliding"].clear()
            self.assertEqual(normalize_setup(raw), expected)
            self.assertEqual(normalize_track_option(option), expected_track)

        cached()
