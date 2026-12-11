"""Read-only WoodenMax window previews. A drawing is not a verified takeoff."""
from decimal import Decimal, ROUND_HALF_UP
from math import isfinite

from WEOS.factory.design_cost import compute_design_cost
from WEOS.factory.product_loader import load_product
from WEOS.factory.public_package_quote import _apply_lock_override, _render_preview

DOMAL = "27mm_domal"
FOUR_TRACK_PAGE = "4-track-sliding-window-price"
FOUR_TRACK_BUDGET = "4track_budget"
EURO_PAGE = "system-casement-window-price"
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


def _woodenmax_service_rates(product_id):
    making, installation = (80, 20) if product_id == DOMAL else (120, 30)
    return {"labourPerSft": making, "installationPerSft": installation}
# Public page IDs, not client-supplied product, track, or shutter overrides.
WINDOW_PAGES = {
    "domal-window-price": (DOMAL, 2),
    "3-track-sliding-window": (DOMAL, 3),
    "aluminium-sliding-window": ("29mm_premium", 2),
    "system-sliding-window-price": ("35mm_gulf", 2),
}
GLASS = {
    "5mm_clear_toughened": "5 mm clear toughened",
    "6mm_toughened": "6 mm clear toughened",
    "8mm_toughened": "8 mm clear toughened",
    "10mm_toughened": "10 mm clear toughened",
    "lam_5_152_5": "Laminated 5 + 1.52 + 5 mm",
    "dgu_5_8_5": "DGU 5 + 8 + 5 mm",
}
FINISH = {"black": "Matte black", "white": "Classic white", "oak": "Wood-grain oak"}
_BASE_GLASS = {"5mm_clear_toughened", "6mm_toughened"}
_ALLOWED_ESTIMATE_ISSUES = {
    "Missing profile rate: Glass reducer",
    "Missing profile weight: Glass reducer",
    "Mesh fabric area estimated; confirm individual fabric cuts.",
    "S35 cut geometry is not configured.",
}


def customer_price(cost_per_window, qty, markup=WOODENMAX_MARKUP):
    """Apply the selected markup to unmarked cost once, then extend the line."""
    unit = (Decimal(str(cost_per_window)) * markup).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {"unitPrice": float(unit), "lineTotal": float(unit * qty)}


def domal_preview(width, height, tracks, glass, finish, qty):
    return _sliding_window_preview(DOMAL, width, height, tracks, glass, finish, qty)


def locked_window_preview(page, width, height, glass, finish, qty=1, opening=None):
    if page == EURO_PAGE:
        return _euro_casement_preview(width, height, glass, finish, qty, opening or "side_hung_left")
    if opening is not None:
        raise ValueError("This sliding window has a fixed opening configuration.")
    if page == FOUR_TRACK_PAGE:
        return _four_track_budget(width, height, glass, finish, qty)
    if page not in WINDOW_PAGES:
        raise ValueError("No verified preview for this page.")
    product, tracks = WINDOW_PAGES[page]
    if product == DOMAL and glass not in (_BASE_GLASS | {"8mm_toughened"}):
        raise ValueError("This Domal glass configuration needs a separate quote.")
    return _sliding_window_preview(product, width, height, tracks, glass, finish, qty, show_estimate=True)


def _four_track_budget(width, height, glass, finish, qty):
    """Use the unmarked 3-track cost as a budget basis, never as 4-track geometry."""
    if glass not in _BASE_GLASS | {"8mm_toughened"}:
        raise ValueError("This four-track glass selection needs a custom quotation.")
    proxy = _sliding_window_preview(DOMAL, width, height, 3, glass, finish, qty,
                                    show_estimate=True, markup=FOUR_TRACK_BUDGET_MARKUP)
    return {
        "product": FOUR_TRACK_BUDGET, "system": "sliding", "trackCount": 4,
        "widthMm": width, "heightMm": height, "quantity": qty,
        "glass": glass, "finish": finish, "glassLabel": GLASS[glass], "finishLabel": FINISH[finish],
        "priceBasis": "indicative" if proxy["priceBeforeGst"] else "unavailable",
        "estimateMethod": "three_track_cost_reference",
        "priceBeforeGst": proxy["priceBeforeGst"], "currency": "INR",
        "previewSvg": None, "glassShutters": None, "meshShutters": None, "windowSpecs": [],
        "priceNotes": [],
    }


def _sliding_window_preview(product_id, width, height, tracks, glass, finish, qty, *, show_estimate=False, markup=WOODENMAX_MARKUP):
    if not show_estimate and (glass not in _BASE_GLASS or finish not in ("black", "white")):
        raise ValueError("Choose a supported window configuration.")
    if not all(isfinite(n) and 0 < n <= 10000 for n in (width, height)):
        raise ValueError("Enter valid width and height in millimetres.")
    if tracks not in (2, 3) or glass not in GLASS or finish not in FINISH or not 1 <= qty <= 100:
        raise ValueError("Choose a supported window configuration.")
    mesh = tracks == 3
    options = {
        "glassShutters": 2, "trackCount": tracks, "mesh": mesh,
        "meshShutters": int(mesh), "meshType": "standard" if mesh else None,
        "opening": "side", "openingExplicit": True, "system": "sliding",
        "glass": glass, "colour": "wood_oak" if finish == "oak" else finish, "lockType": "single_point",
    }
    line = dict(product=product_id, sectionSeries=product_id, width=width, height=height, qty=qty, options=options, **options)
    if show_estimate:
        line["windowServiceRates"] = _woodenmax_service_rates(product_id)
    product = _apply_lock_override(load_product(product_id, strict=True), "single_point")
    track_options = (product.get("catalogue") or {}).get("trackOptions") or []
    if product.get("sectionSeries") != product_id or tracks not in track_options:
        raise ValueError("Profile or track data is unavailable.")
    drawing = _render_preview(line, product)
    if not drawing.get("svg") or (drawing.get("trackCount"), drawing.get("glassShutters"), drawing.get("meshShutters")) != (tracks, 2, int(mesh)):
        raise ValueError("Preview is unavailable for this size and layout.")
    # Use unmarked engine cost. Do not turn
    # indicative geometry into a fabrication release or a binding price.
    verified = product.get("woodenmaxVerifiedOptions") or []
    sku = f"{tracks}:{glass}:{finish}"
    price = None
    basis = "unavailable"
    notes = []
    if show_estimate or sku in verified:
        design = compute_design_cost(line, product=product)
        raw_cost = design.get("perWindowCost")
        cost_valid = isinstance(raw_cost, (int, float)) and isfinite(raw_cost) and raw_cost > 0
        if cost_valid and sku in verified and design.get("costComplete") is True and design.get("geometryVerified") is True:
            price = customer_price(raw_cost, qty, markup)
            basis = "verified"
        elif show_estimate and cost_valid and design.get("ok") is True and design.get("costEngine") == "live":
            issues = set(design.get("costIssues") or [])
            glass_rate_source = (design.get("glass") or {}).get("rateSource")
            parts_priced = all((design.get(k) or 0) > 0 for k in ("aluminiumCost", "glassCost", "hardwareCost"))
            if parts_priced and (not mesh or (design.get("meshCost") or 0) > 0) and issues <= _ALLOWED_ESTIMATE_ISSUES and glass_rate_source in {
                "catalogue", "commercial_formula",
            }:
                price = customer_price(raw_cost, qty, markup)
                basis = "indicative"
                if not design.get("geometryVerified") or glass not in _BASE_GLASS:
                    notes.append("Final sizing and glass fit are subject to confirmation.")
                if "Missing profile rate: Glass reducer" in issues:
                    notes.append("Glass reducer, if required, is not included in this estimate.")
                if mesh and "Mesh fabric area estimated; confirm individual fabric cuts." in issues:
                    notes.append("Mesh is included using estimated fabric size.")
                if glass_rate_source == "commercial_formula":
                    notes.append("Glass upgrade uses an estimated catalogue formula.")
    catalogue = product.get("catalogue") or {}
    track = next((row for row in catalogue.get("tracks") or [] if row.get("count") == float(tracks)), {})
    specs = product.get("specifications") or {}
    frame = " × ".join(f"{track[k]:g}" for k in ("sectionDepthMm", "widthMm") if isinstance(track.get(k), (int, float)))
    window_specs = []
    if frame:
        window_specs.append({"label": "Track section (depth × face)", "value": f"{frame} mm"})
    for key, label in (("sash", "Glass sash profile"), ("interlock", "Interlock profile")):
        if specs.get(key):
            window_specs.append({"label": label, "value": str(specs[key])})
    return {
        "product": product_id, "widthMm": width, "heightMm": height, "trackCount": tracks,
        "glassShutters": 2, "meshShutters": int(mesh), "quantity": qty,
        "glass": glass, "finish": finish,
        "glassLabel": GLASS[glass], "finishLabel": FINISH[finish],
        "priceBasis": basis, "priceNotes": notes, "windowSpecs": window_specs,
        "previewSvg": drawing["svg"], "currency": "INR", "priceBeforeGst": price,
    }


def _euro_casement_preview(width, height, glass, finish, qty, opening):
    """Use the actual 50 mm catalogue and casement engine, not the sliding preview."""
    from WEOS.factory.pipeline import generate_job
    from WEOS.factory.svg_export import render_svg_string

    if not all(isfinite(n) and 0 < n <= 10000 for n in (width, height)):
        raise ValueError("Enter valid width and height in millimetres.")
    if opening not in EURO_OPENINGS or glass not in {"6mm_toughened", "8mm_toughened"} or finish not in FINISH or not 1 <= qty <= 100:
        raise ValueError("Choose a supported Euro window configuration.")
    role, hinge, label = EURO_OPENINGS[opening]
    panels = [{"role": role, **({"handleSide": "right" if hinge == "left" else "left"} if role == "openable" else {})}]
    colour = "wood_oak" if finish == "oak" else finish
    product = load_product(EURO_50, strict=True)
    if product.get("sectionSeries") != EURO_50:
        raise ValueError("50 mm Euro profile data is unavailable.")
    options = {
        "glass": glass, "colour": colour, "system": "casement", "casementPanels": panels,
        "glassShutters": 1, "openingExplicit": True, "mesh": False, "meshShutters": 0,
        "windowServiceRates": _woodenmax_service_rates(EURO_50),
    }
    line = dict(product=EURO_50, sectionSeries=EURO_50, width=width, height=height, qty=qty, options=options, **options)
    job = generate_job(width, height, EURO_50, glass=glass, colour=colour,
                       system="casement", section_series=EURO_50, glass_count=1,
                       opening_explicit=True, casement_panels=panels)
    meta = job.layout_meta
    shutters = meta.get("shutters") or []
    if meta.get("system") != "casement" or len(shutters) != 1 or bool(shutters[0].get("operable")) != bool(hinge):
        raise ValueError("The selected Euro layout could not be produced.")
    if hinge and shutters[0].get("hingeSide") != hinge:
        raise ValueError("The selected Euro handing could not be produced.")
    svg = render_svg_string(job.drawing, annotations=True, include_plan=True)
    design = compute_design_cost(line, product=product)
    raw_cost = design.get("perWindowCost")
    real_parts = all((design.get(k) or 0) > 0 for k in ("aluminiumCost", "glassCost", "hardwareCost"))
    price = None
    notes = ["Confirm glass fit, sash weight and hardware on the measured opening."]
    if (design.get("ok") is True and design.get("costEngine") == "live"
            and real_parts and not design.get("missingMaterialRates") and not design.get("missingClip")
            and not design.get("costIssues") and isinstance(raw_cost, (int, float))
            and isfinite(raw_cost) and raw_cost > 0
            and (design.get("glass") or {}).get("rateSource") == "catalogue"):
        price = customer_price(raw_cost, qty)
    else:
        notes.append("This configuration needs a custom quotation.")
    specs = product.get("specifications") or {}
    window_specs = [{"label": "Outer frame", "value": str(specs["track"])}] if specs.get("track") else []
    if hinge and specs.get("sash"):
        window_specs.append({"label": "Sash section", "value": str(specs["sash"])})
    return {
        "product": EURO_50, "system": "casement", "opening": opening,
        "openingLabel": label, "widthMm": width, "heightMm": height, "trackCount": None,
        "glassShutters": 1, "meshShutters": 0, "quantity": qty,
        "glass": glass, "finish": finish, "glassLabel": GLASS[glass], "finishLabel": FINISH[finish],
        "priceBasis": "indicative" if price else "unavailable", "priceNotes": notes,
        "windowSpecs": window_specs, "previewSvg": svg, "currency": "INR", "priceBeforeGst": price,
    }
