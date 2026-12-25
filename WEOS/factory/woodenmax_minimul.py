"""Customer-safe MINIMUL estimate. Internal cost and cut data never leave WEOS."""
from decimal import Decimal, ROUND_HALF_UP
from math import isfinite

from WEOS.factory import tenant_catalogue
from WEOS.factory.design_cost import compute_design_cost
from WEOS.factory.glass_catalogue import get_glass
from WEOS.factory.mesh_addon import attach_mesh_addon_to_drawing, mesh_addon_for_line
from WEOS.factory.minimul import _valid_glass, minimul_installation
from WEOS.factory.product_setup import assign_sliding_interlocks
from WEOS.factory.pipeline import generate_job
from WEOS.factory.product_loader import load_product
from WEOS.factory.svg_export import render_svg_string
from WEOS.factory.woodenmax_rate_source import WOODENMAX_CATALOGUE_GST
from WEOS.factory.woodenmax_window_preview import WOODENMAX_MARKUP, _window_service_scope

# Display labels are deliberately separate from the editable private rates.
FINISHES = {
    "black": ("black", "Matte black"), "white": ("white", "Classic white"),
    "black_texture": ("black_texture", "Textured black"), "texture": ("black_texture", "Textured black"),
    "wood_oak": ("wood_oak", "Wood-grain oak"), "oak": ("wood_oak", "Wood-grain oak"),
    "wood_teak": ("wood_teak", "Wood-grain teak"), "teak": ("wood_teak", "Wood-grain teak"),
    "wood_walnut": ("wood_walnut", "Wood-grain walnut"), "walnut": ("wood_walnut", "Wood-grain walnut"),
}


def _pack(unit, qty):
    money = unit.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {"unitPrice": float(money), "amount": float(money*qty), "lineTotal": float(money*qty), "currency": "INR"}


@tenant_catalogue.memoize_export_catalogue_reads
def minimul_public_preview(*, width, height, qty=1, glass="10mm_toughened", colour="black",
                           glassShutters=2, rollingMesh=False, market="IN"):
    market, _ = _window_service_scope(market)
    from WEOS.factory.sliding_size_rules import size_issue
    dimension_issue=size_issue("minimul",width,height,glassShutters)
    if dimension_issue:
        raise ValueError(dimension_issue)
    if not all(isfinite(x) for x in (width, height)) or min(width,height)<800:
        raise ValueError("Enter a positive size within the MINIMUL configurator range.")
    if glassShutters not in (2, 4) or not 1 <= qty <= 50:
        raise ValueError("Select two or four shutters and a valid quantity.")
    width, height = round(width, 2), round(height, 2)
    finish, finish_label = FINISHES.get(str(colour or "black").lower(), (None, None))
    if not finish:
        raise ValueError("Unsupported MINIMUL finish.")
    token = tenant_catalogue.vendor_gst.set(WOODENMAX_CATALOGUE_GST)
    try:
        tenant_catalogue.prefetch_window_calculation_reads(
            "minimul", "minimul", system="sliding", glass_id=glass)
        product = load_product("minimul", strict=True)
        product_limits = product["catalogue"]
        pane = get_glass(glass)
        if not _valid_glass(pane, product_limits):
            raise ValueError("MINIMUL needs 5–13.52 mm non-DGU glass.")
        glass_name = ("10 mm clear toughened" if glass == "10mm_toughened" else
                      pane.get("display_label") or pane.get("name") or glass)
        opening = "center" if glassShutters == 4 else "side"
        line = {"product": "minimul", "sectionSeries": "minimul", "system": "sliding",
                "width": width, "height": height, "qty": qty, "glass": glass, "colour": finish,
                "trackCount": 2, "glassShutters": glassShutters, "opening": opening, "supplyOnly": True,
                "mesh": rollingMesh, "meshType": "rolling" if rollingMesh else "", "meshPlacement": "full"}
        mesh = mesh_addon_for_line(line) if rollingMesh else None
        job = generate_job(width,height,"minimul",glass=glass,colour=finish,handle_style="touch",
                           track_count=2,glass_count=glassShutters,opening=opening)
        if mesh:
            attach_mesh_addon_to_drawing(job.drawing,mesh)
        svg = render_svg_string(job.drawing, colour=finish, annotations=True, include_plan=True, style="preview")
        status = "custom"
        before = after = None
        glazing_validation = None
        message = "Engineering review required above the 12 ft documented height limit."
        if height <= float(product_limits["maxHeightMm"]):
            calc = compute_design_cost(line,product=product,public_quote=True)
            glazing_validation = calc.get("glazingValidation")
            raw = calc.get("perWindowCost") if calc.get("costComplete") else calc.get("budgetEstimatePerWindow")
            if raw and all((calc.get(k) or 0) > 0 for k in ("aluminiumCost","glassCost","hardwareCost","coatingCost")):
                status = "budget"
                unit = Decimal(str(raw)) * WOODENMAX_MARKUP
                # Mesh add-on is already at the WEOS selling rate, not raw window cost.
                unit += Decimal(str((mesh or {}).get("amountUnit") or 0))
                before = _pack(unit,qty)
                if market == "IN":
                    after = _pack(Decimal(str(before["unitPrice"]))*Decimal("1.18"),qty)
                message = ("Indicative supply-only budget for the selected configuration. "
                           "Final fabrication, pricing and delivery require review. Not for checkout.")
            else:
                message = "This configuration needs a manual estimate."
        installation = minimul_installation(product, assign_sliding_interlocks(
            glass_count=glassShutters, opening=opening, track_count=2, opening_height_mm=height))
        fixing = installation["fixingDepthMm"]
        specs = [
            {"label":"Profile series", "value":"MINIMUL · 14 mm slim interlock"},
            {"label":"Layout", "value":f"2-track · {glassShutters} sliding glass shutters"},
            {"label":"Glass", "value":glass_name},
            {"label":"Finish", "value":finish_label},
            {"label":"Mesh", "value":(f"Full-opening rolling mesh · {width:g} × {height:g} mm" if rollingMesh else "No mesh")},
            {"label":"Fixing depth", "value":(f"{fixing:g} mm · full track + full interlock depth"
                                               if fixing else "Full track depth + full interlock depth")},
            {"label":"Bottom track", "value":"Recessed into the finished floor"},
            {"label":"Estimate basis", "value":"Indicative · supply only · non-payable" if status=="budget" else "Engineering review"},
        ]
        return {"status":status,"svg":svg,"priceBeforeGst":before,"priceWithGst":after,
                "description":"MINIMUL Luxury Sliding Window", "specifications":specs, "message":message,
                "widthMm":width,"heightMm":height,"glassShutters":glassShutters,"quantity":qty,
                "market":market,"currency":"INR","serviceScope":"supply_only","glass":glass,
                "finish":finish,"rollingMesh":bool(rollingMesh),
                "installationGeometry":installation,"glazingValidation":glazing_validation,"areaSqft":round(width*height/92903.04,2),"priceBasis":"indicative" if status=="budget" else "pending"}
    finally:
        tenant_catalogue.vendor_gst.reset(token)
