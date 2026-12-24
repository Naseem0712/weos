"""Live commercial pricing — cost from engines + customer selling rate.

Sale units (non-technical labels):
  sqft     — rate × area(sqft) × qty   (default for windows; MAR-QT style)
  sqm      — rate × area(m²) × qty
  opening  — rate × qty               (per window/door)
  rft      — rate × perimeter(ft) × qty
"""

from __future__ import annotations

from typing import Any, Mapping

from WEOS.factory.product_loader import load_product

SALE_UNITS: dict[str, dict[str, str]] = {
    "sqft": {"label": "Per Sq.Ft.", "short": "₹/sft"},
    "sqm": {"label": "Per Sq.M.", "short": "₹/m²"},
    "opening": {"label": "Per Opening", "short": "₹/nos"},
    "rft": {"label": "Per Running Ft", "short": "₹/rft"},
    "rmt": {"label": "Per Running M", "short": "₹/rmt"},
    "pc": {"label": "Per Piece", "short": "₹/pc"},
}


def area_metrics(width_mm: float, height_mm: float) -> dict[str, float]:
    w = max(float(width_mm or 0), 0.0)
    h = max(float(height_mm or 0), 0.0)
    area_sqm = (w * h) / 1_000_000.0
    area_sqft = area_sqm * 10.7639
    peri_mm = 2.0 * (w + h)
    peri_ft = peri_mm / 304.8
    peri_m = peri_mm / 1000.0
    return {
        "widthMm": w,
        "heightMm": h,
        "areaSqm": round(area_sqm, 4),
        "areaSqft": round(area_sqft, 3),
        "perimeterMm": round(peri_mm, 1),
        "perimeterFt": round(peri_ft, 3),
        "perimeterM": round(peri_m, 3),
    }


def default_sale_unit(product: Mapping[str, Any] | None = None) -> str:
    if not product:
        return "sqft"
    specs = product.get("specifications") or {}
    q = product.get("quotation") or {}
    raw = (
        q.get("saleUnit")
        or specs.get("saleUnit")
        or product.get("saleUnit")
        or "sqft"
    )
    key = str(raw).lower().strip()
    aliases = {
        "sft": "sqft",
        "sq.ft": "sqft",
        "sq.ft.": "sqft",
        "per_sft": "sqft",
        "per_sqft": "sqft",
        "m2": "sqm",
        "m²": "sqm",
        "nos": "opening",
        "pcs": "opening",
        "pc": "pc",
        "each": "opening",
        "running_ft": "rft",
        "rft": "rft",
        "rmt": "rmt",
        "running_m": "rmt",
    }
    return aliases.get(key, key if key in SALE_UNITS else "sqft")


def sell_amount(
    *,
    width_mm: float,
    height_mm: float,
    qty: int,
    selling_rate: float,
    sale_unit: str = "sqft",
) -> dict[str, Any]:
    metrics = area_metrics(width_mm, height_mm)
    q = max(int(qty or 1), 1)
    rate = float(selling_rate or 0)
    unit = (sale_unit or "sqft").lower()
    if unit not in SALE_UNITS:
        unit = "sqft"

    if unit == "sqft":
        billable = metrics["areaSqft"] * q
    elif unit == "sqm":
        billable = metrics["areaSqm"] * q
    elif unit == "rft":
        billable = metrics["perimeterFt"] * q
    elif unit == "rmt":
        billable = metrics["perimeterM"] * q
    elif unit == "pc":
        billable = float(q)
    else:  # opening
        billable = float(q)

    from WEOS.factory.fmt import money_n

    amount = money_n(billable * rate)
    return {
        "saleUnit": unit,
        "saleUnitLabel": SALE_UNITS[unit]["label"],
        "sellingRate": money_n(rate),
        "billableQty": round(billable, 4),
        "sellingAmount": amount,
        **metrics,
        "qty": q,
    }


def line_sell_amount(
    line: Mapping[str, Any] | None,
    *,
    selling_rate: Any = None,
    sale_unit: str | None = None,
    qty: int | None = None,
    width_mm: float | None = None,
    height_mm: float | None = None,
) -> dict[str, Any] | None:
    """One amount helper for cart / PDF / scan / excel.

    Railing = running length (RFT/RMT); windows/shower/vent = area or opening.
    """
    from WEOS.factory.fmt import money_n
    from WEOS.factory.line_kind import is_railing_cart_line, line_world

    line = line if isinstance(line, Mapping) else {}
    try:
        q = int(qty if qty is not None else (line.get("qty") or line.get("quantity") or 1))
    except (TypeError, ValueError):
        q = 1
    q = max(q, 1)
    try:
        w = float(width_mm if width_mm is not None else (line.get("width") or 0))
        h = float(height_mm if height_mm is not None else (line.get("height") or 0))
    except (TypeError, ValueError):
        w = h = 0.0
    selling = line.get("selling") if isinstance(line.get("selling"), Mapping) else {}
    opts = line.get("options") if isinstance(line.get("options"), Mapping) else {}
    rq = opts.get("railingQuote") if isinstance(opts, Mapping) and isinstance(opts.get("railingQuote"), Mapping) else {}
    from WEOS.factory.special_commercial import sale_unit as normalized_special_unit

    commercial = line.get("commercial") if isinstance(line.get("commercial"), Mapping) else None
    if commercial is None:
        for key in ("gateQuote", "showerQuote"):
            snapshot = opts.get(key)
            if isinstance(snapshot, Mapping) and isinstance(snapshot.get("commercial"), Mapping):
                commercial = snapshot["commercial"]
                break
    explicit_unit = normalized_special_unit(sale_unit or line.get("saleUnit") or selling.get("saleUnit"))
    if commercial is not None and normalized_special_unit(commercial.get("saleUnit")) == explicit_unit:
        same_qty = commercial.get("qty") == q
        try:
            same_rate = selling_rate in (None, "") or float(selling_rate) == float(commercial.get("sellingRate"))
        except (TypeError, ValueError):
            same_rate = False
        if same_qty and same_rate and commercial.get("sellingAmount") is not None:
            return {k: commercial[k] for k in
                    ("saleUnit", "saleUnitLabel", "sellingRate", "billableQty", "sellingAmount", "qty")}
        if explicit_unit == "kg" or line.get("commercialPricing") is True:
            return None
    if explicit_unit == "kg":
        return None
    rate = selling_rate
    if rate is None or str(rate).strip() == "":
        rate = line.get("sellingRate") or selling.get("sellingRate") or line.get("customerRate")
        if rate is None or str(rate).strip() == "":
            rate = rq.get("sellingPerUnit") or rq.get("sellingRate")
    try:
        rate_n = float(rate)
    except (TypeError, ValueError):
        return None
    unit = str(
        sale_unit or line.get("saleUnit") or selling.get("saleUnit") or rq.get("saleUnit") or "sqft"
    ).strip() or "sqft"
    world = line_world(line)
    if world in ("railing", "staircase_railing") or is_railing_cart_line(line):
        length = w
        if length <= 0:
            try:
                length = float(rq.get("lengthMm") or 0)
            except (TypeError, ValueError):
                length = 0.0
        u = unit.lower()
        if u == "rmt":
            billable = (length / 1000.0) * q
        elif u in ("opening", "pc", "nos", "each"):
            billable = float(q)
        else:
            billable = (length / 304.8) * q
            u = u if u in SALE_UNITS else "rft"
        return {
            "saleUnit": u if u in SALE_UNITS else "rft",
            "saleUnitLabel": SALE_UNITS.get(u, SALE_UNITS["rft"])["label"],
            "sellingRate": money_n(rate_n),
            "billableQty": round(billable, 4),
            "sellingAmount": money_n(billable * rate_n),
            "qty": q,
        }
    if world == "ventilator" and unit.lower() in {"sqft", "sft"}:
        snapshot = opts.get("ventilatorQuote") if isinstance(opts.get("ventilatorQuote"), Mapping) else {}
        config = opts.get("ventilator") if isinstance(opts.get("ventilator"), Mapping) else line.get("ventilator") or {}
        from WEOS.factory.ventilator_catalogue import minimum_billing
        minimum = minimum_billing(config.get("minimumBillingSqft", snapshot.get("minimumBillingSqft", 0)))
        billable = max(w * h / 92903.04, minimum) * q
        amount = money_n(billable * rate_n)
        if (snapshot.get("saleUnit") == "sqft" and snapshot.get("qty") == q
                and snapshot.get("widthMm") == w and snapshot.get("heightMm") == h
                and snapshot.get("sellingPerUnit") == rate_n
                and snapshot.get("sellingTotal") is not None
                and snapshot.get("minimumBillingSqft", 0) == minimum):
            amount = money_n(snapshot["sellingTotal"])
        sell = {"saleUnit":"sqft", "saleUnitLabel":SALE_UNITS["sqft"]["label"],
                "sellingRate":money_n(rate_n), "billableQty":round(billable,4),
                "sellingAmount":amount, "qty":q}
        return _add_line_addons_to_sell(sell, line)
    sell = sell_amount(width_mm=w, height_mm=h, qty=q, selling_rate=rate_n, sale_unit=unit)
    sell = _add_mesh_addon_to_sell(sell, line, qty=q)
    return _add_line_addons_to_sell(sell, line)


def _add_mesh_addon_to_sell(sell: dict[str, Any], line: Mapping[str, Any] | None, *, qty: int | None = None) -> dict[str, Any]:
    """Pleated / rolling mesh is priced separately (area × rate × qty) and added
    on top of the window selling amount as its own ``meshAmount``."""
    try:
        from WEOS.factory.mesh_addon import mesh_addon_for_line
    except Exception:
        return sell
    src = dict(line or {})
    if qty is not None:
        src["qty"] = qty
    addon = mesh_addon_for_line(src)
    amt = float((addon or {}).get("amount") or 0.0)
    if amt <= 0:
        return sell
    from WEOS.factory.fmt import money_n

    out = dict(sell)
    out.setdefault("windowAmount", out.get("sellingAmount"))
    out["meshAmount"] = money_n(amt)
    out["meshLabel"] = (addon or {}).get("label")
    out["sellingAmount"] = money_n(float(out.get("sellingAmount") or 0.0) + amt)
    return out


def _add_line_addons_to_sell(sell: dict[str, Any], line: Mapping[str, Any] | None) -> dict[str, Any]:
    """Per-window commercial extras (hardware, auto door, …) on top of product+mesh."""
    try:
        from WEOS.factory.line_addons import is_line_cancelled, line_addons_for_display, line_addons_total
    except Exception:
        return sell
    if is_line_cancelled(line):
        out = dict(sell)
        out["cancelled"] = True
        out["windowAmount"] = out.get("windowAmount", out.get("sellingAmount"))
        out["addonsAmount"] = 0.0
        out["lineAddons"] = []
        out["sellingAmount"] = 0.0
        return out
    from WEOS.factory.fmt import money_n

    rows = line_addons_for_display(line)
    amt = float(line_addons_total(line) or 0.0)
    out = dict(sell)
    out.setdefault("windowAmount", out.get("sellingAmount"))
    if amt <= 0 and not rows:
        out["addonsAmount"] = 0.0
        out["lineAddons"] = []
        return out
    out["addonsAmount"] = money_n(amt)
    out["lineAddons"] = rows
    out["sellingAmount"] = money_n(float(out.get("sellingAmount") or 0.0) + amt)
    return out


def live_price(line: Mapping[str, Any]) -> dict[str, Any]:
    """Reactive quote preview: factory cost + optional customer selling amount."""
    from WEOS.factory.project_engine import calculate_line
    from WEOS.factory.quote_item_snapshot import product_id_of

    product_id = product_id_of(line)
    product: dict[str, Any] = {}
    if product_id and product_id not in ("railing",):
        from WEOS.factory.product_loader import load_product

        try:
            product = load_product(product_id, strict=False)
        except FileNotFoundError:
            product = {"id": product_id, "displayName": (line or {}).get("displayName") or product_id}

    width = float(line.get("width") or 0) if isinstance(line, Mapping) else 0.0
    height = float(line.get("height") or 0)
    qty = int(line.get("qty") or line.get("quantity") or 1)

    payload = dict(line) if isinstance(line, Mapping) else {}
    payload.setdefault("product", product_id)
    payload.setdefault("width", width)
    payload.setdefault("height", height)
    payload.setdefault("qty", qty)
    from WEOS.factory.line_kind import is_louver_cart_line, is_railing_cart_line, line_world

    if not is_railing_cart_line(payload) and not is_louver_cart_line(payload) and line_world(payload) == "window":
        # Match cart UI default (toughened with a commercial rate). Avoid annealed
        # 5mm_clear when callers omit glass — that id historically had a null rate.
        payload.setdefault("glass", line.get("glass") or "8mm_toughened")
        payload.setdefault("colour", line.get("colour") or "white")
        payload.setdefault("handle", line.get("handle") or "standard")
    # Editor costing is a commercial-only request. Sliding design_cost already
    # calculates the configured series and its BOM; building a complete legacy
    # job (then calculating the very same series again) doubles catalogue/DB work.
    # Existing export / public / specialized callers keep the full path.
    editor_only = payload.pop("editorPricingOnly", False) is True
    prefetched = None
    if editor_only and line_world(payload) == "window" and str(payload.get("system") or "").lower() == "sliding":
        try:
            from WEOS.factory.design_cost import compute_design_cost
            candidate = compute_design_cost(payload, product=product)
            if isinstance(candidate, Mapping) and (
                    (candidate.get("ok") and candidate.get("costEngine") == "live" and
                     (float(candidate.get("total") or 0) > 0 or candidate.get("blockedFinalCost"))) or
                    candidate.get("reason") == "track_catalogue_mismatch"):
                prefetched = candidate
        except Exception:
            # The established complete calculator remains the fallback.
            prefetched = None
    if prefetched is not None:
        calc = {
            "product": product_id, "displayName": product.get("displayName") or product_id,
            "width": width, "height": height, "qty": qty, "system": payload.get("system"),
            "productType": payload.get("productType"), "category": payload.get("category"),
            "options": payload.get("options") or {},
            "status": "cost_pending" if prefetched.get("blockedFinalCost") else "active",
            "price": {"currency": prefetched.get("currency") or "INR",
                      "total": prefetched.get("total") or 0,
                      "unitTotal": prefetched.get("unitTotal") or 0,
                      "breakdown": prefetched.get("breakdown")},
        }
    else:
        calc = calculate_line(payload, include_preview=False)
    if calc.get("commercialPricing") is True:
        commercial = calc["commercial"]
        return {
            "product": product_id, "displayName": calc.get("displayName"),
            "metrics": area_metrics(calc.get("width"), calc.get("height")),
            "qty": calc.get("qty"), "saleUnit": commercial["saleUnit"],
            "saleUnitLabel": commercial["saleUnitLabel"],
            "saleUnits": {**SALE_UNITS, "kg": {"label": "Per kg", "short": "₹/kg"}},
            "selling": calc.get("selling"), "margin": calc.get("margin"), "commercial": commercial,
            "cost": {"currency": "INR", "total": commercial["costTotal"],
                     "unitTotal": commercial["costPerUnit"], "status": calc.get("status")},
            "gate": calc.get("gate"), "shower": calc.get("shower"),
        }

    from WEOS.factory.line_kind import line_world

    special = line_world(payload) in ("railing", "staircase_railing", "shower", "ventilator") or line_world(
        calc
    ) in ("railing", "staircase_railing", "shower", "ventilator")

    if line_world(calc) == "pergola":
        price = calc.get("price") or {}
        return {
            "product": product_id, "displayName": calc.get("displayName"),
            "metrics": area_metrics(width, height), "qty": qty,
            "saleUnit": calc.get("saleUnit"), "saleUnits": SALE_UNITS,
            "selling": calc.get("selling"), "margin": calc.get("margin"),
            "cost": {"currency": "INR", "total": price.get("total"), "unitTotal": price.get("unitTotal"),
                     "breakdown": price.get("breakdown"), "status": "pergola"},
            "pergola": calc.get("pergola"), "weight": calc.get("weight"),
            "lineCalc": {"price": price, "cutList": calc.get("cutList")},
        }

    # Window live strip: design_cost (cut × kg/m × rate) is the only Al/Coat source.
    # Legacy quotation.json / weight×aluminiumPerKg from calculate_line must not
    # supply a size-blind aluminium total that fights the canvas.
    design_cost: dict[str, Any] | None = None
    unit_weight = None
    rejected_layout = None
    try:
        from WEOS.factory.design_cost import compute_design_cost

        # Weight remains usable even for a series with no configured price.
        design_cost = prefetched if prefetched is not None else compute_design_cost(payload, product=product)
        if isinstance(design_cost, Mapping):
            unit_weight = design_cost.get("windowUnitWeight")
            if design_cost.get("reason") == "track_catalogue_mismatch":
                rejected_layout = [str(issue) for issue in design_cost.get("costIssues") or []]
        if not (
            isinstance(design_cost, Mapping)
            and design_cost.get("ok")
            and design_cost.get("costEngine") == "live"
            and (float(design_cost.get("total") or 0) > 0 or design_cost.get("blockedFinalCost"))
        ):
            design_cost = None
    except Exception:
        design_cost = None

    from WEOS.factory.window_weight import fallback_unit_weight, is_weight_window

    if not unit_weight and is_weight_window(payload, product):
        unit_weight = fallback_unit_weight(payload, calc, product_id)

    if rejected_layout is not None:
        # Never re-enable an explicitly rejected track through a legacy fallback.
        cost_total = cost_unit = 0.0
    elif design_cost is not None:
        unit_before_profit = design_cost.get("perWindowCost")
        if unit_before_profit is None:
            cost_total = float(design_cost["total"])
            cost_unit = float(design_cost.get("unitTotal") or (cost_total / max(qty, 1)))
        else:
            cost_unit = float(unit_before_profit)
            cost_total = float(design_cost["total"]) - float(design_cost.get("profitAmount") or 0)
    else:
        cost_total = float((calc.get("price") or {}).get("total") or 0)
        if cost_total <= 0:
            qdet = calc.get("quotationDetail") if isinstance(calc.get("quotationDetail"), Mapping) else {}
            try:
                cost_total = float((qdet or {}).get("total") or 0)
            except (TypeError, ValueError):
                cost_total = 0.0
            if cost_total <= 0:
                for src in (qdet.get("lines") or (calc.get("price") or {}).get("lines") or []):
                    if isinstance(src, Mapping):
                        try:
                            cost_total += float(src.get("amount") or 0)
                        except (TypeError, ValueError):
                            pass
        cost_unit = float((calc.get("price") or {}).get("unitTotal") or (cost_total / max(qty, 1)))

    sale_unit = str(line.get("saleUnit") or calc.get("saleUnit") or default_sale_unit(product))
    selling_rate = line.get("sellingRate")
    if selling_rate is None or selling_rate == "":
        selling_rate = line.get("customerRate") or calc.get("sellingRate")
    # Auto-suggest sell rate from labour+profit design cost when user pre-set those
    if (selling_rate is None or str(selling_rate).strip() == "") and design_cost and design_cost.get("suggestedSellRate"):
        if design_cost.get("labourPerSft") or design_cost.get("profitPercent"):
            selling_rate = design_cost["suggestedSellRate"]
            if design_cost.get("saleUnit"):
                sale_unit = str(design_cost["saleUnit"])
    # The owner may quote an explicit price even while the factory takeoff
    # is on hold. Do not invent an automatic rate when cost is unavailable.
    explicit_sell = line.get("sellingRate") not in (None, "")
    has_sell = (selling_rate is not None and str(selling_rate).strip() != ""
                and (explicit_sell or (rejected_layout is None and not (design_cost or {}).get("blockedFinalCost"))))
    sell = None
    if special and isinstance(calc.get("selling"), Mapping) and (calc.get("selling") or {}).get("sellingAmount"):
        sell = dict(calc["selling"])
        sale_unit = str(sell.get("saleUnit") or sale_unit)
    elif has_sell:
        sell = line_sell_amount(
            calc if special else payload,
            selling_rate=float(selling_rate),
            sale_unit=sale_unit,
            qty=qty,
            width_mm=float(calc.get("width") or width or 0),
            height_mm=float(calc.get("height") or height or 0),
        )

    metrics = area_metrics(width, height)
    margin = None
    if sell:
        margin = {
            "sellingAmount": sell["sellingAmount"],
            "costAmount": round(cost_total, 2),
            "marginAmount": round(sell["sellingAmount"] - cost_total, 2),
            "costEstimateOnly": bool(rejected_layout is not None or (design_cost or {}).get("costComplete") is False or (design_cost or {}).get("blockedFinalCost") or cost_total <= 0),
            "marginPercent": round(
                ((sell["sellingAmount"] - cost_total) / sell["sellingAmount"] * 100.0)
                if sell["sellingAmount"]
                else 0.0,
                1,
            ),
        }

    section_series = line.get("sectionSeries")
    section_specs = {}
    if section_series:
        try:
            from WEOS.factory.section_catalogue import specs_summary_for_series

            section_specs = specs_summary_for_series(str(section_series))
        except Exception:
            section_specs = {}

    cost_block: dict[str, Any] = {
        "currency": (calc.get("price") or {}).get("currency", "INR"),
        "unitTotal": round(cost_unit, 2),
        "total": round(cost_total, 2),
        "status": calc.get("status"),
    }
    if rejected_layout is not None:
        cost_block.update(costComplete=False, blockedFinalCost=True, issueType="configuration",
                          reason="track_catalogue_mismatch", costIssues=rejected_layout)
    if design_cost and design_cost.get("ok"):
        cost_block.update({
            "costEngine": design_cost.get("costEngine"),
            "costComplete": design_cost.get("costComplete"),
            "costIssues": design_cost.get("costIssues") or [],
            **{key: design_cost[key] for key in ("blockedFinalCost", "reason", "issueType",
                                                "budgetEstimateTotal", "budgetEstimatePerWindow", "budgetBasis", "pricingIssues", "commercialEstimateOnly")
               if key in design_cost},
            "perWindowCost": design_cost.get("perWindowCost"),
            "profitAmount": design_cost.get("profitAmount"),
            "profitPercent": design_cost.get("profitPercent"),
            "labourAmount": design_cost.get("labourAmount"),
            "installationAmount": design_cost.get("installationAmount"),
            "aluminiumCost": design_cost.get("aluminiumCost"),
            "coatingCost": design_cost.get("coatingCost"),
            "hardwareCost": design_cost.get("hardwareCost"),
            "epdmCost": design_cost.get("epdmCost"),
            "brushCost": design_cost.get("brushCost"),
            "glassCost": design_cost.get("glassCost"),
            "meshCost": design_cost.get("meshCost"),
            "mesh": design_cost.get("mesh"),
            "wastageCost": design_cost.get("wastageCost"),
            "wastage": design_cost.get("wastage"),
            "interlocks": design_cost.get("interlocks"),
            "breakdown": design_cost.get("breakdown"),
            "suggestedSellRate": design_cost.get("suggestedSellRate"),
            "coatingFinishFamily": design_cost.get("coatingFinishFamily"),
            "coatingBrand": design_cost.get("coatingBrand"),
        })

    return {
        "product": product_id,
        "displayName": calc.get("displayName") or product.get("displayName"),
        "width": width,
        "height": height,
        "qty": qty,
        "metrics": metrics,
        "saleUnits": SALE_UNITS,
        "saleUnit": sale_unit,
        "saleUnitLabel": SALE_UNITS.get(sale_unit, SALE_UNITS["sqft"])["label"],
        "cost": cost_block,
        "designCost": design_cost,
        "windowUnitWeight": unit_weight,
        "displayAmount": round(
            float((sell or {}).get("sellingAmount") or 0) or cost_total,
            2,
        ),
        "selling": sell,
        "margin": margin,
        "meshAddon": calc.get("meshAddon"),
        "sectionSeries": section_series,
        "sectionSpecs": section_specs,
        "description": line.get("description")
        or calc.get("displayName")
        or product.get("displayName"),
        "options": calc.get("options") or {},
        "weight": calc.get("weight"),
        "preview": calc.get("preview"),
        "lineCalc": {
            "price": calc.get("price"),
            "glass": calc.get("glass"),
            "cutList": calc.get("cutList"),
        },
    }


def apply_selling_to_line_result(result: dict[str, Any], line: Mapping[str, Any]) -> dict[str, Any]:
    """Attach commercial selling fields onto a calculate_line result."""
    from WEOS.factory.line_kind import line_world

    # Designer lines already carry commercial totals — do not reprice via window sqft.
    _special = ("railing", "staircase_railing", "shower", "ventilator")
    if line_world(result) in _special or line_world(line) in _special:
        out = dict(result)
        out.setdefault("sectionSeries", None)
        out.setdefault("sectionSpecs", {})
        out.setdefault("sectionDetails", [])
        out.setdefault("specifications", {})
        out.setdefault("layout", {})
        return out

    product = load_product(str(result.get("product") or line.get("product") or ""), strict=False)
    sale_unit = str(line.get("saleUnit") or default_sale_unit(product))
    selling_rate = line.get("sellingRate")
    out = dict(result)
    out["saleUnit"] = sale_unit
    out["description"] = line.get("description") or result.get("displayName")
    out["sectionSeries"] = line.get("sectionSeries")
    out["terms"] = line.get("terms")
    if line.get("sectionSeries"):
        try:
            from WEOS.factory.section_catalogue import specs_summary_for_series

            out["sectionSpecs"] = specs_summary_for_series(str(line.get("sectionSeries")))
        except Exception:
            out["sectionSpecs"] = {}
    if selling_rate is not None and str(selling_rate).strip() != "":
        sell = sell_amount(
            width_mm=float(result.get("width") or 0),
            height_mm=float(result.get("height") or 0),
            qty=int(result.get("qty") or 1),
            selling_rate=float(selling_rate),
            sale_unit=sale_unit,
        )
        # Pleated / rolling mesh add-on rides on top of the window amount
        _mesh_src = dict(line)
        _mesh_src.setdefault("width", result.get("width"))
        _mesh_src.setdefault("height", result.get("height"))
        _mesh_src.setdefault("qty", result.get("qty") or 1)
        if result.get("meshAddon"):
            _mesh_src.setdefault("layout", result.get("layout"))
        sell = _add_mesh_addon_to_sell(sell, _mesh_src, qty=int(result.get("qty") or 1))
        sell = _add_line_addons_to_sell(sell, line)
        if sell.get("meshAmount"):
            out["meshAmount"] = sell["meshAmount"]
        if sell.get("addonsAmount"):
            out["addonsAmount"] = sell["addonsAmount"]
        if sell.get("lineAddons"):
            out["lineAddons"] = sell["lineAddons"]
        if sell.get("cancelled"):
            out["cancelled"] = True
        out["sellingRate"] = sell["sellingRate"]
        out["selling"] = sell
        cost = float((result.get("price") or {}).get("total") or 0)
        out["commercialTotal"] = sell["sellingAmount"]
        out["margin"] = {
            "costEstimateOnly": bool((result.get("designCost") or {}).get("costComplete") is False or (result.get("designCost") or {}).get("blockedFinalCost") or cost <= 0),
            "sellingAmount": sell["sellingAmount"],
            "costAmount": round(cost, 2),
            "marginAmount": round(sell["sellingAmount"] - cost, 2),
            "marginPercent": round(
                ((sell["sellingAmount"] - cost) / sell["sellingAmount"] * 100.0)
                if sell["sellingAmount"]
                else 0.0,
                1,
            ),
        }
    else:
        # Still attach commercial add-ons / cancel even without a selling rate.
        from WEOS.factory.fmt import money_n

        base_total = float((result.get("price") or {}).get("total") or 0)
        sell = _add_line_addons_to_sell(
            {"sellingAmount": money_n(base_total), "windowAmount": money_n(base_total)},
            line,
        )
        out["sellingRate"] = None
        out["selling"] = sell if (sell.get("addonsAmount") or sell.get("cancelled")) else None
        if sell.get("lineAddons"):
            out["lineAddons"] = sell["lineAddons"]
        if sell.get("addonsAmount"):
            out["addonsAmount"] = sell["addonsAmount"]
        if sell.get("cancelled"):
            out["cancelled"] = True
            out["commercialTotal"] = 0.0
        else:
            out["commercialTotal"] = sell.get("sellingAmount", base_total)
    return out
