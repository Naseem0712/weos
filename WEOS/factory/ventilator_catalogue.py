"""Scoped ventilator defaults and catalogue rate resolution.

No rate is invented for an unmatched glass, hardware or section. Exact vendor
rates can be entered independently; public seller estimates fail closed when
the actual native cost is incomplete.
"""
from collections.abc import Mapping
from math import isfinite

DEFAULT_SERIES = "40mm_casement_standard"
DEFAULT_MINIMUM = 4.0
RATE_KEYS = frozenset({"glassPerSqft", "outerPerRft", "sashPerRft", "mullionPerRft",
                       "handlePerPc", "hingePerPc", "louverPerSqft", "fanOpeningPerPc",
                       "meshPerSqft", "labourPerSqft", "installationPerSqft"})


def _number(value, *, allow_zero=False):
    if isinstance(value, bool):
        return None
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return n if isfinite(n) and (n >= 0 if allow_zero else n > 0) else None


def minimum_billing(value):
    n = _number(value, allow_zero=True)
    if n is None or n > 10000:
        raise ValueError("Enter a non-negative ventilator minimum billing area in square feet.")
    return n


def section_config(series):
    from WEOS.factory.product_loader import load_product
    from WEOS.factory.product_setup import normalize_setup

    p = load_product(series, strict=True)
    if p.get("sectionSeries") != series or str((p.get("setup") or {}).get("type")) != "casement":
        raise ValueError("Select a registered casement profile series for the ventilator.")
    cm = normalize_setup(p["setup"])["casement"]
    frame = cm.get("outerFrame") or {}
    mullions = cm.get("mullions") or {}
    doors = cm.get("doors") or {}
    outer = (frame.get("variants") or {}).get(frame.get("activeVariant") or "plain")
    mullion = mullions.get(mullions.get("active") or "slim")
    sash = doors.get(doors.get("active") or "slim") or cm.get("shutter")
    if not all(isinstance(x, Mapping) and _number(x.get("wMm")) and _number(x.get("hMm"))
               for x in (outer, sash, mullion)):
        raise ValueError("Selected casement series does not have complete frame, sash and mullion sections.")
    return cm, (outer, sash, mullion)


def read_defaults(gst):
    if not gst:
        return {"sectionSeries": DEFAULT_SERIES, "minimumBillingSqft": DEFAULT_MINIMUM, "rates": {}}
    from WEOS.db.durable_store import get_json
    data = get_json(f"ventilator-defaults:{gst}") or {}
    return {"sectionSeries": data.get("sectionSeries") or DEFAULT_SERIES,
            "minimumBillingSqft": minimum_billing(data.get("minimumBillingSqft", DEFAULT_MINIMUM)),
            "rates": dict(data.get("rates") or {})}


def save_defaults(gst, data):
    if not gst:
        raise ValueError("A verified workspace is required.")
    section_config(data["sectionSeries"])
    minimum = minimum_billing(data["minimumBillingSqft"])
    rates = {}
    for name, raw in (data.get("rates") or {}).items():
        if name not in RATE_KEYS:
            raise ValueError("Unknown ventilator rate field.")
        n = _number(raw, allow_zero=name in {"labourPerSqft", "installationPerSqft"})
        if n is None:
            raise ValueError("Enter valid vendor rates before saving.")
        rates[name] = n
    record = {"sectionSeries": data["sectionSeries"], "minimumBillingSqft": minimum, "rates": rates}
    from WEOS.db.durable_store import put_json
    if not put_json(f"ventilator-defaults:{gst}", "ventilator_defaults", record):
        raise RuntimeError("Ventilator defaults could not be saved.")
    return record


def _exact_glass_rate(cfg):
    from WEOS.factory.glass_catalogue import get_glass
    gid = str(cfg.get("glassId") or "")
    if not gid:
        return None
    try:
        row = get_glass(gid)
    except FileNotFoundError:
        return None
    if str(row.get("rateUnit") or "").lower() not in {"sqft", "sft", "rs/sft"}:
        return None
    # Only actual single glass with matching current specification may supply a rate.
    thickness = _number(row.get("thicknessMm") or row.get("overallMm"))
    if thickness != _number(cfg.get("glassThicknessMm")):
        return None
    if str(row.get("colour") or "").casefold() != str(cfg.get("glassColour") or "").casefold():
        return None
    if bool(row.get("toughened")) != bool(cfg.get("glassToughened", True)):
        return None
    return _number(row.get("rate"))


def _exact_handle_rate(cfg):
    from WEOS.factory.hardware_catalogue import list_hardware
    label = str(cfg.get("handleName") or "D-type").casefold().strip()
    hits = []
    for row in list_hardware():
        if str(row.get("name") or row.get("label") or "").casefold().strip() != label:
            continue
        if str(row.get("category") or "").lower() not in {"handle", "handles"}:
            continue
        if str(row.get("unit") or row.get("rateUnit") or "").lower() not in {"pc", "pcs", "set", "nos", "each"}:
            continue
        value = _number(row.get("rate"))
        if value is not None:
            hits.append(value)
    return hits[0] if len(set(hits)) == 1 and hits else None


def enrich_config(cfg):
    """Fill genuine catalogue defaults, leaving vendor inputs authoritative."""
    from WEOS.factory.tenant_catalogue import vendor_gst
    from WEOS.factory.design_cost import _section_rate_per_m, _coating_per_m
    from WEOS.factory.window_service_rates import read_workspace_window_service_rates

    defaults = read_defaults(vendor_gst.get())
    series = str(cfg.get("sectionSeries") or cfg.get("defaultSeries") or defaults["sectionSeries"])
    cm, sections = section_config(series)
    cfg["sectionSeries"] = series
    cfg.setdefault("defaultSeries", series)
    cfg["minimumBillingSqft"] = minimum_billing(cfg.get("minimumBillingSqft", defaults["minimumBillingSqft"]))
    provided = cfg.get("rates") if isinstance(cfg.get("rates"), Mapping) else {}
    rates = {} if cfg.get("_legacyPricing") else dict(defaults["rates"])
    if series != defaults["sectionSeries"]:
        for key in ("outerPerRft", "sashPerRft", "mullionPerRft"):
            rates.pop(key, None)
    if cfg.get("_publicPricing"):
        # A generic saved glass rate cannot price a different make-up.
        rates.pop("glassPerSqft", None)
    rates.update(provided)
    for target, alias in (("outerPerRft","outerRate"), ("sashPerRft","sashRate"),
                          ("mullionPerRft","mullionRate"), ("glassPerSqft","glassRatePerSqft"),
                          ("hingePerPc","hingeRate"), ("handlePerPc","handleRate"),
                          ("louverPerSqft","louverRate"), ("fanOpeningPerPc","fanRate")):
        if alias in cfg and cfg[alias] not in (None, "") and target not in provided:
            rates[target] = cfg[alias]
    for name, row in zip(("outer", "sash", "mullion"), sections):
        cfg.setdefault(name + "Profile", f"{float(row['wMm']):g}×{float(row['hMm']):g} mm")
        cfg.setdefault(name + "FaceMm", float(row["wMm"]))
        # Use the existing WEOS per-metre material and coating helpers.
        base = _section_rate_per_m(row)
        coat = _coating_per_m(row, colour=cfg.get("colour") or "matt_black")
        if not cfg.get("_legacyPricing") and base > 0 and coat >= 0:
            rates.setdefault(name + "PerRft", (base + coat) * .3048)
    glass = _exact_glass_rate(cfg) if not cfg.get("_legacyPricing") and "glassPerSqft" not in rates else None
    if glass is not None:
        rates.setdefault("glassPerSqft", glass)
    handle = (_exact_handle_rate(cfg) if not cfg.get("_legacyPricing") and "handlePerPc" not in rates
              and cfg.get("handle", True) and cfg.get("remainFill", "top_hung") == "top_hung"
              and cfg.get("mode", "split") == "split" else None)
    if handle is not None:
        rates.setdefault("handlePerPc", handle)
    hinges = ((cm.get("hardwarePack") or {}).get("hinges") or {})
    hinge_rate = _number(hinges.get("rate"))
    if not cfg.get("_legacyPricing") and hinge_rate is not None and str(hinges.get("unit") or "").casefold() in {"pc", "pcs", "nos", "each"}:
        rates.setdefault("hingePerPc", hinge_rate)
    costing = cm.get("costing") or {}
    workspace_rates = (read_workspace_window_service_rates(vendor_gst.get()) or {}) if vendor_gst.get() else {}
    if not cfg.get("_legacyPricing"):
        for target, source in (("labourPerSqft", "labourPerSft"), ("installationPerSqft", "installationPerSft")):
            val = _number(workspace_rates.get(source, costing.get(source)), allow_zero=True)
            if val is not None:
                rates.setdefault(target, val)
    cfg["rates"] = rates
    return cfg
