"""Commercial pricing for the Gate and Shower designers.

Costs, material geometry and stock selection remain engine inputs.  This layer
only converts the authoritative result into one billable quantity and amount.
"""
from math import isfinite
from typing import Any, Mapping

from WEOS.factory.fmt import money_n

_UNITS = {"sqft", "sqm", "opening", "pc", "kg", "rft", "rmt"}
_ALIASES = {"sft": "sqft", "sq.ft": "sqft", "sq.ft.": "sqft", "unit": "opening",
            "each": "opening", "nos": "opening", "pcs": "pc", "piece": "pc", "m2": "sqm"}
_LABELS = {"sqft": "Per Sq.Ft.", "sqm": "Per Sq.M.", "opening": "Per Opening",
           "pc": "Per Piece", "kg": "Per kg", "rft": "Per Running Ft", "rmt": "Per Running M"}


def _num(value):
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return n if isfinite(n) and n >= 0 else None


def sale_unit(value):
    key = str(value or "sqft").strip().lower()
    key = _ALIASES.get(key, key)
    return key if key in _UNITS else "sqft"


def requested(cfg):
    return cfg.get("commercialPricing") is True or sale_unit(cfg.get("saleUnit") or cfg.get("sellingBasis")) == "kg"


def merge_special_inputs(cfg, line):
    """Use current quote-line controls over a snapshot of its designer inputs."""
    for key in ("commercialPricing", "saleUnit", "sellingRate", "markupPercent"):
        if key in line and (key != "saleUnit" or line[key]):
            cfg[key] = line[key]
    if "quoteMarkupPct" in line and "markupPercent" not in line:
        cfg["markupPercent"] = line["quoteMarkupPct"]
    if requested(cfg):
        # The displayed/effective rate can include a one-time charge. Save
        # the actual manual input separately so reopening never bills it twice.
        if "specialInputRate" in line:
            cfg["sellingRate"] = line["specialInputRate"]
        if line.get("qty") or line.get("quantity"):
            cfg["qty"] = line.get("qty") or line.get("quantity")
        if cfg.get("markupPercent") not in (None, ""):
            cfg["sellingRate"] = None
    return cfg


def special_commercial(quote: Mapping[str, Any], cfg: Mapping[str, Any], kind: str) -> dict[str, Any]:
    """Return sale data without modifying the engine's cost or older API keys."""
    gate = kind == "gate"
    partition = bool(quote.get("partitionConfig"))
    qty = max(int(_num(quote.get("qty")) or 1), 1)
    unit = sale_unit(cfg.get("saleUnit") or cfg.get("sellingBasis") or quote.get("saleUnit"))
    scope = None
    unit_weight = None
    if gate:
        cuts = [row for row in quote.get("cuts", []) if (_num(row.get("pieces")) or 0) > 0]
        metal = _num((quote.get("weight") or {}).get("totalKg"))
        if cuts and metal and all((_num(row.get("usedKg")) or 0) > 0 for row in cuts):
            unit_weight, scope = metal / qty, "metal"
            if quote.get("skylight"):
                unit_weight += _num(quote["skylight"].get("glassWeightKg")) or 0
                scope = "estimated_assembly"
        cost = quote.get("cost") or {}
        total_cost = _num(cost.get("total"))
        complete = bool(cost.get("factoryReady", quote.get("ok", False)))
        area = _num(quote.get("saleAreaSft") if quote.get("fixedFrameThrough") else quote.get("areaSft"))
        package = 0
    else:
        if partition:
            assembled = _num((quote.get("windowUnitWeight") or {}).get("totalKg"))
            if assembled:
                unit_weight, scope = assembled, "estimated_assembly"
            total_cost = _num(quote.get("costTotal"))
            package = _num(quote.get("packageCost")) or 0
            complete = bool(quote.get("costComplete"))
        elif quote.get("showerDesigner"):
            total_cost = _num(quote.get("costTotal"))
            package = 0
            complete = not quote.get("costIncomplete") and total_cost is not None
            unit_weight = _num(quote.get("assemblyWeightKg"))
            if unit_weight:
                scope = "estimated_assembly"
        else:
            total_bom = _num(quote.get("bomTotal"))
            package = _num(quote.get("extrasTotal")) or 0
            total_cost = None if total_bom is None else money_n((total_bom - package) * qty + package)
            complete = total_cost is not None
        area = _num(quote.get("areaSqft"))
        if partition:
            w, h = _num(quote.get("widthMm")), _num(quote.get("heightMm"))
            if w and h:
                area = w * h / (304.8 ** 2)

    pending_preset = gate and isinstance(quote.get("woodenmaxPreset"), Mapping) and quote["woodenmaxPreset"].get("ready") is not True
    pending_skylight = gate and bool(quote.get("skylight") or quote.get("sharedPrivacyScreen")) and not complete
    pattern_blocked = gate and quote.get("patternFits") is False
    errors = (list(quote.get("warnings") or []) or ["The fill pattern does not fit the clear opening."]) if pattern_blocked else []
    if unit == "kg":
        billed = unit_weight * qty if unit_weight is not None else None
        if not billed:
            errors.append("Weight unavailable for this design. Choose Per Opening or Per Sq.Ft.")
    elif unit in ("opening", "pc"):
        billed = float(qty)
    elif unit in ("rft", "rmt"):
        w, h = _num(quote.get("widthMm")), _num(quote.get("heightMm"))
        billed = 2 * (w + h) * qty / (304.8 if unit == "rft" else 1000) if w and h else None
    elif unit == "sqm":
        billed = area * qty / 10.7639 if area else None
    else:
        billed = area * qty if area else None

    if not billed and not errors:
        errors.append("Enter valid opening dimensions for this sale unit.")
    raw_rate = cfg.get("sellingRate") if "sellingRate" in cfg else cfg.get("manualRatePerUnit")
    raw_markup = cfg.get("markupPercent")
    if raw_markup in (None, "") and partition and raw_rate in (None, ""):
        raw_markup = (quote.get("partitionSetup") or {}).get("markupPercent") or None
    rate = amount = margin = None
    if pending_preset:
        errors.extend(quote.get("incomplete") or ["Complete the WoodenMax preset material cost first."])
    if pending_skylight:
        errors.extend(quote.get("incomplete") or ["Complete the material and hardware costs first."])
    if billed and not pattern_blocked and not pending_preset and not pending_skylight:
        if raw_rate not in (None, ""):
            rate = _num(raw_rate)
            if rate is None:
                errors.append("Enter a valid selling rate.")
            else:
                amount = money_n(rate * billed + package)
                if package:
                    rate = amount / billed
        elif raw_markup not in (None, ""):
            markup = _num(raw_markup)
            if markup is None or markup > 10000:
                errors.append("Enter a valid profit percentage.")
            elif not complete or total_cost is None:
                errors.append("Complete the material costs before applying profit.")
            else:
                factor = 1 + markup / 100
                if partition:
                    # Preserve the partition engine's existing per-opening and
                    # one-time-package rounding for every sale unit.
                    amount = money_n(money_n((total_cost - package) / qty * factor) * qty + money_n(package * factor))
                else:
                    amount = money_n(total_cost * factor)
                rate = amount / billed
    # An unfitted pattern may be budgeted but must not enter a quote. Keep
    # provisional values separate from every field used by save/export.
    preview = None
    if pattern_blocked and billed and total_cost is not None:
        tentative_rate = _num(raw_rate) if raw_rate not in (None, "") else None
        markup = _num(raw_markup)
        if tentative_rate is None and raw_rate in (None, "") and markup is not None and markup <= 10000:
            tentative_rate = total_cost * (1 + markup / 100) / billed
        preview = {
            "costPerUnit": money_n(total_cost / billed),
            "sellingRate": round(tentative_rate, 6) if tentative_rate is not None else None,
            "sellingAmount": money_n(tentative_rate * billed) if tentative_rate is not None else None,
        }
    if amount is not None and complete and total_cost is not None:
        margin = money_n(amount - total_cost)
    return {
        "saleUnit": unit, "saleUnitLabel": _LABELS[unit], "qty": qty,
        "billableQty": round(billed, 6) if billed else None,
        "costTotal": total_cost, "costComplete": complete,
        "costPerUnit": money_n(total_cost / billed) if billed and total_cost is not None and complete else None,
        "sellingRate": round(rate, 6) if rate is not None else None, "sellingAmount": amount,
        "inputRate": _num(raw_rate) if raw_rate not in (None, "") else None,
        "marginAmount": margin, "unitWeightKg": round(unit_weight, 4) if unit_weight is not None else None,
        "weightScope": scope, "errors": errors,
        **({"draftEstimate": preview} if preview is not None else {}),
    }


def apply_special_commercial(line: dict[str, Any], commercial: Mapping[str, Any]) -> dict[str, Any]:
    """Use the designer's verified commercial fields when saving/exporting."""
    qty = int(commercial["qty"])
    amount = commercial["sellingAmount"]
    line.update(commercialPricing=True, commercial=dict(commercial),
                commercialTotal=amount if amount is not None else 0.0,
                saleUnit=commercial["saleUnit"], sellingRate=commercial["sellingRate"],
                specialInputRate=commercial.get("inputRate"),
                costPerUnit=commercial["costPerUnit"])
    line["selling"] = ({k: commercial[k] for k in
                       ("saleUnit", "saleUnitLabel", "sellingRate", "billableQty", "sellingAmount", "qty")}
                      if amount is not None else None)
    delta = commercial["marginAmount"]
    if delta is not None:
        line["margin"] = {"sellingAmount": amount, "costAmount": commercial["costTotal"],
                          "marginAmount": delta, "marginPercent": round(delta / amount * 100, 2) if amount else 0.0}
    # Preserve the calculation result's primary price semantics: for gates the
    # factory price remains cost; for Shower it was always the customer amount.
    if line.get("status") == "shower":
        line["price"].update(
            saleUnit=commercial["saleUnit"], unitRate=commercial["sellingRate"],
            unitTotal=money_n(amount / qty) if amount is not None else 0.0,
            subtotal=amount if amount is not None else 0.0,
            total=amount if amount is not None else 0.0,
        )
    return line
