"""The fast editor must use manufacturing geometry without calculating a BOM."""
from unittest.mock import patch

from WEOS.factory import pipeline, structural_catalogue
from WEOS.factory.tenant_catalogue import memoize_export_catalogue_reads, vendor_gst


def test_editor_geometry_matches_full_job_without_calculating_quote():
    cases = [
        dict(product_id="25mm_prestige", track_count=2, glass_count=2, system="sliding"),
        dict(product_id="29mm_sliding", track_count=3, glass_count=4, system="sliding", opening="center"),
        dict(product_id="50mm_casement_prestige", system="casement", glass_count=1),
    ]
    for options in cases:
        full = pipeline.generate_job(1720, 2120, **options)
        with patch.object(pipeline, "compute_bom", side_effect=AssertionError("preview must not build a BOM")):
            quick = pipeline.generate_job(1720, 2120, drawing_only=True, **options)
        assert quick.drawing == full.drawing
        assert quick.layout_meta == full.layout_meta
        assert not quick.bom and quick.quotation is None


def test_structural_reads_snapshot_lifetime_and_workspace():
    reads = []

    def catalogue():
        gst = vendor_gst.get()
        reads.append(gst)
        return {"sections":[{"sectionId":"p1","id":"p1","name":"Profile","materialFamily":"iron",
                            "purchaseRate":len(reads),"metadata":{"standard":True}}]}

    @memoize_export_catalogue_reads
    def calculation(gst, rate):
        token = vendor_gst.set(gst)
        try:
            profile = structural_catalogue.get_structural_section("p1")
            assert profile["purchaseRate"] == rate
            profile["metadata"]["standard"] = False
            listed = structural_catalogue.list_structural_sections(material="iron")[0]
            assert listed["metadata"]["standard"]
            assert listed["purchaseRate"] == rate
        finally:
            vendor_gst.reset(token)

    with patch.object(structural_catalogue, "load_structural_catalogue", side_effect=catalogue):
        calculation("vendor-a", 1)
        calculation("vendor-b", 2)
        calculation("vendor-a", 3)
    assert reads == ["vendor-a","vendor-b","vendor-a"]
