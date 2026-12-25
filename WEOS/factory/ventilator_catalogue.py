"""Scoped ventilator defaults and catalogue rate resolution.

No rate is invented for an unmatched glass, hardware or section. Exact vendor
rates can be entered independently; public seller estimates fail closed when
the actual native cost is incomplete.
"""
from collections.abc import Mapping
from math import isfinite

DEFAULT_SERIES = "40mm_casement_standard"
DEFAULT_MINIMUM = 4.0
FROSTED_GLASS_ID = "5mm_frosted_tuff"
# Owner-confirmed exact reference, restricted to the public seller workspace.
# It is deliberately not written into the shared or other vendors' catalogues.
SELLER_FROSTED_REFERENCE = 110.0
VENT_D_HANDLE_ID = "ventilator_d_type_handle_set"
SELLER_D_HANDLE_REFERENCE = 550.0
RATE_KEYS = frozenset({"glassPerSqft", "outerPerRft", "sashPerRft", "mullionPerRft",
                       "handlePerPc", "hingePerPc", "louverPerSqft", "fanOpeningPerPc",
                       "meshPerSqft", "labourPerSqft", "installationPerSqft", "fanBayMountingPerPc"})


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
    from WEOS.factory.woodenmax_rate_source import WOODENMAX_CATALOGUE_GST
    data = get_json(f"ventilator-defaults:{gst}") or {}
    out = {"sectionSeries": data.get("sectionSeries") or DEFAULT_SERIES,
           "minimumBillingSqft": minimum_billing(data.get("minimumBillingSqft", DEFAULT_MINIMUM)),
           "rates": dict(data.get("rates") or {})}
    glass_rates = ({FROSTED_GLASS_ID: SELLER_FROSTED_REFERENCE}
                   if gst == WOODENMAX_CATALOGUE_GST else {})
    glass_rates.update({k: v for k, v in (data.get("glassRates") or {}).items()
                        if k == FROSTED_GLASS_ID and _number(v) is not None})
    if glass_rates:
        out["glassRates"] = glass_rates
    handle_rates = ({VENT_D_HANDLE_ID: SELLER_D_HANDLE_REFERENCE}
                    if gst == WOODENMAX_CATALOGUE_GST else {})
    handle_rates.update({k: v for k, v in (data.get("handleRates") or {}).items()
                         if k == VENT_D_HANDLE_ID and _number(v) is not None})
    if handle_rates:
        out["handleRates"] = handle_rates
    return out


def scoped_frosted_glass_item(gid, gst):
    """Exact 5 mm frosted toughened record scoped to the configured seller/vendor."""
    if gid != FROSTED_GLASS_ID or not gst:
        return None
    rate = _number((read_defaults(gst).get("glassRates") or {}).get(gid))
    if rate is None:
        return None
    return {"id": gid, "name": "5 mm frosted toughened", "makeup": "single",
            "thicknessMm": 5.0, "overallMm": 5.0, "colour": "frosted",
            "toughened": True, "rate": rate, "rateUnit": "sqft", "status": "active"}


def scoped_d_handle_item(label, gst):
    """One exact D-type handle set per top-hung ventilator door."""
    if str(label or "").casefold().strip() != "d-type" or not gst:
        return None
    rate = _number((read_defaults(gst).get("handleRates") or {}).get(VENT_D_HANDLE_ID))
    if rate is None:
        return None
    return {"id": VENT_D_HANDLE_ID, "name": "D-type", "category": "handle",
            "unit": "SET", "rate": rate, "qtyPerDoor": 1}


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
    keyed = data.get("glassRates")
    if keyed is None:
        keyed = read_defaults(gst).get("glassRates") or {}
    glass_rates = {}
    for gid, raw in keyed.items():
        if gid != FROSTED_GLASS_ID or _number(raw) is None:
            raise ValueError("Enter an exact positive 5 mm frosted toughened glass rate.")
        glass_rates[gid] = _number(raw)
    if glass_rates:
        record["glassRates"] = glass_rates
    keyed_handles = data.get("handleRates")
    if keyed_handles is None:
        keyed_handles = read_defaults(gst).get("handleRates") or {}
    handle_rates = {}
    for hid, raw in keyed_handles.items():
        if hid != VENT_D_HANDLE_ID or _number(raw) is None:
            raise ValueError("Enter an exact positive ventilator D-type handle set rate.")
        handle_rates[hid] = _number(raw)
    if handle_rates:
        record["handleRates"] = handle_rates
    from WEOS.db.durable_store import put_json
    if not put_json(f"ventilator-defaults:{gst}", "ventilator_defaults", record):
        raise RuntimeError("Ventilator defaults could not be saved.")
    return record


def _exact_glass_rate(cfg):
    from WEOS.factory.glass_catalogue import get_glass
    gid = str(cfg.get("glassId") or "")
    if not gid:
        return None
    from WEOS.factory.tenant_catalogue import vendor_gst
    row = scoped_frosted_glass_item(gid, vendor_gst.get())
    if row is None:
        try:
            row = get_glass(gid)
        except FileNotFoundError:
            return None
    if str(row.get("rateUnit") or "").lower() not in {"sqft", "sft", "rs/sft"}:
        return None
    # Only actual single glass with matching current specification may supply a rate.
    thickness = _number(row.get("overallMm") or row.get("thicknessMm"))
    if thickness != _number(cfg.get("glassThicknessMm")):
        return None
    if str(row.get("colour") or "").casefold() != str(cfg.get("glassColour") or "").casefold():
        return None
    if bool(row.get("toughened")) != bool(cfg.get("glassToughened", True)):
        return None
    if cfg.get("layoutPreset") and str(row.get("makeup") or "").lower() in {"dgu","laminated"}:
        from WEOS.factory.glass_catalogue import commercial_rate_for_spec
        priced=commercial_rate_for_spec(row)
        if priced and _number(priced.get("rate")):return _number(priced["rate"])
    return _number(row.get("rate"))


def _exact_handle_rate(cfg):
    from WEOS.factory.hardware_catalogue import list_hardware
    label = str(cfg.get("handleName") or "D-type").casefold().strip()
    from WEOS.factory.tenant_catalogue import vendor_gst
    row = scoped_d_handle_item(label, vendor_gst.get())
    if row is not None:
        return _number(row["rate"])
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
    if cfg.get("layoutPreset"):
        maxmm={"40mm_casement_standard":24,"50mm_casement_prestige":30}.get(series)
        mm=_number(cfg.get("glassThicknessMm"))
        if maxmm is None or mm is None or mm>maxmm:
            raise ValueError("Selected glass exceeds the casement series maximum overall thickness.")
    cfg.setdefault("defaultSeries", series)
    cfg["minimumBillingSqft"] = minimum_billing(cfg.get("minimumBillingSqft", defaults["minimumBillingSqft"]))
    provided = cfg.get("rates") if isinstance(cfg.get("rates"), Mapping) else {}
    rates = {} if cfg.get("_legacyPricing") else dict(defaults["rates"])
    if series != defaults["sectionSeries"]:
        for key in ("outerPerRft", "sashPerRft", "mullionPerRft"):
            rates.pop(key, None)
    if cfg.get("_publicPricing"):
        # Public estimates must use an exact glass and handle catalogue rate;
        # generic vendor rates cannot be assumed to cover the specified hardware.
        rates.pop("glassPerSqft", None)
        rates.pop("handlePerPc", None)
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
              and (cfg.get("mode", "split") == "split" or cfg.get("layoutPreset") in {"split","top_hung_fan_bottom_fixed"}) else None)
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
