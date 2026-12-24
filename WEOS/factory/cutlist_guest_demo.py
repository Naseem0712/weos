"""Bounded, read-only adapter for CutList’s public try-it calculator.

The native drawing and material quantities use the shared catalogue, never
tenant stock, projects or customer data. Only the separately approved public
seller estimate can supply a displayed price; raw cost and margin never leave.
"""
from math import isfinite
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from WEOS.factory.tenant_catalogue import vendor_gst


class CutListDemoInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    series: Literal["25", "29", "35", "16x45"]
    widthMm: int = Field(ge=450, le=4200)
    heightMm: int = Field(ge=500, le=2400)
    layout: Literal["2", "3", "1+1", "1+2", "1+3", "2+2"]
    glass: Literal["clear", "grey", "brown"] = "clear"
    finish: Literal["black", "white", "bronze"] = "black"
    qty: int = Field(default=1, ge=1, le=20)
    # Accept old cached clients' bounded numeric field, but never use or return it.
    markup: float | None = Field(default=None, ge=0, le=200, allow_inf_nan=False, exclude=True)
    supplyOnly: bool = False


SERIES = {
    "25": ("25mm_prestige", "25 mm Prestige"),
    "29": ("29mm_premium", "29 mm Premium"),
    "35": ("35mm_gulf", "35 mm Gulf"),
}
GLASS = {"clear": "6mm_toughened", "grey": "6mm_grey_toughened", "brown": "6mm_brown_toughened"}
PARTITION_FINISH = {"black": "matt_black", "bronze": "brush_gold"}
# Only known fabrication cautions, not arbitrary cost diagnostics, are public.
FABRICATION_HOLDS = {
    "Confirm the S35 Gulf bottom rail run length before cutting.",
    "Confirm centre shutter cut and glass pocket with interlocks on both sides.",
    "Confirm reinforced interlock dimensions and glass bite for S35 Gulf at 5 ft or taller.",
}


def _f(value):
    try:
        n = float(value)
        return n if isfinite(n) and n >= 0 else 0
    except (ValueError, TypeError):
        return 0


def _stock_rows(rows):
    return [
        {"name": str(row["name"]), "qty": round(_f(row["qty"]), 3), "unit": row["unit"]}
        for row in rows if row.get("name") and row.get("unit") and _f(row.get("qty"))
    ]


def _sliding(req):
    from WEOS.factory.materials_list import materials_rows_for_line
    from WEOS.factory.project_engine import calculate_line

    pid, label = SERIES[req.series]
    tracks = int(req.layout)
    line = {
        "product": pid, "sectionSeries": pid, "system": "sliding",
        "width": req.widthMm, "height": req.heightMm, "qty": 1,
        "glass": GLASS[req.glass], "colour": req.finish,
        "trackCount": tracks, "glassShutters": tracks, "mesh": False,
        "opening": "side", "openingExplicit": True,
        "supplyOnly": req.supplyOnly,
        "windowServiceRates": {"labourPerSft": 120, "installationPerSft": 0 if req.supplyOnly else 30},
    }
    result = calculate_line(line)
    svg = (result.get("preview") or {}).get("svg")
    design = result.get("designCost") or {}
    if not svg or not design.get("ok"):
        raise ValueError("The sample series cannot draw this size and layout.")
    workshop = materials_rows_for_line(line, design=design)
    cuts = [
        {"name": str(row.get("name") or row.get("sectionName") or "Profile"),
         "position": str(row.get("sides") or row.get("use") or ""),
         "lengthMm": round(_f(row.get("cutLengthM")) * 1000, 2),
         "qty": _f(row.get("pcs")),
         "joint": str(row.get("joint") or "")}
        for row in workshop.get("materials", [])
        if row.get("kind") == "profile" and _f(row.get("cutLengthM")) and _f(row.get("pcs"))
    ]
    for rail in workshop.get("separateRailCuts") or []:
        if _f(rail.get("lengthMm")) and _f(rail.get("pcs")):
            cuts.append({"name": rail["name"], "position": "Bottom track",
                         "lengthMm": round(_f(rail["lengthMm"]), 2),
                         "qty": _f(rail["pcs"]), "joint": ""})
    glass_info = workshop.get("glass") or {}
    glass = [
        {"name": str(row.get("name") or glass_info.get("name") or "Glass"),
         "position": str(row.get("position") or row.get("label") or f"Panel {i+1}"),
         "widthMm": round(_f(row.get("widthMm")), 2), "heightMm": round(_f(row.get("heightMm")), 2),
         "qty": _f(row.get("qty") or row.get("quantity") or 1)}
        for i, row in enumerate(glass_info.get("panes") or [])
        if _f(row.get("widthMm")) and _f(row.get("heightMm"))
    ]
    profile_metres = {}
    for row in design.get("profiles", []):
        name = row.get("name")
        if name and _f(row.get("metres")):
            profile_metres[name] = profile_metres.get(name, 0) + _f(row["metres"])
    for row in cuts:
        # Separate rails are not included in the main profile array.
        if row["name"] not in profile_metres:
            profile_metres[row["name"]] = sum(
                cut["lengthMm"] * cut["qty"] / 1000 for cut in cuts if cut["name"] == row["name"]
            )
    materials = [{"name": name, "qty": metres, "unit": "m used"} for name, metres in profile_metres.items()]
    materials.extend(row for row in (workshop.get("hardware") or []) if row.get("name") not in profile_metres)
    materials.append({"name":glass_info.get("name"), "qty":glass_info.get("areaSft"), "unit":"sq ft"})

    issues = [str(s) for s in (design.get("costIssues") or [])]
    warnings = [s for s in issues if s in FABRICATION_HOLDS]
    if not workshop.get("geometryVerified"):
        warnings.append("Cut and pane sizes are indicative for this setup, not ready for fabrication.")
    return svg, label, cuts, glass, _stock_rows(materials), warnings


def _partition(req):
    from WEOS.factory.glass_partition_engine import compute_partition, partition_svg

    q = compute_partition({
        "partitionConfig":req.layout, "widthMm":req.widthMm, "heightMm":req.heightMm,
        "qty":1, "glassThicknessMm":6, "glassId":GLASS[req.glass], "glassColour":req.glass,
        "colour":PARTITION_FINISH[req.finish], "partitionSupplyOnly":req.supplyOnly,
    })
    cuts = [
        {"name":row["profile"], "position":row["panel"], "lengthMm":row["length_mm"],
         "qty":row["quantity"], "joint":str(row["angle"])}
        for row in q["cuts"]
    ]
    glass = [
        {"name":row.get("name") or q["glassLabel"], "position":row["panel"],
         "widthMm":row["widthMm"], "heightMm":row["heightMm"], "qty":row["qty"]}
        for row in q["glassCuts"]
    ]
    materials = []
    for r in q.get("items", []):
        key = r["key"]
        if key in {"vertical","horizontal","divider","custom_divider","track","gi","divider_connector","sliding_kit","glass"}:
            row = {"name":r["label"], "qty":r["qty"], "unit":r["unit"]}
            if key == "track":
                row.update(name=f"{r['label']} · {r['stockLengthFt']:g} ft", qty=r["stockCount"], unit="bars")
            materials.append(row)
    warnings = ["Verify site dimensions, fixing and hardware before cutting this partition."]
    return partition_svg(q), "16 × 45 Telescopic partition", cuts, glass, _stock_rows(materials), warnings


def _public_selling_estimate(req):
    """Use only an already approved public seller-price configuration, or HOLD."""
    from WEOS.factory.woodenmax_window_preview import (
        FINDER_PAGE, FINISH, SLIDING_LAYOUTS, locked_window_preview,
    )
    from WEOS.factory.product_loader import load_product
    from WEOS.factory.product_setup import normalize_setup

    hold = {"priceStatus": "HOLD", "priceNote": "Public selling estimate requires review for this selection."}
    if req.series == "16x45":
        # A framed partition does not automatically equal the priced public
        # telescopic package; glass, hardware, fit and service scope may differ.
        return hold
    if req.supplyOnly:
        # No country/location is selected in this guest UI. Never substitute
        # a different market or installation scope to obtain a price.
        return {**hold, "priceNote": "Supply-only selling estimate requires service-location review."}
    pid, _ = SERIES[req.series]
    tracks = int(req.layout)
    if (tracks, tracks, 0) not in SLIDING_LAYOUTS or req.finish not in FINISH:
        return hold
    try:
        # The public package uses a single-point lock. Only quote it when the
        # guest's unchanged native default matches; do not silently switch hardware.
        setup = normalize_setup(load_product(pid, strict=True).get("setup") or {})
        lock = ((setup.get("sliding") or {}).get("hardwarePack") or {}).get("lock") or {}
        if lock.get("type") != "single_point":
            return hold
        result = locked_window_preview(FINDER_PAGE, req.widthMm, req.heightMm,
                                       GLASS[req.glass], req.finish, req.qty, series=pid,
                                       tracks=tracks, glass_count=tracks, mesh_count=0)
        expected = {"product": pid, "widthMm": req.widthMm, "heightMm": req.heightMm,
                    "trackCount": tracks, "glassShutters": tracks, "meshShutters": 0,
                    "quantity": req.qty, "glass": GLASS[req.glass], "finish": req.finish,
                    "serviceScope": "supply_installation", "currency": "INR"}
        if any(result.get(k) != v for k, v in expected.items()):
            return hold
        if result.get("priceBasis") not in {"verified", "indicative"}:
            return hold
        price = result.get("priceBeforeGst") or {}
        unit, total = price.get("unitPrice"), price.get("lineTotal")
        if not all(isinstance(x, (int, float)) and not isinstance(x, bool)
                   and isfinite(x) and x > 0 for x in (unit, total)):
            return hold
        return {"priceStatus": "indicative", "currency": "INR", "unitSale": unit,
                "totalSale": total, "priceNote": "Indicative public selling estimate before GST; "
                "standard single-point lock. Confirm service coverage and installation availability. "
                "Not a final offer or fabrication approval."}
    except Exception:
        # Never carry a native calculation exception or an internal price into public output.
        return hold


def cutlist_demo(req: CutListDemoInput):
    if isinstance(req.markup, bool):
        raise ValueError("Markup must be numeric.")
    partition = req.series == "16x45"
    if partition != (req.layout not in {"2", "3"}):
        raise ValueError("Choose a supported layout for this series.")
    if partition and req.finish == "white":
        raise ValueError("Choose matt black or brushed gold for the 16 × 45 sample.")
    token = vendor_gst.set(None)
    try:
        svg, label, cuts, glass, materials, warnings = (_partition(req) if partition else _sliding(req))
        selling = _public_selling_estimate(req)
    finally:
        vendor_gst.reset(token)
    return {
        "svg":svg, "series":req.series, "label":label,
        "widthMm":req.widthMm, "heightMm":req.heightMm, "qty":req.qty,
        "areaSqft":round(req.widthMm * req.heightMm / 92903.04, 4), **selling,
        "cuts":cuts, "glassCuts":glass, "materials":materials, "warnings":warnings,
    }
