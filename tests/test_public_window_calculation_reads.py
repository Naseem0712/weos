"""Public window catalogue snapshots are bounded to one calculation/company."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from unittest.mock import patch
import pytest

from WEOS.api.public_mcp import Request, compute
from WEOS.factory import tenant_catalogue as cat
from WEOS.factory.glass_catalogue import get_glass
from WEOS.factory.woodenmax_minimul import minimul_public_preview
from WEOS.factory.woodenmax_rate_source import WOODENMAX_CATALOGUE_GST
from WEOS.learning import material_formulas as formulas


def test_public_window_batch_roundtrips_and_results():
    fixtures = [
        ("s25", 3), ("domal27", 3), ("minimal", 2), ("gulf35", 3),
        # One complete current glass catalogue per request is now required.
    ]
    for product, expected_reads in fixtures:
        req = Request(product=product, width_mm=1200, height_mm=2100)
        with patch.object(cat, "get_json_many", return_value={}) as batch, \
             patch.object(cat, "list_payloads", return_value=[]) as listed, \
             patch.object(cat, "get_json", return_value=None) as exact:
            result = compute(req)
            assert result["status"] == "indicative"
            assert result["total_before_gst"] > 0
            assert batch.call_count + listed.call_count == expected_reads
            assert exact.call_count == 0
        # If even the complete glass list is unavailable, fail closed instead of
        # exposing stale or possibly disabled options.
        with patch.object(cat, "get_json_many", return_value=None), \
             patch.object(cat, "list_payloads", side_effect=ConnectionError("simulated outage")), \
             patch.object(cat, "get_json", return_value=None):
            with pytest.raises(ConnectionError):
                compute(req)
        # Complete hardware snapshot list can fail while ordinary list reads succeed.
        def list_rows(*args, **kwargs):
            if kwargs.get("strict"):
                raise ConnectionError("simulated strict read outage")
            return []
        with patch.object(cat, "get_json_many", return_value=None), \
             patch.object(cat, "list_payloads", side_effect=list_rows), \
             patch.object(cat, "get_json", return_value=None):
            assert compute(req) == result


def test_minimul_updated_rate_and_concurrent_other_tenant():
    # A simulated database adapter, with distinct exact tenant keys; the live
    # calculator and its price/geometry functions are otherwise unchanged.
    token = cat.vendor_gst.set(None)
    try:
        shared_glass = get_glass("10mm_toughened")
    finally:
        cat.vendor_gst.reset(token)
    owner_key = f"vendor-catalogue:{WOODENMAX_CATALOGUE_GST}:glass:10mm_toughened"
    other_key = "vendor-catalogue:OTHER_TEST:glass:10mm_toughened"
    store = {owner_key: dict(shared_glass, rate=100), other_key: dict(shared_glass, rate=900)}
    def batch(keys):
        return deepcopy({key: store[key] for key in keys if key in store})
    @cat.memoize_export_catalogue_reads
    def other_tenant():
        token = cat.vendor_gst.set("OTHER_TEST")
        try:
            cat.prefetch_window_calculation_reads("minimul", glass_id="10mm_toughened")
            return get_glass("10mm_toughened")["rate"]
        finally:
            cat.vendor_gst.reset(token)
    with patch.object(cat, "get_json_many", side_effect=batch), \
         patch.object(cat, "get_json", side_effect=lambda k: deepcopy(store.get(k))):
        first = minimul_public_preview(width=1200, height=2100)
        store[owner_key]["rate"] = 200
        with ThreadPoolExecutor(max_workers=2) as pool:
            public = pool.submit(minimul_public_preview, width=1200, height=2100)
            other = pool.submit(other_tenant)
            second = public.result()
            assert other.result() == 900
        assert first["svg"] == second["svg"]
        assert second["priceBeforeGst"]["unitPrice"] > first["priceBeforeGst"]["unitPrice"]
        assert cat.vendor_gst.get() is None
        assert cat._export_reads.get() is None


def test_formula_snapshot_is_defensive_and_fresh_between_calculations():
    original = formulas.list_baseline_formulas
    @cat.memoize_export_catalogue_reads
    def calc():
        a = formulas.get_formula("glass")
        b = formulas.get_formula("glass")
        assert a == b and a is not b
        a["name"] = "changed by caller"
        assert formulas.get_formula("glass") == b
    with patch.object(formulas, "list_baseline_formulas", side_effect=original) as reads:
        calc()
        assert reads.call_count == 1
        calc()
        assert reads.call_count == 2
