"""Installed window mass and quote rollup; excludes transport packaging."""
from collections.abc import Mapping
from math import floor, isfinite

from WEOS.factory.line_addons import is_line_cancelled
from WEOS.factory.line_kind import line_world


def _positive(value):
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    return n if isfinite(n) and n > 0 else None


def is_weight_window(line, product=None):
    opts = line.get("options") or {}
    partition = opts.get("shower") or line.get("shower") or {}
    if isinstance(partition, Mapping) and partition.get("partitionConfig"):
        return True
    world = line_world(line, product=product)
    if world == "window":
        return True
    if world != "other":
        return False
    system = str(line.get("system") or (line.get("options") or {}).get("system") or "").lower()
    return system in {"sliding", "casement", "openable", "fixed", "bifold", "fold", "folding",
                      "style", "telescopic", "synchro", "synchron", "top_hung", "grid"}


def unit_weight_for_line(line):
    opts = line.get("options") or {}
    cfg = opts.get("shower") if isinstance(opts, Mapping) else None
    if isinstance(cfg, Mapping) and cfg.get("partitionConfig"):
        # Old browser snapshots could contain an unrelated generic window mass.
        # Read only the dedicated result, or regenerate mass without changing prices.
        q = opts.get("showerQuote") or {}
        weight = q.get("windowUnitWeight")
        if isinstance(weight, Mapping):
            return weight
        try:
            from WEOS.factory.glass_partition_engine import compute_partition
            return compute_partition({**cfg, "widthMm": line.get("width") or cfg.get("widthMm"),
                                      "heightMm": line.get("height") or cfg.get("heightMm")})["windowUnitWeight"]
        except (ValueError, TypeError, KeyError):
            return {}
    weight = line.get("windowUnitWeight")
    if not isinstance(weight, Mapping):
        design = line.get("designCost")
        weight = design.get("windowUnitWeight") if isinstance(design, Mapping) else None
    return weight if isinstance(weight, Mapping) else {}


def format_weight_kg(kg, *, partial=False, estimated=False):
    # A partial figure is a lower bound, not a rounded-up total.
    if estimated:
        return f"≈{kg:,.2f} kg"
    value = floor(kg * 100 + 1e-8) / 100 if partial else kg
    return f"{'≥' if partial else ''}{value:,.2f} kg"


def window_weight_caption(line):
    """One compact line. Compute line weight from the raw unit snapshot."""
    if is_line_cancelled(line):
        return ""
    qty = _positive(line.get("qty", line.get("quantity", 1)))
    if not qty or not qty.is_integer():
        return ""
    weights = unit_weight_for_line(line)
    total = _positive(weights.get("totalKg"))
    kg = total or _positive(weights.get("knownSubtotalKg"))
    if kg is None or not isfinite(kg * qty):
        return ""
    estimated = bool(weights.get("estimatedGeometry"))
    partial = total is None
    state = " (partial estimate)" if estimated and partial else ""
    return (f"Unit weight: {format_weight_kg(kg, partial=partial, estimated=estimated)} · "
            f"Total weight: {format_weight_kg(kg * qty, partial=partial, estimated=estimated)}{state}")


def project_window_weight(lines):
    """Use snapshots only; never replace a saved quote's rates or geometry."""
    qty = incomplete = 0
    estimated = False
    known = 0.0
    has_mass = False
    for line in lines:
        if not isinstance(line, Mapping) or is_line_cancelled(line) or not is_weight_window(line):
            continue
        count = _positive(line.get("qty", line.get("quantity", 1)))
        if not count or not count.is_integer():
            continue
        count = int(count)
        qty += count
        weight = unit_weight_for_line(line)
        total = _positive(weight.get("totalKg"))
        kg = total or _positive(weight.get("knownSubtotalKg"))
        if kg:
            known += kg * count
            has_mass = True
            estimated |= bool(weight.get("estimatedGeometry"))
        if total is None:
            incomplete += count
    return dict(qty=qty, incompleteQty=incomplete, estimatedGeometry=estimated,
                knownKg=round(known, 3) if has_mass else None)


def project_known_weight(lines):
    """Sum available physical line masses and mark any uncounted parts."""
    from WEOS.factory.line_kind import is_gate_cart_line

    known, incomplete, estimated = 0.0, 0, False
    for line in lines:
        if not isinstance(line, Mapping) or is_line_cancelled(line):
            continue
        qty = _positive(line.get("qty", line.get("quantity", 1)))
        if not qty or not qty.is_integer():
            incomplete += 1
            continue
        if is_gate_cart_line(line):
            # Gate calculate result holds the total for the original design qty.
            # Never count that total as a unit or double count another snapshot.
            opts = line.get("options") or {}
            q = line.get("gate") or opts.get("gateQuote") or {}
            weights = q.get("weight") or {}
            qqty = _positive(q.get("qty"))
            unit = _positive(weights.get("unitKg"))
            measured = _positive(weights.get("totalKg"))
            kg = (measured / qqty if measured and qqty else unit)
            if kg:
                known += kg * qty
            # Ironwork covers metal, not all installed hardware.
            incomplete += int(qty)
        elif is_weight_window(line):
            mass = unit_weight_for_line(line)
            total = _positive(mass.get("totalKg"))
            kg = total or _positive(mass.get("knownSubtotalKg"))
            if kg:
                known += kg * qty
                estimated |= bool(mass.get("estimatedGeometry"))
            if total is None:
                incomplete += int(qty)
        else:
            # Railing, standard shower etc. require a verified full estimate;
            # do not invent their glass/frame mass from opening dimensions.
            incomplete += int(qty)
    return {"knownKg": known if known > 0 else None, "incompleteQty": incomplete, "estimatedGeometry": estimated}


def fallback_unit_weight(line, calc, product_id):
    """No cross-series aluminium substitution: only use credible pane geometry."""
    from WEOS.factory.design_cost import _window_unit_weight

    if not _positive(line.get("width")) or not _positive(line.get("height")):
        return None
    panes = []
    if product_id == "fixed_stub" and not line.get("casementLayout") and not (line.get("options") or {}).get("casementLayout"):
        # A manual fixed placeholder may be drawn as generic sliding. Show a
        # clearly marked rough single-opening glass estimate, not those panes.
        panes = [dict(widthMm=float(line["width"]), heightMm=float(line["height"]))]
    elif (product_id == "folding_stub" or str(line.get("system", "")).lower() in ("bifold", "fold")):
        qty = _positive(line.get("qty", 1)) or 1
        for row in calc.get("glass") or []:
            w, h = _positive(row.get("width")), _positive(row.get("height"))
            repeats = (_positive(row.get("qty")) or 0) / qty
            if w and h and repeats.is_integer() and 0 < repeats <= 100:
                panes.extend([dict(widthMm=w, heightMm=h)] * int(repeats))
    return _window_unit_weight([], panes, line.get("glass"), estimated=True)
