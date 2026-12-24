"""Owner-approved standard *aluminium* folding commercial estimate.

This tariff does not certify a particular folding profile/stock SKU, hardware
capacity, glass compatibility, cut sizes or manufacturing bill of materials.
It must never be reused for iron folding or represented as native fabrication cost.
"""
from decimal import Decimal, ROUND_HALF_UP
from math import isfinite
import re

from WEOS.factory.folding_policy import resolve_fold_counts
from WEOS.factory.tenant_catalogue import vendor_gst
from WEOS.factory.ventilator_catalogue import scoped_frosted_glass_item, FROSTED_GLASS_ID
from WEOS.factory.woodenmax_rate_source import WOODENMAX_CATALOGUE_GST

SQFT = Decimal("92903.04")
MIN_SIDE_MM = Decimal("2438.4")  # 8 ft minimum billing width AND height
BASE_SELL_PER_SQFT = Decimal("1850")
# Explicit exact catalogue identities only. All selected glass remains subject
# to structural/profile suitability; named variants do not imply approval.
GLASS = {
    "5mm_clear_toughened": ("5 mm clear toughened", 5, "clear"),
    FROSTED_GLASS_ID: ("5 mm frosted toughened", 5, "frosted"),
    "6mm_toughened": ("6 mm clear toughened", 6, "clear"),
    "6mm_grey_toughened": ("6 mm grey toughened", 6, "grey"),
    "6mm_brown_toughened": ("6 mm brown toughened", 6, "brown"),
    "8mm_toughened": ("8 mm clear toughened", 8, "clear"),
    "10mm_toughened": ("10 mm clear toughened", 10, "clear"),
    "12mm_toughened": ("12 mm clear toughened", 12, "clear"),
}
FINISHES = ("matt_black", "white")


def _glass_rate(gid):
    from WEOS.factory.glass_catalogue import get_glass
    if gid not in GLASS:
        return None
    _, thickness, colour = GLASS[gid]
    row = scoped_frosted_glass_item(gid, vendor_gst.get())
    if row is None:
        try:
            row = get_glass(gid)
        except FileNotFoundError:
            return None
    if (str(row.get("id") or "") != gid
            or str(row.get("status") or "active").lower() != "active"
            or str(row.get("makeup") or "single").lower() != "single"
            or row.get("thicknessMm") != thickness
            or str(row.get("colour") or "").casefold() != colour
            or row.get("toughened") is not True
            or str(row.get("rateUnit") or "").lower() not in {"sqft", "sft"}):
        return None
    value = row.get("rate")
    if isinstance(value, bool) or not isinstance(value, (int,float)) or not isfinite(value) or value <= 0:
        return None
    return Decimal(str(value))


def options():
    token = vendor_gst.set(WOODENMAX_CATALOGUE_GST)
    try:
        choices = [gid for gid in GLASS if _glass_rate(gid) is not None]
        return {"layouts": ["auto", "2+2", "3+1", "1+3", "3+3", "4+4", "0+3", "3+0"],
                "layoutMeaning": "Auto preferred equal leaves or explicit left+right group counts; nominal allowance only.",
                "glass": choices, "glassOptions": [{"id": gid, "label": GLASS[gid][0]} for gid in choices],
                "defaultGlass": "5mm_clear_toughened" if "5mm_clear_toughened" in choices else None,
                "finishes": list(FINISHES), "defaultFinish": "matt_black",
                "minimumBillableWidthMm": float(MIN_SIDE_MM),
                "minimumBillableHeightMm": float(MIN_SIDE_MM),
                "maximumLeafWidthMm": 1219.2, "preferredLeafWidthMm": [762,1066.8],
                "priceBasis": "owner_approved_aluminium_folding_commercial_budget",
                "priceScope": "Standard aluminium folding commercial package; gross opening glass allowance separately included. Supply only, GST, transport and fitting excluded; exact profile/structural suitability subject to review."}
    finally:
        vendor_gst.reset(token)


def estimate(w, h, qty, layout="auto", glass="5mm_clear_toughened", finish="matt_black"):
    """Return an indicative commercial amount, not a drawing or a native BOM."""
    if not (isinstance(qty, int) and not isinstance(qty, bool) and 1 <= qty <= 20 and
            all(isinstance(x, (int,float)) and not isinstance(x, bool) and isfinite(x)
                and 300 <= x <= bound for x,bound in ((w,6500),(h,3500)))):
        raise ValueError("Choose opening dimensions and quantity within the supported estimate envelope.")
    if glass not in GLASS or finish not in FINISHES:
        raise ValueError("Choose an exact available folding glass and finish.")
    if layout == "auto":
        left,right = resolve_fold_counts(w)
    elif isinstance(layout,str) and re.fullmatch(r"(?:0|[1-9][0-9]?)\+(?:0|[1-9][0-9]?)",layout):
        left,right = resolve_fold_counts(w,*map(int,layout.split("+")))
    else:
        raise ValueError("Choose automatic or explicit left+right folding groups.")
    # Without a verified folding jamb section, use the *gross opening* as a
    # conservative nominal allowance. Do not represent as actual leaf cuts.
    W,H = Decimal(str(w)),Decimal(str(h))
    actual_area = W*H/SQFT
    bill_w,bill_h=max(W,MIN_SIDE_MM),max(H,MIN_SIDE_MM)
    base_area=bill_w*bill_h/SQFT
    out={"product":"folding","material":"aluminium","width_mm":w,"height_mm":h,"qty":qty,
         "layout":f"{left}+{right}","layout_requested":layout,"glass":glass,"finish":finish,
         "area_sqft":round(float(actual_area*qty),4),
         "billable_sqft":round(float(base_area*qty),4),
         "billable_width_mm":float(bill_w),"billable_height_mm":float(bill_h),
         "glass_allowance_sqft":round(float(actual_area*qty),4),
         "leaf_count":left+right,"nominal_leaf_width_mm":round(w/(left+right),2),
         "geometry_status":"HOLD","status":"HOLD",
         "reason":"Exact selected glass tariff is unavailable."}
    token=vendor_gst.set(WOODENMAX_CATALOGUE_GST)
    try:
        rate=_glass_rate(glass)
    finally:
        vendor_gst.reset(token)
    if rate is None:
        return out
    # The owner-approved base is already a public selling tariff; no markup
    # or extra hardware/track is added. Glass allowance is actual gross area,
    # not minimum-billed area and not a fabrication pane schedule.
    unit=(base_area*BASE_SELL_PER_SQFT+actual_area*rate).quantize(Decimal(".01"),rounding=ROUND_HALF_UP)
    out.pop("reason",None)
    out.update(status="indicative",currency="INR",unit_before_gst=float(unit),
               total_before_gst=float(unit*qty),scope="supply_only",
               price_basis="owner_approved_aluminium_folding_commercial_budget",
               note="Standard aluminium folding commercial estimate before GST; billing uses minimum 8 ft width and 8 ft height independently. Selected glass is included using the actual gross opening area allowance, not verified pane sizes. Nominal equal leaf plan uses the gross opening and is not a fabrication dimension. Profile, hardware capacity, site fit, transport and installation require review.")
    return out
