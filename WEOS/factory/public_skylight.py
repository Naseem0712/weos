"""WEOS public overhead glazing estimator; never exports purchase prices or BOM.

A standard pressure-plate layout uses the existing gate/iron-skylight engine,
catalogue sections and the application designer's native fabrication/coating
defaults. The result is an indicative supply estimate, not structural approval.
Access cells remain provisional: native engine does not calculate the opening
sash/glazing deductions, attachments or actuator capacity.
"""
from decimal import Decimal, ROUND_HALF_UP
from math import isfinite
from os import environ

from WEOS.factory import tenant_catalogue as catalogue
from WEOS.factory.gate_engine import compute_gate
from WEOS.factory.glass_catalogue import get_glass
from WEOS.factory.iron_skylight_view import roof_sketch
from WEOS.factory.structural_catalogue import get_structural_section
from WEOS.factory.woodenmax_rate_source import WOODENMAX_CATALOGUE_GST

DEFAULT_GLASS = "lam_6_152_6"
GLASS_OPTIONS = {
    "lam_5_152_5": ("11.52L", 5, 5),
    "lam_5_152_6": ("12.52L", 5, 6),
    "lam_6_152_6": ("13.52L", 6, 6),
    "lam_5_152_8": ("14.52L", 5, 8),
}
LAYOUTS = ["fixed", "manual", "motor"]
FINISHES = ["black_texture"]
FRAME = "ms_shs_75x75_3_0"
GRID = "ms_shs_50x50_2_0"
# Private, deployment-editable pricing policy. These values are not public
# API fields and do not modify the shared or tenant catalogue. The default
# steel input was explicitly approved for this public skylight product.
MS_RATE_ENV = "WEOS_PUBLIC_SKYLIGHT_MS_RATE_PER_KG"
LAMINATION_RATE_ENV = "WEOS_PUBLIC_SKYLIGHT_LAMINATION_RATE_PER_SFT"
MS_DEFAULT = 80
# The user said the lamination charge is likely 220; absence of a confirmed
# deployment setting deliberately keeps that proposed figure off public offers.
LAMINATION_PROVISIONAL = 220
LAMINATION_LEAF_IDS = ("5mm_clear_toughened", "8mm_toughened")
MANUAL_HARDWARE = 10000
MOTOR = 45000
REVIEW = ("Overhead glazing planning geometry only. Verify load, wind, drainage, "
          "supports, fixing and glazing with the structural engineer before manufacture. "
          "Site anchors, mounting and installation excluded.")


def _positive(value):
    return (not isinstance(value, bool) and isinstance(value, (int, float))
            and isfinite(value) and value > 0)


def _money(value):
    return float(Decimal(str(value)).quantize(Decimal(".01"), rounding=ROUND_HALF_UP))


def _policy_rate(key, default=None):
    raw = environ.get(key)
    if raw is None:
        return default
    try:
        n = float(raw)
    except (TypeError, ValueError):
        return None
    return n if _positive(n) else None


def _leaf_rate(glass_id, thickness):
    try:
        row = get_glass(glass_id)
    except FileNotFoundError:
        return None
    if (row.get("id") == glass_id and not row.get("_hidden")
        and row.get("status") not in ("archived", "inactive")
        and row.get("makeup") == "single" and row.get("toughened") is True
        and row.get("colour") == "clear" and row.get("thicknessMm") == thickness
        and row.get("rateUnit") in ("sqft", "sft") and _positive(row.get("rate"))):
        return row["rate"]
    return None


def _laminated_5_8_rate():
    """Private exact layer build. None means a required input is unverified.

    An exact catalogue SKU remains preferred. Otherwise this computes a custom
    make-up only after an explicitly confirmed lamination policy is configured;
    220 is tentative, not silently accepted as a verified purchase tariff.
    """
    leaves = [_leaf_rate(i,t) for i,t in zip(LAMINATION_LEAF_IDS,(5,8))]
    if any(v is None for v in leaves):
        return None, "Exact 5 mm or 8 mm clear toughened layer unavailable; no substitution."
    lamination = _policy_rate(LAMINATION_RATE_ENV)
    if lamination is None:
        return None, "Exact 5+1.52+8 laminate tariff requires confirmed lamination charge; no substitution."
    return _money(sum(leaves)+lamination), None


def _verified_glass(glass):
    code, a, b = GLASS_OPTIONS[glass]
    try:
        row = get_glass(glass)
    except FileNotFoundError:
        return None
    if (row.get("id") != glass or row.get("_hidden") or row.get("status") in ("archived", "inactive")
        or row.get("makeup") != "laminated" or row.get("toughened") is not True
        or row.get("colour") != "clear" or row.get("glass1Mm") != a or row.get("glass2Mm") != b
        or row.get("pvbMm") != 1.52 or abs((row.get("overallMm") or 0)-(a+b+1.52)) > .001
        or row.get("rateUnit") not in ("sqft", "sft") or not _positive(row.get("rate"))):
        return None
    return row


def _exact_section(sid, dims):
    sec = get_structural_section(sid)
    return (sec if sec and sec.get("sectionId") == sid
            and sec.get("material") in ("mild_steel", "ms", "iron", "steel")
            and sec.get("shape") == "hollow_sq"
            and tuple(sec.get(k) for k in ("widthMm", "heightMm", "thicknessMm")) == dims
            and not sec.get("_hidden") and sec.get("status") not in ("archived", "inactive") else None)


@catalogue.memoize_export_catalogue_reads
def skylight_options():
    token = catalogue.vendor_gst.set(WOODENMAX_CATALOGUE_GST)
    try:
        catalogue.prefetch_calculation_reads([("glass", g) for g in (*GLASS_OPTIONS, *LAMINATION_LEAF_IDS)])
        gl = []
        for g, (_, a, b) in GLASS_OPTIONS.items():
            exact = _verified_glass(g) is not None
            derived, hold = _laminated_5_8_rate() if g=="lam_5_152_8" and not exact else (None,None)
            gl.append({"id": g, "label": f"{a} + 1.52 PVB + {b} mm clear toughened laminated",
                       "thicknessMm": a+b+1.52, "catalogueAvailable": exact,
                       "pricingInputAvailable": exact or derived is not None,
                       **({"priceHoldReason":hold} if hold is not None else {})})
        return {"layouts": LAYOUTS, "glass": list(GLASS_OPTIONS), "defaultGlass": DEFAULT_GLASS,
                "glassOptions": gl, "finishes": FINISHES, "defaultFinish": FINISHES[0],
                "layoutMeaning": "fixed 2x2 roof; manual/motor mark one provisional access cell",
                "priceScope": "Supply-only planning estimate, before GST; no site mounting",
                "notice": REVIEW}
    finally:
        catalogue.vendor_gst.reset(token)


@catalogue.memoize_export_catalogue_reads
def skylight_public_preview(width, height, qty=1, layout="fixed", glass=DEFAULT_GLASS, finish=FINISHES[0]):
    if not all(_positive(x) and 900 <= x <= 6500 for x in (width, height)):
        raise ValueError("Skylight planning dimensions must be 900–6500 mm per side.")
    if type(qty) is not int or not 1 <= qty <= 50 or layout not in LAYOUTS or glass not in GLASS_OPTIONS or finish not in FINISHES:
        raise ValueError("Unsupported skylight configuration.")
    token = catalogue.vendor_gst.set(WOODENMAX_CATALOGUE_GST)
    try:
        keys = [("glass",glass)]
        if glass=="lam_5_152_8":
            keys.extend(("glass",g) for g in LAMINATION_LEAF_IDS)
        catalogue.prefetch_calculation_reads(keys)
        catalogue.prefetch_calculation_kind("structural")
        frame = _exact_section(FRAME, (75,75,3))
        grid = _exact_section(GRID, (50,50,2))
        base = dict(status="HOLD", priceBeforeGst=None, currency="INR", widthMm=width,
                    heightMm=height, quantity=qty, layout=layout, glass=glass, finish=finish,
                    serviceScope="supply_only", estimateBasis="native standard roof layout",
                    notice=REVIEW)
        if frame is None or grid is None:
            return dict(base, reason="Exact standard MS roof frame or grid profile is missing in the catalogue.")
        ms_rate = _policy_rate(MS_RATE_ENV, MS_DEFAULT)
        if ms_rate is None:
            return dict(base,reason="Public skylight steel purchase policy is not configured.")
        pane = _verified_glass(glass)
        glass_rate = pane["rate"] if pane else None
        glass_hold = "Exact active laminated glass make-up and purchase rate unavailable; no substitution."
        if pane is None and glass=="lam_5_152_8":
            glass_rate, glass_hold = _laminated_5_8_rate()
        access = layout != "fixed"
        panels = []
        if access:
            panels = [dict(row=1, col=1, kind="access",
                           hardwareLabel="Manual access hardware" if layout=="manual" else "Access hardware and motor",
                           hardwareCost=MANUAL_HARDWARE + (MOTOR if layout=="motor" else 0))]
        cfg = dict(bayType="iron_skylight", widthMm=width, heightMm=height, qty=qty,
                   grillOrientation="vertical", louverSpacingMode="cross_grid", frameSectionId=FRAME,
                   grillSectionId=GRID, crossSectionId=GRID, bladeCount=1, crossBladeCount=1,
                   coatingFinish=finish, hardwareUsePackage=False, supportRodCount=0,
                   msRatePerKg=ms_rate,
                   skylight=dict(glassType=GLASS_OPTIONS[glass][0],
                                 glassRatePerSft=glass_rate,
                                 grooveMm=6, fixing="pressure_plate", panels=panels))
        q = compute_gate(cfg)
        roof = q.get("skylight")
        if not roof:
            return dict(base, reason="Native roof grid could not be generated for this opening.")
        # Customer drawing mode omits manufacturing details. Do not return the
        # internal quote, full pane cut list, SKU identifiers, rates or costs.
        base["svg"] = roof_sketch(q, customer_quote=True)
        base["design"] = {"rows":roof["rows"], "columns":roof["cols"], "panelCount":roof["panelCount"],
                          "accessCount":roof["accessCount"], "glassThicknessMm":roof["glassThicknessMm"],
                          "frameSectionMm":[75,75,3], "gridSectionMm":[50,50,2],
                          "fixing":"pressure plate", "operationVerified":False,
                          "accessGeometryProvisional":access,
                          "designReviewRequired":True}
        if glass_rate is None:
            return dict(base,reason=glass_hold)
        if access:
            # The actual user-approved hardware allowances are included in the
            # internal native calculation, but an incomplete access sash is
            # deliberately not marketed as a fully priced working roof.
            return dict(base, reason="Access cell is provisional: sash section, glass deductions, fixing and operation capacity are not verified.")
        if not q.get("cost",{}).get("factoryReady") or not q.get("weight",{}).get("complete"):
            return dict(base, reason="Native roof cost is incomplete; verify exact section weight, stock and fabrication inputs.")
        # Ensure native purchase lines really used the approved per-kg basis.
        # Some tenant section rows may store a full-bar unit instead.
        iron=q["cost"].get("breakdown",{}).get("iron")
        expected=_money(q.get("weight",{}).get("ironKg",0)*ms_rate)
        if not _positive(iron) or abs(iron-expected)>.20:
            return dict(base, reason="Native steel purchase unit or total did not match the approved kilogram basis.")
        cost=q["cost"].get("total")
        if not _positive(cost):
            return dict(base, reason="Native roof selling estimate unavailable.")
        # The engine's total includes every opening. Round the per-unit sale
        # amount on the same cost basis; keep line total exact at 100% markup.
        total=_money(Decimal(str(cost))*2)
        unit=_money(Decimal(str(total))/qty)
        return dict(base,status="indicative",priceBeforeGst={"unitPrice":unit,"lineTotal":total,
                    "amount":total,"currency":"INR"})
    finally:
        catalogue.vendor_gst.reset(token)
