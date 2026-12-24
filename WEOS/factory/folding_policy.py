"""Folding geometry and hardware rules; independent of sliding/casement costing."""
from math import ceil, floor, isfinite

FT_MM = 304.8
MAX_LEAF_MM = 4 * FT_MM
PREFERRED_MIN_MM = 2.5 * FT_MM
PREFERRED_MAX_MM = 3.5 * FT_MM
TARGET_MM = 3 * FT_MM
DEFAULT_PACKAGE_PER_LEAF = 1500


def resolve_fold_counts(clear_width_mm, left=None, right=None):
    """Select equal leaves on actual clear width; reject any oversized leaf.

    Manual groups remain authoritative, and either side can be zero. Auto picks
    the count nearest 3 ft in the preferred band when possible, otherwise the
    nearest feasible count under the 4 ft ceiling. This is not capacity approval.
    """
    width = float(clear_width_mm)
    if not isfinite(width) or width <= 0:
        raise ValueError("Folding clear width must be positive.")
    if left is None and right is None:
        minimum = max(2, ceil(width / MAX_LEAF_MM))
        if minimum > 32:
            raise ValueError("Select 2–32 folding leaves within the 4 ft width limit.")
        ideal_low = max(minimum, ceil(width / PREFERRED_MAX_MM))
        ideal_high = min(32, floor(width / PREFERRED_MIN_MM))
        if ideal_low <= ideal_high:
            count = min(range(ideal_low, ideal_high + 1), key=lambda n: (abs(width / n - TARGET_MM), n))
        else:
            count = minimum
        left, right = (count + 1) // 2, count // 2
    else:
        if left is None or right is None:
            raise ValueError("Specify both folding groups, or leave both automatic.")
        if any(isinstance(n, bool) or not isinstance(n, (int, float)) or
               not isfinite(n) or n != int(n) or n < 0 for n in (left, right)):
            raise ValueError("Folding group counts must be non-negative whole numbers.")
        left, right = int(left), int(right)
    count = left + right
    if not 2 <= count <= 32:
        raise ValueError("Select 2–32 folding leaves.")
    if width / count > MAX_LEAF_MM + 1e-8:
        raise ValueError("Each folding leaf must be no wider than 4 ft (1219.2 mm). Increase the leaf count.")
    return left, right


def folding_hardware_package(leaf_count, *, rate_per_leaf=None):
    """Private cost row; the stated package includes track and folding hardware.

    Callers must not add a separate track or included folding-hardware charge.
    Vendor overrides remain per design, without changing the public standard.
    A rate does not certify hardware capacity.
    """
    if isinstance(leaf_count, bool) or not isinstance(leaf_count, int) or not 2 <= leaf_count <= 32:
        raise ValueError("Select a valid folding leaf count.")
    if rate_per_leaf is None:
        from WEOS.factory.tenant_catalogue import vendor_gst
        rate_per_leaf = read_folding_defaults(vendor_gst.get())["hardwarePackagePerLeaf"]
    if isinstance(rate_per_leaf, bool):
        raise ValueError("Folding hardware package requires a verified positive rate.")
    rate = float(rate_per_leaf)
    if not isfinite(rate) or rate <= 0:
        raise ValueError("Folding hardware package requires a verified positive rate.")
    return {"name": "Folding hardware package (including track)", "qty": leaf_count,
            "unit": "leaf", "rate": round(rate, 2), "amount": round(rate * leaf_count, 2),
            "includesTrack": True, "includesFoldingHardware": True}


def public_folding_price_hold():
    """Until a genuine folding section and native cost BOM are configured."""
    return {"status": "HOLD", "reason": "Verified folding profile, glazing, fabrication and hardware capacity are required before pricing. The folding hardware package includes track."}


def read_folding_defaults(gst):
    from WEOS.db.durable_store import get_json
    record = (get_json(f"folding-defaults:{gst}") or {}) if gst else {}
    return {"hardwarePackagePerLeaf": record.get("hardwarePackagePerLeaf", DEFAULT_PACKAGE_PER_LEAF)}


def save_folding_defaults(gst, rate):
    if not gst or isinstance(rate, bool) or not isfinite(float(rate)) or float(rate) <= 0:
        raise ValueError("Enter a positive verified folding package rate.")
    from WEOS.db.durable_store import put_json
    record = {"hardwarePackagePerLeaf": round(float(rate), 2)}
    if not put_json(f"folding-defaults:{gst}", "folding_defaults", record):
        raise RuntimeError("Folding defaults could not be saved.")
    return record
