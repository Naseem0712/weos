import asyncio

from starlette.requests import Request
from starlette.exceptions import HTTPException

from WEOS.api.server import api_quote_materials_list

def export(part, *, known=True):
    import json
    cfg = dict(showerDesigner=True, halfWall=True, halfWallWidthMm=800,
               halfWallHeightMm=1050, widthMm=1600, heightMm=2100, qty=1,
               operation="hinged", frameKind="profile", glassThicknessMm=8,
               outerChokhat=True, verticalProfile="16×45 mm slim", colour="matt_black",
               chokhat="Slim Chokhat" if known else "22×50 mm")
    line = dict(lineId="W1", productType="shower_partition", width=1600, height=2100,
                qty=1, options={"shower": cfg})
    raw = json.dumps(dict(lines=[line], part=part, customer="Workshop Test" if known else "")).encode()
    async def receive():
        return {"type": "http.request", "body": raw, "more_body": False}
    return asyncio.run(api_quote_materials_list(Request({"type": "http"}, receive))).body.decode()

def test_separate_standalone_exports():
    order, cuts = export("order"), export("cuts")
    assert "<section id='order'>" in order and "<section id='cuts'>" not in order
    assert "<section id='cuts'>" in cuts and "<section id='order'>" not in cuts
    assert "Glass panes by size" in order
    assert "777 × 1027" in cuts and "767 × 2063" in cuts
    assert "45° connectors: door + fixed frames" in order and "45° connectors: Slim Chokhat" in order
    assert "<section id='cuts'>" in export(None)

def test_hold_reason_visible_on_order():
    order = export("order", known=False)
    assert "Customer not identified" in order
    assert "Outer door frame (chokhat) deductions pending" in order
    assert "Glass sizes on hold" in order
    assert "777 × 1027" not in order
    
def test_unrecognized_report_type():
    try:
        export("other")
    except HTTPException as exc:
        assert exc.status_code == 400
    else:
        raise AssertionError("unrecognized format accepted")
