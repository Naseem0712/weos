"""Live editor inputs are batched per calculation, per verified tenant."""
from unittest import TestCase
from unittest.mock import patch
from WEOS.factory import tenant_catalogue as cat


class EditorCatalogueRoundtripTest(TestCase):
    def test_complete_hardware_snapshot_reuses_positive_and_negative_exact_lookups(self):
        calls=[]
        records={
            "A":[{"key":"vendor-catalogue:A:hardware:wheel","payload":{"id":"wheel","rate":100,"details":{"weight":.2}}}],
            "B":[{"key":"vendor-catalogue:B:hardware:wheel","payload":{"id":"wheel","rate":200,"details":{"weight":.4}}}],
        }
        def list_rows(_kind,prefix,strict=False):
            gst=cat.vendor_gst.get()
            calls.append((gst,prefix,strict))
            assert prefix==f"vendor-catalogue:{gst}:hardware:"
            # Deliberately simulate a widened SQL LIKE result from a different tenant.
            return records[gst]+[{"key":"vendor-catalogue:OTHER:hardware:rogue","payload":{"id":"rogue","rate":99999}}]
        @cat.memoize_export_catalogue_reads
        def run(gsts):
            for gst,rate in gsts:
                token=cat.vendor_gst.set(gst)
                try:
                    cat.prefetch_calculation_kind("hardware")
                    assert cat.read("hardware","missing") is None
                    assert cat.read("hardware","rogue") is None
                    assert cat.read("hardware","wheel")["rate"]==rate
                    for _ in range(8):
                        merged=cat.merge("hardware",[{"id":"wheel","rate":0}])
                        assert len(merged)==1 and merged[0]["rate"]==rate
                        merged[0]["details"]["weight"]=999
                    assert cat.read("hardware","wheel")["details"]["weight"]!=999
                finally:cat.vendor_gst.reset(token)
        with patch.object(cat,"list_payloads",side_effect=list_rows),patch.object(cat,"get_json",side_effect=AssertionError("complete snapshot should not need extra read")):
            run([("A",100),("B",200),("A",100)])
            records["A"][0]["payload"]["rate"]=120
            run([("A",120)])
        assert calls==[("A","vendor-catalogue:A:hardware:",True),("B","vendor-catalogue:B:hardware:",True),("A","vendor-catalogue:A:hardware:",True)]

    def test_failed_complete_lookup_never_treats_missing_as_absent(self):
        @cat.memoize_export_catalogue_reads
        def run():
            token=cat.vendor_gst.set("A")
            try:
                cat.prefetch_calculation_kind("hardware")
                assert cat.read("hardware","wheel")=={"id":"wheel","rate":150}
                assert cat.read("hardware","wheel")=={"id":"wheel","rate":150}
            finally:cat.vendor_gst.reset(token)
        with patch.object(cat,"list_payloads",side_effect=ConnectionError("storage busy")),patch.object(cat,"get_json",return_value={"id":"wheel","rate":150}) as exact:
            run()
            assert exact.call_count==1

    def test_write_invalidates_complete_list_and_negative_exact_entry(self):
        state=[]
        def list_rows(_kind,prefix,strict=False):
            return list(state)
        def put(key,kind,row):
            state.append({"key":key,"payload":row})
            return True
        @cat.memoize_export_catalogue_reads
        def run():
            token=cat.vendor_gst.set("A")
            try:
                cat.prefetch_calculation_kind("hardware")
                assert cat.read("hardware","wheel") is None
                cat.write("hardware","wheel",{"id":"wheel","rate":90})
                cat.prefetch_calculation_kind("hardware")
                assert cat.read("hardware","wheel")["rate"]==90
                assert cat.merge("hardware",[])[0]["rate"]==90
            finally:cat.vendor_gst.reset(token)
        with patch.object(cat,"list_payloads",side_effect=list_rows) as listed,patch.object(cat,"get_json",side_effect=AssertionError("complete lookup")),patch.object(cat,"put_json",side_effect=put):
            run()
            assert listed.call_count==2

    def test_repeated_merge_without_complete_prefetch_queries_once(self):
        rows=[{"key":"vendor-catalogue:A:hardware:x","payload":{"id":"x","rate":3}}]
        @cat.memoize_export_catalogue_reads
        def run():
            tok=cat.vendor_gst.set("A")
            try:
                for _ in range(8):
                    assert cat.merge("hardware",[{"id":"x","rate":1}])==[{"id":"x","rate":3}]
            finally:cat.vendor_gst.reset(tok)
        with patch.object(cat,"list_payloads",return_value=rows) as listed:
            run()
            assert listed.call_count==1

    def test_real_ui_endpoints_batch_preview_and_quote_reads(self):
        from WEOS.api.server import api_preview, api_quote_live, PreviewRequest, LivePriceRequest
        args=dict(product="40mm_prestige",sectionSeries="40mm_prestige",width=4100,height=2400,
                  trackCount=4,glassShutters=4,opening="side",system="sliding",productType="sliding",
                  glass="5mm_clear_toughened")
        token=cat.vendor_gst.set("A")
        try:
            with patch.object(cat,"get_json_many",return_value={}) as exact_batch, \
                 patch.object(cat,"list_payloads",return_value=[]) as listed, \
                 patch.object(cat,"get_json",return_value=None) as exact:
                preview=api_preview(PreviewRequest(**args))
                assert preview.get("svg")
                assert exact_batch.call_count==1 and exact.call_count==0 and listed.call_count==0
                exact_batch.reset_mock();exact.reset_mock();listed.reset_mock()
                quote=api_quote_live(LivePriceRequest(**dict(args,lookupSavedRate=False,editorPricingOnly=True)))
                assert float(quote["cost"]["total"])>0
                assert exact_batch.call_count==1, exact_batch.call_count
                assert listed.call_count==1, listed.call_count
                assert exact.call_count==0, exact.call_count
        finally:cat.vendor_gst.reset(token)
