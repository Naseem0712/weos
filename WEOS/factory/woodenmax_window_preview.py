"""Read-only WoodenMax window previews. A drawing is not a verified takeoff."""
from decimal import Decimal, ROUND_HALF_UP
from math import isfinite

from WEOS.factory.design_cost import compute_design_cost
from WEOS.factory.product_loader import load_product
from WEOS.factory.glass_catalogue import get_glass, list_glass
from WEOS.factory.public_package_quote import _apply_lock_override, _render_preview
from WEOS.factory import tenant_catalogue
from WEOS.factory.glass_compatibility import RULES, glass_issue, measured_glass, catalogue_rate_available
from WEOS.factory.woodenmax_rate_source import (WOODENMAX_CATALOGUE_GST, apply_linked_hardware_rates,
                                               linked_window_hardware_ids, service_rates)

DOMAL = "27mm_domal"
FINDER_PAGE = "aluminium-window-price-calculator"
FOUR_TRACK_PAGE = "4-track-sliding-window-price"
FOUR_TRACK_BUDGET = "4track_budget"
EURO_PAGE = "system-casement-window-price"
CASEMENT_HUB_PAGE = "aluminium-casement-window-price"
EURO_50 = "50mm_casement_prestige"  # WoodenMax confirmed Euro/Prestige profile and hardware are the same set.
EURO_OPENINGS = {
    "side_hung_left": ("openable", "left", "Side-hung · hinge left"),
    "side_hung_right": ("openable", "right", "Side-hung · hinge right"),
    "top_hung": ("top_hung", "top", "Top-hung"),
    "fixed": ("fix", None, "Fixed glass"),
}
# WoodenMax retail estimates only. Do not change vendor workspace defaults.
WOODENMAX_MARKUP = Decimal("1.50")
FOUR_TRACK_BUDGET_MARKUP = Decimal("2.10")


# ISO 3166-1 alpha-2 codes. Like service scope, market does not select
# currency or authorize a shipping/installation promise.
MARKET_CODES = frozenset("""
AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR
BS BT BV BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ
EC EE EG EH ER ES ET FI FJ FK FM FO FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW
GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN KP KR KW KY
KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV
MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY
QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG
TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM
ZW
""".split())


def _window_service_scope(market):
    code = str(market or "IN").strip().upper()
    if code not in MARKET_CODES:
        raise ValueError("Enter a valid ISO country code.")
    return code, "supply_installation" if code == "IN" else "supply_only"


def _woodenmax_service_rates(product_id, market="IN"):
    making, installation = (80, 20) if product_id == DOMAL else (120, 30)
    return {"labourPerSft": making, "installationPerSft": installation if market == "IN" else 0}


@tenant_catalogue.memoize_export_catalogue_reads
def _woodenmax_design_cost(line, shared_product, finish, market):
    """Cost a public drawing with current WEOS catalogue rates; return internal data only."""
    pid = line["product"]
    token = tenant_catalogue.vendor_gst.set(WOODENMAX_CATALOGUE_GST)
    try:
        tenant_catalogue.prefetch_window_calculation_reads(
            pid, line.get("sectionSeries"), system=line.get("system"), glass_id=line.get("glass"))
        # Sliding cost selects from the full hardware catalogue as well as
        # reading linked IDs. A complete strict snapshot avoids serial misses
        # for shared/default hardware without changing fallback behaviour.
        if pid in SLIDING_SERIES:
            tenant_catalogue.prefetch_calculation_kind("hardware")
        keys = [("hardware", item_id) for item_id in linked_window_hardware_ids(shared_product)]
        tenant_catalogue.prefetch_calculation_reads(keys)
        saved = tenant_catalogue.read("products", pid) is not None
        if saved:
            source = load_product(pid, strict=True)
            if source.get("sectionSeries") != pid or source.get("productType") != shared_product.get("productType"):
                return {}
            if str(source.get("status", "")).lower() in {"archived", "inactive"}:
                return {}
            # Do not publish a price for a different glazing make-up or track.
            if pid in SLIDING_SERIES:
                tracked = (source.get("catalogue") or {}).get("trackOptions") or []
                if line.get("trackCount") not in tracked:
                    return {}
        else:
            source = shared_product
        rates = _woodenmax_service_rates(pid, market)
        if saved:
            rates = service_rates(source, rates, market=market)
        payload = _pricing_line({**line, "windowServiceRates":rates}, finish)
        source = apply_linked_hardware_rates(source, shared_product)
        if pid in SLIDING_SERIES:
            lock = (((source.get("setup") or {}).get("sliding") or {}).get("hardwarePack") or {}).get("lock") or {}
            if lock.get("type") not in (None, "single_point"):
                source = _apply_lock_override(source, "single_point")
        return compute_design_cost(payload, product=source, public_quote=True)
    finally:
        tenant_catalogue.vendor_gst.reset(token)


# Public page IDs, not client-supplied product, track, or shutter overrides.
WINDOW_PAGES = {
    "domal-window-price": (DOMAL, 2),
    "3-track-sliding-window": (DOMAL, 3),
    "aluminium-sliding-window-price-calculator": ("29mm_premium", 2),
    "2-track-aluminium-window-price": ("29mm_premium", 2),
    "aluminium-sliding-window": ("29mm_premium", 2),
    "system-sliding-window-price": ("35mm_gulf", 2),
}
GLASS = {
    "5mm_clear_toughened": "5 mm clear toughened",
    "6mm_toughened": "6 mm clear toughened",
    "8mm_toughened": "8 mm clear toughened",
    "10mm_toughened": "10 mm clear toughened",
    "12mm_toughened": "12 mm clear toughened",
    "6mm_grey_toughened": "6 mm grey toughened",
    "6mm_brown_toughened": "6 mm brown toughened",
    "lam_5_152_5": "Laminated 5 + 1.52 + 5 mm",
    "dgu_5_8_5": "DGU 5 + 8 + 5 mm · air",
    "dgu_5_8_5_argon": "DGU 5 + 8 + 5 mm · argon",
}
FINISH = {"black": "Matte black", "white": "Classic white", "black_texture": "Textured matt powder coat",
          "oak": "Wood-grain oak",
          "teak": "Wood-grain teak", "walnut": "Wood-grain walnut"}
WOOD_FINISHES = {"oak", "teak", "walnut"}
WOOD_SURCHARGE = Decimal("1.05")
EURO_40 = "40mm_casement_standard"
CASEMENT_PAGES = {EURO_PAGE: (EURO_50, None),
                  "top-hung-casement-window": (EURO_40, "top_hung")}
SLIDING_SERIES = {
    DOMAL: ("27 mm Economical Domal", 8), "29mm_premium": ("29 mm Premium", 11.52),
    "35mm_gulf": ("35 mm Gulf", 18), "25mm_prestige": ("25 mm Prestige", 8),
    "35mm_prestige": ("35 mm Prestige", 11.52), "40mm_prestige": ("40 mm Prestige", 11.52),
}
SLIDING_LAYOUTS = [(2, 2, 0), (2, 4, 0), (3, 2, 1), (3, 2, 0), (3, 2, 2), (3, 4, 0), (3, 4, 2)]


def _finish_colour(finish):
    return "wood_oak" if finish in WOOD_FINISHES else finish


def _pricing_line(line, finish):
    # Same configured standard finish cost, not the vendor's wood coating
    # multiplier. This rule applies only to public WoodenMax estimates.
    if finish not in WOOD_FINISHES:
        return line
    return {**line, "colour": "black", "options": {**line["options"], "colour": "black"}}


CASEMENT_GLASS_LIMITS = {p: RULES[p]["maximumMm"] for p in (EURO_40, EURO_50)}

def casement_glass_rows(product):
    """Exact shared/seller glass specs, never arbitrary private labels or rates."""
    token=tenant_catalogue.vendor_gst.set(WOODENMAX_CATALOGUE_GST)
    try:
        tenant_catalogue.prefetch_calculation_kind("glass")
        rows=list_glass()
        out=[]
        import re
        for g in rows:
            key=g.get("id"); kind, mm, _=measured_glass(g)
            if not isinstance(key,str) or not re.fullmatch(r"[a-z0-9_]{1,36}",key) or g.get("_hidden") or str(g.get("status") or "active").lower()!="active":continue
            if glass_issue(product,g) or not catalogue_rate_available(g):continue
            # Generate public label from exact structured technical data, not
            # free-form names/brands/tenant notes or purchase values.
            colour=str(g.get("colour") or "clear").lower()
            if colour not in {"clear","black","grey","gray","brown","frosted","blue","green","bronze","white"}:continue
            def num(k):
                v=g.get(k);return f"{v:g}" if isinstance(v,(int,float)) and isfinite(v) and v>0 else None
            if kind in ("dgu","double","igu"):
                layers=[num("glass1Mm"),num("airGapMm"),num("glass2Mm")]
                if not all(layers):continue
                gas="Argon" if g.get("argon") or str(g.get("fillGas")).lower()=="argon" else "Air"
                label=f"{mm:g} mm DGU ({layers[0]}+{layers[1]}+{layers[2]}) · {gas} · {colour}"
            elif kind in ("laminated","lam","lamination"):
                layers=[num("glass1Mm"),num("pvbMm"),num("glass2Mm")]
                if not all(layers):continue
                label=f"{mm:g} mm laminated ({'+'.join(layers)}) · {colour}"
            elif kind=="lam_dgu":
                layers=[num("glass1Mm"),num("pvbMm"),num("glass2Mm"),num("airGapMm"),num("glass3Mm")]
                if not all(layers):continue
                label=f"{mm:g} mm laminated DGU ({'+'.join(layers)}) · {colour}"
            elif kind=="single":
                label=f"{mm:g} mm {colour}"+(" toughened" if g.get("toughened") else "")
                if key.startswith("fluted_"):label+=" fluted"
                if "frost" in key and colour!="frosted":label+=" frosted"
            else:continue
            out.append({"id":key,"label":label,"overallMm":mm})
        return out
    finally: tenant_catalogue.vendor_gst.reset(token)

def _glass_rows(product):
    if product in RULES:return casement_glass_rows(product)
    if product in SLIDING_SERIES:
        limit = SLIDING_SERIES[product][1]
    else:
        limit = 8
    results = []
    for glass, label in GLASS.items():
        if product == FOUR_TRACK_BUDGET and glass not in _BASE_GLASS | {"8mm_toughened"}:
            continue
        record = get_glass(glass) or {}
        thickness = record.get("overallMm") or record.get("thicknessMm")
        if not isinstance(thickness, (int, float)) or not 0 < thickness <= limit:
            continue
        if (record.get("rate") or record.get("ratePerSft") or 0) <= 0:
            continue
        results.append({"id": glass, "label": label})
    return results


def _page_allows_layout(page, layout):
    track = WINDOW_PAGES.get(page, (None, None))[1]
    return (track is None or layout[0] == track) and (page != "3-track-sliding-window" or layout[2] > 0)


def woodenmax_window_options(page):
    if page == FINDER_PAGE:
        ids = list(SLIDING_SERIES) + [EURO_50, EURO_40]
    elif page == CASEMENT_HUB_PAGE:
        ids = [EURO_50, EURO_40]
    elif page in CASEMENT_PAGES:
        ids = [CASEMENT_PAGES[page][0]]
    elif page == FOUR_TRACK_PAGE:
        ids = [FOUR_TRACK_BUDGET]
    elif page in WINDOW_PAGES:
        ids = [WINDOW_PAGES[page][0]]
    else:
        raise ValueError("No verified calculator for this page.")
    result = []
    for product in ids:
        glasses = _glass_rows(product)
        if not glasses:
            continue
        finishes = [{"id": k, "label": v, "wood_grain": k in WOOD_FINISHES} for k, v in FINISH.items()]
        if product in {EURO_50, EURO_40}:
            forced = CASEMENT_PAGES.get(page, (None, None))[1]
            opens = [{"id": k, "label": v[2], "glasses": glasses} for k, v in EURO_OPENINGS.items() if not forced or forced == k]
            result.append(dict(id=product, label="50 mm Euro / Prestige" if product == EURO_50 else "40 mm Standard",
                               family="casement", glasses=glasses, finishes=finishes, openings=opens))
            continue
        if product == FOUR_TRACK_BUDGET:
            layouts = [(4, 4, 0)]
            label = "4-track budget reference"
        else:
            data = load_product(product, strict=True)
            if data.get("sectionSeries") != product:
                continue
            allowed = set((data.get("catalogue") or {}).get("trackOptions") or [])
            layouts = [c for c in SLIDING_LAYOUTS if c[0] in allowed and _page_allows_layout(page, c)]
            label = SLIDING_SERIES[product][0]
        configurations = [
            dict(tracks=t, glass_count=g, mesh_count=m, glasses=glasses,
                 label=f"{t} tracks · {g} glass" + (f" + {m} mesh" if m else ""))
            for t, g, m in layouts
        ]
        if configurations:
            result.append(dict(id=product, label=label, family="sliding", configurations=configurations,
                               glasses=glasses, finishes=finishes))
    return {"page": page, "series": result}

_BASE_GLASS = {"5mm_clear_toughened", "6mm_toughened"}
_ALLOWED_ESTIMATE_ISSUES = {
    "Missing profile rate: Glass reducer",
    "Missing profile weight: Glass reducer",
    "Mesh fabric area estimated; confirm individual fabric cuts.",
    "S35 cut geometry is not configured.",
}


def _append_spec(rows, label, value):
    if value:
        rows.append({"label": label, "value": str(value)})


def _profile_size(row):
    depth, face, wall = (row.get(k) for k in ("sectionDepthMm", "widthMm", "wallThicknessMm"))
    if not isinstance(depth, (int, float)) or not isinstance(face, (int, float)):
        return None
    size = f"{depth:g} × {face:g} mm (depth × face)"
    if isinstance(wall, (int, float)) and wall > 0:
        size += f" · wall {wall:g} mm"
    return size


def _hardware_rows(design):
    return [r for r in (design or {}).get("hardware", []) if isinstance(r, dict) and (r.get("qty") or 0) > 0]


def _window_hardware_specs(rows, design, *, sliding, opening=None, mesh=0):
    hardware = _hardware_rows(design)
    # Expose only selected customer-relevant hardware; never expose cut lists,
    # rates, costs, or factory remarks from the costing engine.
    allowed_brands = {"hivic", "cmech", "ette", "vitco"}
    names = [(str(r.get("name", "")).lower(), {
        **r, "brand": r.get("brand") if str(r.get("brand", "")).casefold() in allowed_brands else ""
    }) for r in hardware]
    # Match the selected functional lock, not guides, caps or the drawing symbol.
    for keys, label in ((("single point", "single_point", "single-point"), "Single-point"),
                        (("multipoint", "multi-point", "multi_point"), "Multipoint"),
                        (("mortise", "mortice"), "Mortise")):
        lock = next((r for n, r in names if any(key in n for key in keys)
                     and not any(x in n for x in ("guide", "receiver", "keeper", "striker"))), None)
        if lock:
            _append_spec(rows, "Lock / handle", label + (" · " + lock["brand"] if lock.get("brand") else ""))
            break
    if sliding:
        roller = next((r for n, r in names if "wheel" in n or "roller" in n), None)
        if roller:
            _append_spec(rows, "Rollers", "Sliding roller set" + (" · " + roller["brand"] if roller.get("brand") else ""))
        rail = next((r for n, r in names if "track rail" in n), None)
        if rail:
            _append_spec(rows, "Bottom rail", "Aluminium track rail" if "aluminium" in rail.get("name", "").lower() else "Track rail")
        seals = [label for term, label in (("epdm", "EPDM gasket"), ("brush", "Brush seal")) if any(term in n for n, _ in names)]
        _append_spec(rows, "Seals", " + ".join(seals))
        if mesh:
            _append_spec(rows, "Insect screen", f"{mesh:g} sliding mesh shutter{'s' if mesh != 1 else ''} · standard in-track mesh")
    elif opening == "top_hung":
        stay = next((r for n, r in names if "friction stay" in n), None)
        if stay:
            _append_spec(rows, "Opening hardware", "Top-hung friction stay" + (" · " + stay["brand"] if stay.get("brand") else ""))
    elif opening in ("side_hung_left", "side_hung_right"):
        hinge = next((r for _, r in names if "side-swing door(s)" in r.get("remarks", "")), None)
        if hinge:
            s = f'{hinge["qty"]:g} side-hung hinges'
            if hinge.get("brand"):
                s += " · " + hinge["brand"]
            if any("limitation arm" in n for n, _ in names):
                s += " + opening limiter"
            _append_spec(rows, "Opening hardware", s)
    else:
        _append_spec(rows, "Opening hardware", "Fixed glazing · no handles or hinges")


def customer_price(cost_per_window, qty, markup=WOODENMAX_MARKUP, finish=None):
    """Apply the selected markup to unmarked cost once, then extend the line."""
    unit = (Decimal(str(cost_per_window)) * markup).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if finish in WOOD_FINISHES:
        unit = (unit * WOOD_SURCHARGE).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {"unitPrice": float(unit), "lineTotal": float(unit * qty)}


def domal_preview(width, height, tracks, glass, finish, qty):
    return _sliding_window_preview(DOMAL, width, height, tracks, glass, finish, qty)


def locked_window_preview(page, width, height, glass, finish, qty=1, opening=None, stack_side=None,
                          series=None, tracks=None, glass_count=None, mesh_count=None, market=None):
    market, _ = _window_service_scope(market)
    if stack_side is not None and (page != FOUR_TRACK_PAGE or stack_side not in ("left", "right")):
        raise ValueError("Invalid stacking side for this window page.")
    if page == FOUR_TRACK_PAGE:
        if opening is not None or series not in (None, FOUR_TRACK_BUDGET) or tracks not in (None, 4) or glass_count not in (None, 4) or mesh_count not in (None, 0):
            raise ValueError("Choose a supported four-track layout.")
        return _four_track_budget(width, height, glass, finish, qty, stack_side=stack_side, market=market)
    product, page_track = WINDOW_PAGES.get(page, (None, None))
    forced = None
    if page in CASEMENT_PAGES:
        product, forced = CASEMENT_PAGES[page]
    if page == FINDER_PAGE:
        product = series or "29mm_premium"
    if page == CASEMENT_HUB_PAGE:
        if series not in (None, EURO_50, EURO_40):
            raise ValueError("Choose a supported casement series.")
        product = series or EURO_50
    if product is None or series not in (None, product) or finish not in FINISH:
        raise ValueError("No matching preview for this page.")
    if glass not in {g["id"] for g in _glass_rows(product)}:
        raise ValueError("Choose compatible glazing from the series catalogue.")
    if product in {EURO_40, EURO_50}:
        if tracks is not None or glass_count not in (None, 1) or mesh_count not in (None, 0) or (forced and opening not in (None, forced)):
            raise ValueError("Choose a supported casement layout.")
        return _euro_casement_preview(width, height, glass, finish, qty, opening or forced or "side_hung_left", product_id=product, market=market)
    if product not in SLIDING_SERIES or opening is not None or (page_track is not None and tracks not in (None, page_track)):
        raise ValueError("Choose the matching sliding series and tracks.")
    tracks = tracks if tracks is not None else (page_track or 2)
    count = glass_count if glass_count is not None else 2
    mesh = mesh_count if mesh_count is not None else (1 if tracks == 3 and count == 2 else 0)
    if (tracks, count, mesh) not in SLIDING_LAYOUTS or not _page_allows_layout(page, (tracks, count, mesh)):
        raise ValueError("This shutter combination does not fit the selected tracks.")
    return _sliding_window_preview(product, width, height, tracks, glass, finish, qty, show_estimate=True,
                                   glass_count=count, mesh_count=mesh, market=market)


def _four_track_budget(width, height, glass, finish, qty, *, stack_side=None, market="IN"):
    """Use the unmarked 3-track cost as a budget basis, never as 4-track geometry."""
    if glass not in {g["id"] for g in _glass_rows(FOUR_TRACK_BUDGET)}:
        raise ValueError("This four-track glass selection needs a custom quotation.")
    proxy = _sliding_window_preview(DOMAL, width, height, 3, glass, finish, qty,
                                    show_estimate=True, markup=FOUR_TRACK_BUDGET_MARKUP, market=market)
    cad = _four_track_cad(width, height, glass, finish, stack_side) if stack_side else {}
    return {
        "product": FOUR_TRACK_BUDGET, "system": "sliding", "trackCount": 4,
        "widthMm": width, "heightMm": height, "quantity": qty,
        "glass": glass, "finish": finish, "glassLabel": GLASS[glass], "finishLabel": FINISH[finish],
        "priceBasis": "indicative" if proxy["priceBeforeGst"] else "unavailable",
        "estimateMethod": "three_track_cost_reference",
        "market": market, "serviceScope": proxy["serviceScope"],
        "priceBeforeGst": proxy["priceBeforeGst"], "currency": "INR",
        "previewSvg": None, "glassShutters": None, "meshShutters": None, "windowSpecs": [],
        "priceNotes": [], **cad,
    }


def _four_track_cad(width, height, glass, finish, stack_side):
    """Generate the standard WEOS sliding elevation and plan; no cut data is returned."""
    from WEOS.factory.pipeline import generate_job
    from WEOS.factory.svg_export import render_svg_string

    colour = _finish_colour(finish)
    job = generate_job(width, height, DOMAL, public_quote=True, glass=glass, colour=colour, handle="standard",
                       mesh=False, track_count=4, section_series=DOMAL, glass_count=4,
                       mesh_count=0, opening="side", opening_side=stack_side,
                       opening_explicit=True, system="sliding")
    meta = job.layout_meta
    leaves = meta.get("shutters") or []
    if (meta.get("track_count") != 4 or meta.get("mesh_count") != 0 or len(leaves) != 4
            or {r.get("depth") for r in leaves} != {1, 2, 3, 4}
            or any(r.get("role") != "glass" or not r.get("operable") or
                   r.get("openDir") != (-1 if stack_side == "left" else 1) for r in leaves)):
        raise ValueError("Could not draw the requested four-track layout.")
    return {"previewSvg": render_svg_string(job.drawing, colour=colour, annotations=True, include_plan=True),
            "glassShutters": 4, "meshShutters": 0, "stackSide": stack_side, "drawingBasis": "layout_only"}


def _sliding_window_preview(product_id, width, height, tracks, glass, finish, qty, *, show_estimate=False, markup=WOODENMAX_MARKUP,
                            glass_count=2, mesh_count=None, market="IN"):
    if not show_estimate and (glass not in _BASE_GLASS or finish not in ("black", "white")):
        raise ValueError("Choose a supported window configuration.")
    from WEOS.factory.sliding_size_rules import RULES as SIZE_RULES, ONLINE_WIDTH_MM, size_issue
    max_width=ONLINE_WIDTH_MM if product_id in SIZE_RULES else 10000
    if not all(isfinite(n) and 0 < n for n in (width,height)) or width>max_width or height>10000:
        raise ValueError("Enter valid width and height in millimetres.")
    dimension_issue=size_issue(product_id,width,height,glass_count)
    if dimension_issue:
        raise ValueError(dimension_issue)
    allowed_glasses = {g["id"]:g["label"] for g in _glass_rows(product_id)} if show_estimate else GLASS
    if tracks not in (2, 3) or glass not in allowed_glasses or finish not in FINISH or not 1 <= qty <= 100:
        raise ValueError("Choose a supported window configuration.")
    mesh_count = int(tracks == 3) if mesh_count is None else mesh_count
    mesh = bool(mesh_count)
    options = {
        "glassShutters": glass_count, "trackCount": tracks, "mesh": mesh,
        "meshShutters": mesh_count, "meshType": "standard" if mesh else None,
        "opening": "centre" if glass_count == 4 else "side", "openingExplicit": True, "system": "sliding",
        "glass": glass, "colour": _finish_colour(finish), "lockType": "single_point",
    }
    line = dict(product=product_id, sectionSeries=product_id, width=width, height=height, qty=qty, options=options, **options)
    if show_estimate:
        line["windowServiceRates"] = _woodenmax_service_rates(product_id, market)
    product = _apply_lock_override(load_product(product_id, strict=True), "single_point")
    track_options = (product.get("catalogue") or {}).get("trackOptions") or []
    if product.get("sectionSeries") != product_id or tracks not in track_options:
        raise ValueError("Profile or track data is unavailable.")
    token = tenant_catalogue.vendor_gst.set(WOODENMAX_CATALOGUE_GST)
    try:
        tenant_catalogue.prefetch_window_calculation_reads(product_id, product_id, system="sliding", glass_id=glass)
        tenant_catalogue.prefetch_calculation_kind("hardware")
        drawing = _render_preview(line, product)
    finally:
        tenant_catalogue.vendor_gst.reset(token)
    if not drawing.get("svg") or (drawing.get("trackCount"), drawing.get("glassShutters"), drawing.get("meshShutters")) != (tracks, glass_count, mesh_count):
        raise ValueError("Preview is unavailable for this size and layout.")
    # Use unmarked engine cost. Do not turn
    # indicative geometry into a fabrication release or a binding price.
    verified = product.get("woodenmaxVerifiedOptions") or []
    sku = f"{tracks}:{glass}:{finish}" if (glass_count, mesh_count) == (2, int(tracks == 3)) else None
    price = None
    basis = "unavailable"
    notes = []
    design = None
    if show_estimate or sku in verified:
        design = _woodenmax_design_cost(line, product, finish, market)
        raw_cost = design.get("perWindowCost")
        cost_valid = isinstance(raw_cost, (int, float)) and isfinite(raw_cost) and raw_cost > 0
        if cost_valid and sku in verified and design.get("costComplete") is True and design.get("geometryVerified") is True:
            price = customer_price(raw_cost, qty, markup, finish)
            basis = "verified"
        elif show_estimate and cost_valid and design.get("ok") is True and design.get("costEngine") == "live":
            from WEOS.factory.sliding_wheel_rates import four_wheel_advisory
            from WEOS.factory.sliding_size_rules import stock_join_advisory
            issues = {i for i in design.get("costIssues") or [] if not four_wheel_advisory(i) and not stock_join_advisory(i)}
            glass_rate_source = (design.get("glass") or {}).get("rateSource")
            parts_priced = all((design.get(k) or 0) > 0 for k in ("aluminiumCost", "glassCost", "hardwareCost"))
            if parts_priced and (not mesh or (design.get("meshCost") or 0) > 0) and issues <= _ALLOWED_ESTIMATE_ISSUES and glass_rate_source in {
                "catalogue", "commercial_formula",
            }:
                price = customer_price(raw_cost, qty, markup, finish)
                basis = "indicative"
                if not design.get("geometryVerified") or glass not in _BASE_GLASS:
                    notes.append("Final sizing and glass fit are subject to confirmation.")
                if mesh and "Mesh fabric area estimated; confirm individual fabric cuts." in issues:
                    notes.append("Mesh is included using estimated fabric size.")
                if glass_rate_source == "commercial_formula":
                    notes.append("Glass upgrade uses an estimated catalogue formula.")
    catalogue = product.get("catalogue") or {}
    specs = product.get("specifications") or {}
    window_specs = []
    _append_spec(window_specs, "Profile series", specs.get("profileSeries"))
    track_profiles = [r for r in catalogue.get("profiles", [])
                      if r.get("trackCount") == tracks and r.get("usage") in {"track", "track_horizontal", "track_vertical"}]
    for r in track_profiles:
        label = {"track": "Track section", "track_horizontal": "Top / bottom track",
                 "track_vertical": "Side tracks"}[r["usage"]]
        _append_spec(window_specs, label, _profile_size(r))
    for key, label in (("sash", "Glass sash profile"), ("interlock", "Interlock profile")):
        _append_spec(window_specs, label, specs.get(key))
    if price is not None:
        _window_hardware_specs(window_specs, design, sliding=True, mesh=mesh_count)
    return {
        "product": product_id, "system": "sliding", "market": market,
        "serviceScope": _window_service_scope(market)[1], "widthMm": width, "heightMm": height, "trackCount": tracks,
        "glassShutters": glass_count, "meshShutters": mesh_count, "quantity": qty,
        "glass": glass, "finish": finish,
        "glassLabel": allowed_glasses[glass], "finishLabel": FINISH[finish],
        "priceBasis": basis, "priceNotes": notes, "windowSpecs": window_specs,
        "glazingValidation": (design or {}).get("glazingValidation"),
        "previewSvg": drawing["svg"], "currency": "INR", "priceBeforeGst": price,
    }


def _euro_casement_preview(width, height, glass, finish, qty, opening, *, product_id=EURO_50, market="IN"):
    """Use the selected actual casement catalogue, not the sliding preview."""
    from WEOS.factory.pipeline import generate_job
    from WEOS.factory.svg_export import render_svg_string

    if not all(isfinite(n) and 0 < n <= 10000 for n in (width, height)):
        raise ValueError("Enter valid width and height in millimetres.")
    allowed={g["id"]:g["label"] for g in _glass_rows(product_id)}
    if opening not in EURO_OPENINGS or glass not in allowed or finish not in FINISH or not 1 <= qty <= 100:
        raise ValueError("Choose a supported Euro window configuration.")
    role, hinge, label = EURO_OPENINGS[opening]
    panels = [{"role": role, **({"handleSide": "right" if hinge == "left" else "left"} if role == "openable" else {})}]
    colour = _finish_colour(finish)
    product = load_product(product_id, strict=True)
    if product.get("sectionSeries") != product_id:
        raise ValueError("50 mm Euro profile data is unavailable.")
    options = {
        "glass": glass, "colour": colour, "system": "casement", "casementPanels": panels,
        "glassShutters": 1, "openingExplicit": True, "mesh": False, "meshShutters": 0,
        "windowServiceRates": _woodenmax_service_rates(product_id, market),
    }
    line = dict(product=product_id, sectionSeries=product_id, width=width, height=height, qty=qty, options=options, **options)
    token=tenant_catalogue.vendor_gst.set(WOODENMAX_CATALOGUE_GST)
    try:
        tenant_catalogue.prefetch_window_calculation_reads(product_id, product_id, system="casement", glass_id=glass)
        tenant_catalogue.prefetch_calculation_kind("hardware")
        job = generate_job(width, height, product_id, glass=glass, colour=colour,
                           system="casement", section_series=product_id, glass_count=1,
                           opening_explicit=True, casement_panels=panels)
    finally: tenant_catalogue.vendor_gst.reset(token)
    meta = job.layout_meta
    shutters = meta.get("shutters") or []
    if meta.get("system") != "casement" or len(shutters) != 1 or bool(shutters[0].get("operable")) != bool(hinge):
        raise ValueError("The selected Euro layout could not be produced.")
    if hinge and shutters[0].get("hingeSide") != hinge:
        raise ValueError("The selected Euro handing could not be produced.")
    svg = render_svg_string(job.drawing, annotations=True, include_plan=True)
    design = _woodenmax_design_cost(line, product, finish, market)
    raw_cost = design.get("perWindowCost")
    real_parts = all((design.get(k) or 0) > 0 for k in ("aluminiumCost", "glassCost", "hardwareCost"))
    price = None
    notes = ["Confirm glass fit, sash weight and hardware on the measured opening."]
    gd=design.get("glass") or {}
    glass_priced=(gd.get("glassId")==glass and gd.get("rateSource") in {"catalogue","commercial_formula"}
                  and isinstance(gd.get("unitRate"),(float,int)) and gd["unitRate"]>0)
    if (design.get("ok") is True and design.get("costEngine") == "live"
            and real_parts and not design.get("missingMaterialRates") and not design.get("missingClip")
            and not design.get("costIssues") and isinstance(raw_cost, (int, float))
            and isfinite(raw_cost) and raw_cost > 0
            and glass_priced):
        price = customer_price(raw_cost, qty, finish=finish)
        if gd.get("rateSource")=="commercial_formula":notes.append("Glass upgrade uses the existing catalogue formula; verify the final make-up and rate.")
    else:
        notes.append("This configuration needs a custom quotation.")
    # Safe categorical diagnostics only; never expose private rates or BOM.
    reason=None
    if price is None:
        if design.get("missingMaterialRates") or design.get("missingClip"):
            reason="catalogue_components_missing"
        elif not glass_priced:
            reason="glass_tariff_missing"
        elif design.get("costIssues"):
            reason="design_validation_pending"
        else:
            reason="no_public_price"
    specs = product.get("specifications") or {}
    window_specs = [{"label": "Profile series", "value": "50 mm Euro / Prestige casement" if product_id == EURO_50 else "40 mm Standard casement"}]
    _append_spec(window_specs, "Outer frame", specs.get("track"))
    if hinge:
        _append_spec(window_specs, "Sash section", specs.get("sash"))
    if price is not None:
        _window_hardware_specs(window_specs, design, sliding=False, opening=opening)
    return {
        "product": product_id, "system": "casement", "market": market,
        "serviceScope": _window_service_scope(market)[1], "opening": opening,
        "openingLabel": label, "widthMm": width, "heightMm": height, "trackCount": None,
        "glassShutters": 1, "meshShutters": 0, "quantity": qty,
        "glass": glass, "finish": finish, "glassLabel": allowed[glass], "finishLabel": FINISH[finish],
        "priceBasis": "indicative" if price else "unavailable", "priceNotes": notes,
        "glazingValidation": design.get("glazingValidation"),
        **({"publicPriceReason":reason} if reason else {}),
        "windowSpecs": window_specs, "previewSvg": svg, "currency": "INR", "priceBeforeGst": price,
    }
