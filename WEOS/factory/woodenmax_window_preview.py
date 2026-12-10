"""Read-only WoodenMax window previews. A drawing is not a verified takeoff."""
from decimal import Decimal, ROUND_HALF_UP
from math import isfinite

from WEOS.factory.design_cost import compute_design_cost
from WEOS.factory.product_loader import load_product
from WEOS.factory.public_package_quote import _apply_lock_override, _render_preview

DOMAL = "27mm_domal"
# Public page IDs, not client-supplied product, track, or shutter overrides.
WINDOW_PAGES = {
    "domal-window-price": (DOMAL, 2),
    "3-track-sliding-window": (DOMAL, 3),
    "aluminium-sliding-window": ("29mm_premium", 2),
    "system-sliding-window-price": ("35mm_gulf", 2),
}
GLASS = {"5mm_clear_toughened": "5 mm clear toughened", "6mm_toughened": "6 mm clear toughened"}
FINISH = {"black": "Matte black", "white": "White"}


def customer_price(cost_per_window, qty):
    """Double the unmarked unit cost exactly once, then extend the line."""
    unit = (Decimal(str(cost_per_window)) * 2).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {"unitPrice": float(unit), "lineTotal": float(unit * qty)}


def domal_preview(width, height, tracks, glass, finish, qty):
    return _sliding_window_preview(DOMAL, width, height, tracks, glass, finish, qty)


def locked_window_preview(page, width, height, glass, finish, qty=1):
    if page not in WINDOW_PAGES:
        raise ValueError("No verified preview for this page.")
    product, tracks = WINDOW_PAGES[page]
    return _sliding_window_preview(product, width, height, tracks, glass, finish, qty)


def _sliding_window_preview(product_id, width, height, tracks, glass, finish, qty):
    if not all(isfinite(n) and 0 < n <= 10000 for n in (width, height)):
        raise ValueError("Enter valid width and height in millimetres.")
    if tracks not in (2, 3) or glass not in GLASS or finish not in FINISH or not 1 <= qty <= 100:
        raise ValueError("Choose a supported window configuration.")
    mesh = tracks == 3
    options = {
        "glassShutters": 2, "trackCount": tracks, "mesh": mesh,
        "meshShutters": int(mesh), "meshType": "standard" if mesh else None,
        "opening": "side", "openingExplicit": True, "system": "sliding",
        "glass": glass, "colour": finish, "lockType": "single_point",
    }
    line = dict(product=product_id, sectionSeries=product_id, width=width, height=height, qty=qty, options=options, **options)
    product = _apply_lock_override(load_product(product_id, strict=True), "single_point")
    track_options = (product.get("catalogue") or {}).get("trackOptions") or []
    if product.get("sectionSeries") != product_id or tracks not in track_options:
        raise ValueError("Profile or track data is unavailable.")
    drawing = _render_preview(line, product)
    if not drawing.get("svg") or (drawing.get("trackCount"), drawing.get("glassShutters"), drawing.get("meshShutters")) != (tracks, 2, int(mesh)):
        raise ValueError("Preview is unavailable for this size and layout.")
    # A commercial SKU must be explicitly approved in the series catalogue
    # after sash/glass and exact deductions are verified. Never return a partial
    # quote from default rates/estimated glass or estimated mesh.
    verified = product.get("woodenmaxVerifiedOptions") or []
    sku = f"{tracks}:{glass}:{finish}"
    price = None
    if sku in verified:
        design = compute_design_cost(line, product=product)
        raw_cost = design.get("perWindowCost")
        if (design.get("costComplete") is True and design.get("geometryVerified") is True
                and isinstance(raw_cost, (int, float)) and isfinite(raw_cost) and raw_cost > 0):
            price = customer_price(raw_cost, qty)
    return {
        "product": product_id, "widthMm": width, "heightMm": height, "trackCount": tracks,
        "glassShutters": 2, "meshShutters": int(mesh), "quantity": qty,
        "glassLabel": GLASS[glass], "finishLabel": FINISH[finish],
        "previewSvg": drawing["svg"], "currency": "INR", "priceBeforeGst": price,
    }
