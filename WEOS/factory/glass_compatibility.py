"""Owner-approved series glazing envelopes. Dimensions alone never certify fabrication."""
from __future__ import annotations
from collections.abc import Mapping
from math import isfinite

RULES = {
    "25mm_prestige": {"maximumMm": 18, "dguOnlyLayers": [5, 8, 5]},
    "27mm_domal": {"maximumMm": 20},
    "29mm_premium": {"maximumMm": 22},
    "35mm_gulf": {"maximumMm": 28},
    "minimul": {"minimumMm": 5, "maximumMm": 13.52, "dguAllowed": False},
    "telescopic": {"minimumMm": 4, "maximumMm": 10, "dguAllowed": False, "singleOnly": True},
    "40mm_casement_standard": {"maximumMm": 24},
    "50mm_casement_prestige": {"maximumMm": 30},
}
ALIASES = {"s25":"25mm_prestige","domal27":"27mm_domal","s29":"29mm_premium","gulf35":"35mm_gulf",
           "minimal":"minimul","c40":"40mm_casement_standard","c50":"50mm_casement_prestige"}


def series_key(value):
    return ALIASES.get(str(value or "").lower(), str(value or "").lower())


def number(value):
    if isinstance(value, bool):
        return None
    try:
        n = float(value)
        return n if isfinite(n) and n > 0 else None
    except (ValueError, TypeError):
        return None


def glass_makeup(spec):
    kind = str(spec.get("makeup") or spec.get("kind") or "single").lower().replace("-", "_")
    if kind in ("lam_dgu","laminated_dgu","lamdgu","lam+dgu","dgu_laminated"):
        return "lam_dgu"
    if kind in ("dgu","double","igu","insulated"):
        return "dgu"
    if kind in ("laminated","lam","lami"):
        return "laminated"
    if kind in ("single","sgu","plain","fluted","tinted","frosted") and not number(spec.get("airGapMm")):
        return "single"
    return "unknown"


def measured_glass(spec):
    """Use exact layer data, not a nominal label or a client supplied estimate."""
    kind = glass_makeup(spec)
    overall = number(spec.get("overallMm") or spec.get("thicknessMm"))
    fields = {"dgu":("glass1Mm","airGapMm","glass2Mm"),
              "laminated":("glass1Mm","pvbMm","glass2Mm"),
              "lam_dgu":("glass1Mm","pvbMm","glass2Mm","airGapMm","glass3Mm")}.get(kind)
    if fields:
        layers = [number(spec.get(k)) for k in fields]
        if any(n is None for n in layers):
            return kind, None, None
        calculated = round(sum(layers), 3)
        if overall is not None and abs(overall - calculated) > .02:
            return kind, None, layers
        return kind, calculated, layers
    return kind, overall if kind == "single" else None, None


def glass_issue(series, spec):
    key = series_key(series)
    rule = RULES.get(key)
    if rule is None:
        return None
    if not isinstance(spec, Mapping) or not spec or spec.get("_hidden") or str(spec.get("status") or "active").lower() != "active":
        return "Select an active, exact glass catalogue item."
    kind, thickness, layers = measured_glass(spec)
    if thickness is None:
        return "Glass make-up or exact total thickness is unavailable or inconsistent."
    if rule.get("singleOnly") and kind != "single":
        return "Telescopic requires a compatible single glass pane, maximum 10 mm."
    if kind in ("dgu", "lam_dgu") and rule.get("dguAllowed") is False:
        return "DGU is not supported in this series."
    if kind in ("dgu", "lam_dgu") and rule.get("dguOnlyLayers") is not None:
        if kind != "dgu" or layers != rule["dguOnlyLayers"]:
            return "25 mm Prestige only supports DGU 5+8+5 mm (18 mm total)."
    if thickness > rule["maximumMm"] + 1e-6 or thickness < rule.get("minimumMm", 0) - 1e-6:
        return f"Selected {thickness:g} mm glass exceeds the compatible {rule['maximumMm']:g} mm series limit or minimum."
    return None


def catalogue_rate_available(spec):
    return bool(number(spec.get("rate") or spec.get("ratePerSft") or spec.get("ratePerSqft")))


def line_series(line, product=None):
    product = product if isinstance(product, Mapping) else {}
    opts = line.get("options") if isinstance(line.get("options"), Mapping) else {}
    # The selected series overrides a generic engine product ID.
    return series_key(line.get("sectionSeries") or opts.get("sectionSeries") or product.get("sectionSeries")
                      or line.get("product") or line.get("productId") or product.get("id"))


def line_glass_spec(line):
    from WEOS.factory.glass_catalogue import get_glass
    opts = line.get("options") if isinstance(line.get("options"), Mapping) else {}
    # Computed/saved lines may carry a pane array rather than a catalogue ID.
    gid = next((v for v in (line.get("glass"), opts.get("glass"), line.get("glassId"), opts.get("glassId"))
                if isinstance(v, str) and v.strip()), "")
    if not gid:
        return None
    try:
        return get_glass("5mm_clear_toughened" if gid == "5mm_toughened" else gid)
    except (ValueError, FileNotFoundError):
        return {}


def line_glass_issue(line, product=None):
    key = line_series(line, product)
    if key not in RULES:
        return None
    spec = line_glass_spec(line)
    # Preserve historical geometry-only / non-glass item behaviour when there
    # is no stored selected ID. New interactive glass choices are explicit.
    if spec is None:
        return None
    return glass_issue(key, spec) or (None if catalogue_rate_available(spec) else "Selected glass catalogue rate is missing; configure the exact rate.")


def incompatible_cost(issue):
    return {"ok": True, "costEngine":"live", "costComplete":False, "blockedFinalCost":True,
            "geometryVerified":False, "reason":"unsupported_glass", "issueType":"configuration",
            "costIssues":[issue], "total":0.0, "unitTotal":0.0, "perWindowCost":None,
            "suggestedRate":None, "profiles":[], "hardware":[], "cutSpecs":[]}


def glazing_review(series, spec, cost):
    """Report independent fabrication checks without inventing a gasket capacity.

    The owner confirmed gaskets are available for compatible glass packs
    and standard wheel packages fit their assigned systems. Keep actual
    missing clips, overloads and unverified workshop dimensions explicit.
    """
    if series_key(series) not in RULES or not spec or not cost.get("ok"):
        return None
    kind, mm, _ = measured_glass(spec)
    checks = []
    if cost.get("missingClip"):
        checks.append("Exact compatible glazing clip/profile is not verified.")
    # Owner confirmed the compatible glazing gasket range. Do not put every
    # layered pack on HOLD merely because no thickness-specific gasket SKU
    # exists. Actual missing clip or calculated cut/fit errors still hold.
    if cost.get("longStockJoinPending"):
        checks.append("Long opening: confirm continuous stock or approved track/profile join and support before fabrication.")
    if cost.get("fourWheelMountingPending"):
        checks.append("Four 4×4 SS wheel assemblies (two sets) included; mounting, load sharing, track and combined system rating must be verified.")
    if cost.get("automaticGlassWheels") and not cost.get("rollerLoadVerified"):
        checks.append("Verify actual moving-shutter weight and rated wheel capacity.")
    # MINIMUL uses its original included hardware pack; no additional wheel
    # estimate or generic laminated-glass incompatibility is introduced.
    if series_key(series) in ("40mm_casement_standard", "50mm_casement_prestige") and (cost.get("counts") or {}).get("operable",1):
        checks.append("Verify each operable sash weight against selected hinge/stay rated capacity and sash dimensions.")
    if series_key(series) == "telescopic":
        checks.append("Verify each moving panel weight against the selected top roller kit load rating.")
    if not cost.get("geometryVerified"):
        checks.append("Verify actual cut dimensions and installation configuration.")
    return {"status":"HOLD" if checks else "REVIEW", "thicknessMm":mm, "makeup":kind,
            "withinSeriesLimit":glass_issue(series,spec) is None,
            "gasketCompatibility":"owner_confirmed_for_compatible_glass",
            "glassWeightKgPerUnit":(cost.get("windowUnitWeight") or {}).get("glassKg"),
            "checks":list(dict.fromkeys(checks))}


def checked_cost(line, product, result):
    key = line_series(line, product)
    if key not in RULES or result.get("reason") == "unsupported_glass":
        return result
    spec = line_glass_spec(line)
    review = glazing_review(key, spec, result)
    if review:
        result["glazingValidation"] = review
        # Keep valid indicative commercial prices, but forbid a verified
        # manufacture/order release on unverified layered glazing.
        if (review["makeup"] in ("dgu", "lam_dgu", "laminated") or result.get("fourWheelMountingPending") or result.get("longStockJoinPending")) and review["status"] == "HOLD":
            result["geometryVerified"] = False
            result["glazingFabricationHold"] = True
    return result
