"""Regression for customer/factory separation and held mixed jobs."""
from io import BytesIO
from unittest.mock import patch

from pypdf import PdfReader

from WEOS.factory.glass_partition_engine import compute_partition
from WEOS.factory.materials_list import build_quote_materials_list
from WEOS.factory.pdf_engine import build_customer_pdf_bytes, build_factory_pdf_bytes
from WEOS.factory.workshop_export import render_workshop_export


def test_stock_hold_does_not_crash_other_items():
    pack = {"showerPurchasePlan":[dict(spec="Long member", origin="Indian",
             finish="Black", stock=3000, hold=True, items="W2")], "customer":"Synthetic", "lines":[]}
    for part in ("order", "cuts"):
        html = render_workshop_export(pack, part=part)
        assert "HOLD" in html


def test_long_telescopic_configured_stock_and_factory_template_boundary():
    cfg = {"partitionConfig":"1+4", "widthMm":6096, "heightMm":2438.4,
           "glassThicknessMm":8, "glassId":"8mm_toughened", "colour":"rose_gold",
           "partitionSetup":{"glassRate":180,"trackStockFt":[8,10,12,15,20], "markupPercent":25}}
    q = compute_partition(cfg)
    assert q["cuts"][-1]["length_mm"] == 6096
    assert q["cuts"][-1]["quantity"] == 5
    line = {"product":"shower_partition","productType":"shower_partition",
            "width":6096,"height":2438.4,"qty":1,"colour":"rose_gold",
            "options":{"shower":cfg,"showerQuote":q}, "commercialTotal":q["sellingTotal"],
            "cutList":[dict(profile="PRIVATE-SAW-ROW", length_mm=987.6, quantity=1)]}
    pack = build_quote_materials_list([line], customer="Synthetic", include_elevations=True)
    assert "6096" in render_workshop_export(pack,part="cuts")
    assert "20 ft" in render_workshop_export(pack,part="order")
    pdf = build_customer_pdf_bytes({"lines":[line], "customer":"Synthetic",
                                    "templateId":"woodenmax_factory"})
    t = "\n".join(page.extract_text() for page in PdfReader(BytesIO(pdf)).pages)
    assert "PRIVATE-SAW-ROW" not in t
    assert "Factory Production Package" not in t
    assert "Telescopic 1+4" in t


def test_gate_factory_uses_native_gate_cut_schema():
    from WEOS.factory.gate_engine import compute_gate
    cfg = {"widthFt":9,"heightFt":6,"bayType":"sliding_gate"}
    q = compute_gate(cfg)
    assert q["cuts"]
    line = {"product":"gates_privacy","productType":"gate","width":q["widthMm"],
            "height":q["heightMm"],"qty":1,"options":{"gate":cfg,"gateQuote":q}}
    pdf = build_factory_pdf_bytes({"lines":[line],"customer":"Synthetic"})
    t = "\n".join(page.extract_text() for page in PdfReader(BytesIO(pdf)).pages)
    assert "Profile cut list (for one opening)" in t
    assert "No verified section cuts available" not in t
    assert "moving leaf stile" in t
    assert "HOLD" in t


def test_mixed_cart_native_order_and_cut_export():
    from fastapi.testclient import TestClient
    from WEOS.api.server import app
    from WEOS.factory.gate_engine import compute_gate
    cfg = {"partitionConfig":"1+4","widthMm":6096,"heightMm":2438.4,
           "glassThicknessMm":8,"glassId":"8mm_toughened","colour":"rose_gold",
           "partitionSetup":{"glassRate":180,"trackStockFt":[8,10,12,15,20],"markupPercent":25}}
    gate_cfg={"widthFt":9,"heightFt":6,"bayType":"sliding_gate","qty":2}
    gate=compute_gate(gate_cfg)
    sh_cfg=dict(widthMm=700,heightMm=700,operation="fixed",shape="straight",
                frameKind="profile",showerDesigner=True,profileOrigin="indian",
                outerChokhat=False,colour="matt_black")
    lines=[
        dict(product="shower_partition",width=700,height=700,qty=1,
             options={"shower":sh_cfg},commercialTotal=12000),
        dict(product="shower_partition",width=6096,height=2438.4,qty=1,
             options={"shower":cfg},commercialTotal=200000),
        dict(product="gates_privacy",productType="gate",width=gate["widthMm"],
             height=gate["heightMm"],qty=2,options={"gate":gate_cfg,"gateQuote":gate},commercialTotal=100000),
    ]
    pack=build_quote_materials_list(lines,customer="Synthetic")
    assert pack["showerPurchasePlan"]
    raw_count=sum(c["pieces"] for c in gate["cuts"])
    assert sum(m["pcs"] for m in pack["lines"][2]["materials"] if m["kind"]=="profile")==2*raw_count
    client=TestClient(app)
    for part in ("order","cuts"):
        res=client.post("/api/quote/materials-list",json={"lines":lines,"customer":"Synthetic","part":part})
        assert res.status_code==200, res.text[:200]
        assert "HOLD" in res.text and ("20 ft" if part=="order" else "6096") in res.text


def test_fabrication_verification_note_is_factory_only():
    from WEOS.factory.fabrication_notes import CUTTING_VERIFICATION_NOTE
    line={"product":"shower_partition","productType":"shower_partition","width":700,
          "height":700,"qty":1,"colour":"matt_black","commercialTotal":12000,
          "options":{"shower":{"widthMm":700,"heightMm":700,"qty":1,"shape":"straight",
                               "operation":"fixed","frameKind":"profile","showerDesigner":True}}}
    pack=build_quote_materials_list([line],customer="Synthetic")
    assert CUTTING_VERIFICATION_NOTE in render_workshop_export(pack,part="cuts")
    assert CUTTING_VERIFICATION_NOTE not in render_workshop_export(pack,part="order")
    payload={"lines":[line],"customer":"Synthetic"}
    factory=PdfReader(BytesIO(build_factory_pdf_bytes(payload)))
    for page in factory.pages:
        assert CUTTING_VERIFICATION_NOTE in " ".join(page.extract_text().split())
    customer=PdfReader(BytesIO(build_customer_pdf_bytes(payload)))
    assert all(CUTTING_VERIFICATION_NOTE not in " ".join(page.extract_text().split())
               for page in customer.pages)
