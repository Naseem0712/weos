"""Calculate a quote-wide markup, without saving or modifying a quote.

Only commercial values are returned. The caller applies the complete plan to
the same draft, after checking its identity/revision. No partial pricing plan
is usable when a line does not have a verified cost.
"""
from __future__ import annotations

from copy import deepcopy
from math import isfinite
from typing import Any, Mapping

from WEOS.factory.fmt import money_n
from WEOS.factory.line_addons import is_line_cancelled
from WEOS.factory.line_kind import line_world


def _positive(value: Any) -> float:
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("No complete cost or billable quantity is available.") from None
    if not isfinite(n) or n <= 0:
        raise ValueError("No complete cost or billable quantity is available.")
    return n


def _cfg(line: Mapping, name: str) -> dict:
    opts = line.get("options") or {}
    original = opts.get(name) if isinstance(opts, Mapping) else None
    if not isinstance(original, Mapping) or not original:
        raise ValueError("Open the product designer and complete its costing setup.")
    return deepcopy(dict(original))


def _plan_line(line: dict, markup: float) -> dict:
    from WEOS.factory.live_pricing import live_price
    from WEOS.factory.project_engine import calculate_line

    qty = _positive(line.get("qty", line.get("quantity", 1)))
    if not qty.is_integer():
        raise ValueError("Enter a valid whole quantity.")
    w, h = _positive(line.get("width")), _positive(line.get("height"))
    pid = str(line.get("productId") or line.get("product") or "")
    if not pid:
        raise ValueError("No product configuration is available.")
    unit = str(line.get("saleUnit") or "sqft").lower()
    world = line_world(line)
    factor = 1 + markup / 100
    # Make a pricing-only input; never infer cost from the previous selling rate.
    req = {**deepcopy(line), "product": pid, "width": w, "height": h,
           "qty": int(qty), "sellingRate": None, "lookupSavedRate": False}
    for key in ("quoteMarkupPct", "markupPercent", "customerRate", "selling", "commercialTotal", "sellingAmount"):
        req.pop(key, None)
    if world in {"gate", "shower"}:
        cfg = _cfg(line, world)
        cfg.update(markupPercent=markup, sellingRate=None, manualRatePerUnit=None,
                   saleUnit=unit, qty=int(qty), commercialPricing=True)
        req["options"] = {**(req.get("options") or {}), world: cfg}
        req.update(commercialPricing=True, specialInputRate=None, quoteMarkupPct=markup,
                   markupPercent=markup, saleUnit=unit)
        result = calculate_line(req, include_preview=False)
        commercial = result.get("commercial") or {}
        if commercial.get("costComplete") is not True or commercial.get("errors"):
            raise ValueError("; ".join(commercial.get("errors") or ["Complete the material costs first."]))
        cost = _positive(commercial.get("costTotal"))
        rate = _positive(commercial.get("sellingRate"))
        amount = _positive(commercial.get("sellingAmount"))
        out_cfg = result.get("options") or {}
        q = out_cfg.get(world + "Quote")
        if not isinstance(q, Mapping) or int(q.get("qty") or 0) != qty:
            raise ValueError("Calculator quantity changed. Edit the product first.")
        return {"kind": world, "cost": cost, "rate": rate, "amount": amount,
                "saleUnit": commercial["saleUnit"], "quote": q}

    if world in {"railing", "staircase_railing"}:
        from WEOS.factory.railing_engine import compute_railing
        cfg = _cfg(line, "railing")
        # Railing calculator prices one run; its published qty is handled on the cart.
        cfg.update(markupPercent=markup, profitPercent=markup, manualRatePerUnit=None, saleUnit=unit)
        cfg["rates"] = {**(cfg.get("rates") or {}), "markupPercent": markup}
        q = compute_railing(cfg)
        billed = _positive(q.get("widthUnit"))
        if str(q.get("saleUnit")) != unit:
            raise ValueError("The railing sale unit is unsupported for this design.")
        # Railing BOM rates are a required component of an actual cost.
        _require_item_rates(q.get("items"))
        cost = _positive((q.get("internal") or {}).get("totalBeforeProfit")) * qty
        rate = _positive(q.get("sellingPerUnit"))
        amount = _positive(q.get("sellingTotal")) * qty
        return {"kind": "railing", "cost": money_n(cost), "rate": rate,
                "amount": money_n(amount), "saleUnit": unit, "quote": q,
                "billableQty": billed * qty}

    if world == "ventilator":
        from WEOS.factory.ventilator_engine import compute_ventilator
        cfg = _cfg(line, world)
        cfg.update(widthMm=w, heightMm=h, qty=int(qty), saleUnit=unit,
                   manualRatePerUnit=None, sellingRate=None, sellingPerUnit=None, markupPercent=None)
        q = compute_ventilator(cfg)
        _require_item_rates(q.get("items"))
        cost = _positive(q.get("bomTotal")) * qty
        billed = _positive(q.get("billableQty"))
        rate = money_n(cost * factor / billed)
        q = compute_ventilator({**cfg, "manualRatePerUnit": rate})
        return {"kind": world, "cost": money_n(cost), "rate": rate,
                "amount": _positive(q.get("sellingTotal")), "saleUnit": str(q.get("saleUnit")),
                "quote": q}

    if world == "pergola":
        result = calculate_line(req, include_preview=False)
        q = result.get("pergola") or {}
        if q.get("errors") or q.get("missing") or q.get("draft"):
            raise ValueError("Complete the pergola's materials and fabrication costs.")
        cost = _positive((result.get("price") or {}).get("total"))
        return {"kind": "base", "cost": cost}
    if world not in {"window", "other"}:
        # Manual-only stubs must not masquerade as a real material cost.
        raise ValueError("This product has no verified automatic cost; complete its costing first.")

    live = live_price(req)
    design = live.get("designCost") or {}
    cost_data = live.get("cost") or {}
    warnings = [str(s) for s in design.get("costIssues") or [] if str(s).strip()]
    # Same warning classification as the saved-design copy pricing path.
    import re
    advisory = re.compile(r"^(Missing profile weight:|Confirm (?:reinforced interlock dimensions and glass bite|the S35 Gulf bottom rail run length|centre shutter cut and glass pocket)|S35 Gulf workshop cuts are not verified|S35 cut geometry is not configured|Regular Domal workshop cuts not verified|Mesh fabric area estimated|Local casement subdivision is an estimate)", re.I)
    hard = [s for s in warnings if not advisory.search(s)]
    if (cost_data.get("costEngine") != "live" or not design.get("ok") or
            design.get("blockedFinalCost") or cost_data.get("blockedFinalCost") or
            design.get("missingMaterialRates") or
            (design.get("costComplete") is False and (not warnings or hard))):
        raise ValueError("; ".join((hard or warnings)[:3]) or "Complete this item's material and fabrication costs.")
    if (line.get("product") == "minimul" or line.get("sectionSeries") == "minimul") and design.get("costComplete") is not True:
        raise ValueError("Complete the MINIMUL series costs before applying markup.")
    if int(live.get("qty") or 0) != qty or float(live.get("width") or 0) != w or float(live.get("height") or 0) != h:
        raise ValueError("Calculator dimensions changed. Edit the product first.")
    return {"kind": "base", "cost": _positive(cost_data.get("total")),
            "costComplete": design.get("costComplete") is not False,
            "warnings": warnings if design.get("costComplete") is False else []}


def _require_item_rates(items: Any) -> None:
    if not isinstance(items, list) or not items:
        raise ValueError("No material bill is available.")
    for row in items:
        if not isinstance(row, Mapping):
            raise ValueError("Incomplete material bill.")
        try:
            qty = float(row.get("qty") or 0)
            rate = float(row.get("rate") or 0)
        except (ValueError, TypeError):
            raise ValueError("Incomplete material bill.") from None
        if qty > 0 and (not isfinite(rate) or rate <= 0):
            raise ValueError("Set a material cost for " + str(row.get("label") or row.get("key") or "the product"))


def quote_bulk_markup(lines: list[dict], markup: float) -> dict:
    if not isfinite(markup) or not 0 <= markup <= 10000:
        raise ValueError("Enter a markup percentage from 0 to 10,000.")
    output, failures = [], []
    for idx, line in enumerate(lines):
        if is_line_cancelled(line):
            continue
        label = str(line.get("serial") or line.get("serialLabel") or line.get("locationName") or "Item " + str(idx + 1))
        try:
            patch = _plan_line(line, markup)
            output.append({"index": idx, "lineId": line.get("lineId"), **patch})
        except (ValueError, TypeError, KeyError, OverflowError) as err:
            failures.append({"index": idx, "label": label, "message": str(err)})
        except Exception:
            failures.append({"index": idx, "label": label, "message": "Cost calculation failed. Open this product and check its setup."})
    # Never return a partial plan which could update only part of the quote.
    if failures or not output:
        return {"ok": False, "failures": failures or [{"label": "Quote", "message": "No active priced designs."}], "items": []}
    return {"ok": True, "markup": markup, "items": output, "failures": []}
