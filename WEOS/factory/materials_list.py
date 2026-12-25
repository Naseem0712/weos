"""Materials + hardware list for products already on a quote.

Uses catalogue / Series Setup display names (not internal ids). Includes
customer name, date, and colour. Suitable for printable HTML or PDF attach.
"""

from __future__ import annotations

from datetime import date
from math import isfinite
import re
from typing import Any, Mapping, Sequence

from WEOS.factory.line_kind import specialty_materials_world
from WEOS.factory.tenant_catalogue import memoize_export_catalogue_reads


def _str(v: Any) -> str:
    return str(v or "").strip()


def _f(v: Any, default: float = 0.0) -> float:
    try:
        if v is None or v == "":
            return default
        return float(v)
    except (TypeError, ValueError):
        return default


def _glass_catalogue_name(line: Mapping[str, Any]) -> str:
    name = _str(line.get("glassName") or line.get("glassLabel"))
    if name and not name.startswith("5mm_") and "mm_" not in name.replace(" ", ""):
        # Prefer human label already on the line
        pass
    gid = _str(line.get("glass"))
    try:
        from WEOS.factory.glass_catalogue import get_glass
        from WEOS.factory.quote_item_snapshot import get_glass_snapshot, glass_display_label

        snap_g = get_glass_snapshot(line)
        label = glass_display_label(snap_g) if snap_g else ""
        if label:
            return _str(label)
        g = get_glass(gid) if gid else None
        if isinstance(g, Mapping):
            return _str(g.get("name") or g.get("label") or g.get("displayName") or gid)
    except Exception:
        pass
    # Snapshot
    snap = line.get("itemSnapshot") or line.get("snapshot") or {}
    if isinstance(snap, Mapping):
        gn = _str(snap.get("glass_name_snapshot") or snap.get("glassName"))
        if gn:
            return gn
    return name or gid or "—"


def _colour_label(line: Mapping[str, Any]) -> str:
    c = _str(line.get("colour") or line.get("color") or (line.get("options") or {}).get("colour"))
    if not c:
        return "—"
    return c.replace("_", " ").title()


def _product_label(line: Mapping[str, Any]) -> str:
    return (
        _str(line.get("displayName") or line.get("description") or line.get("product"))
        or "Product"
    )


def _materials_rows_for_gate(line: Mapping[str, Any], *, product: Mapping[str, Any] | None = None,
                            include_elevations: bool = False) -> dict[str, Any]:
    """Factory material list from gateQuote cuts + nests (used kg AND purchase kg)."""
    opts = line.get("options") if isinstance(line.get("options"), Mapping) else {}
    q = (opts or {}).get("gateQuote") if isinstance(opts, Mapping) else None
    if not isinstance(q, Mapping):
        q = line.get("gate") if isinstance(line.get("gate"), Mapping) else {}
    if not isinstance(q, Mapping) or not q.get("cuts"):
        try:
            from WEOS.factory.gate_engine import compute_gate, ensure_gate_dims

            cfg = dict((opts or {}).get("gate") or line.get("gate") or {})
            cfg = ensure_gate_dims(
                cfg,
                width=float(line.get("width") or 0) or None,
                height=float(line.get("height") or 0) or None,
            )
            q = compute_gate(cfg)
        except Exception:
            q = {}
    materials: list[dict[str, Any]] = []
    nests = q.get("nests") if isinstance(q.get("nests"), Mapping) else {}
    for cut in q.get("cuts") or []:
        if not isinstance(cut, Mapping) or _f(cut.get("pieces")) <= 0:
            continue
        sid = _str(cut.get("sectionId"))
        nest_key = cut.get("nestKey",sid) if q.get("sharedPrivacyScreen") else sid
        nest = nests.get(nest_key) if isinstance(nests.get(nest_key), Mapping) else {}
        materials.append({
            "kind": "profile",
            "name": _str(cut.get("sectionName") or sid),
            "seriesId": "structural",
            "sectionId": sid,
            "role": _str(cut.get("memberRole")),
            "roleLabel": _str(cut.get("memberRole")).replace("_", " "),
            "qty": cut.get("pieces"),
            "pcs": cut.get("pieces"),
            "unit": "RM",
            "lengthM": cut.get("usedM"),
            "cutLengthM": (_f(cut.get("cutLengthMm")) / 1000.0) if cut.get("cutLengthMm") else cut.get("usedM"),
            "sides": _str(cut.get("designId")),
            "use": _str(cut.get("memberRole")),
            "stock": f"{_f(nest.get('stockLengthFt')):g} ft stock" if nest.get("stockLengthFt") else "",
            "weightKg": cut.get("usedKg"),
            "weightKgPerM": cut.get("weightKgPerM"),
            "purchaseKg": nest.get("purchaseKg"),
            "bars": nest.get("bars"),
            "rate": (nest.get("purchase") or {}).get("rate") if isinstance(nest.get("purchase"), Mapping) else None,
            "rateUnit": nest.get("purchaseRateUnit"),
            "amount": (nest.get("purchase") or {}).get("amount") if isinstance(nest.get("purchase"), Mapping) else None,
            "colour": _str(cut.get("finish")) if q.get("sharedPrivacyScreen") else _colour_label(line),
            "remarks": cut.get("note") or cut.get("joint") or "",
            "ends": (f"{cut['startAngle']}° / {cut['endAngle']}°"
                     if cut.get("startAngle") is not None and cut.get("endAngle") is not None else
                     {"mitre": "45° / 45°", "butt": "90° / 90°", "square": "90° / 90°"}.get(cut.get("endCut"), "Verify joint")),
        })
    # Gate cuts and hardware are per opening; nests already include line qty.
    # Group on actual section, role, both ends and cut length, not just length.
    scale = max(_f(line.get("qty") or line.get("quantity") or q.get("qty"), 1), 1)
    grouped = {}
    for m in materials:
        key = (m["sectionId"], m["role"], m["cutLengthM"], m["ends"], m["sides"] if q.get("screenLayout",{}).get("runs") else None)
        if key not in grouped:
            grouped[key] = dict(m, pcs=0, qty=0, lengthM=0, weightKg=0,
                                sides=m["sides"] if q.get("screenLayout",{}).get("runs") else m["roleLabel"])
        dest = grouped[key]
        dest["pcs"] += m["pcs"] * scale
        dest["qty"] += m["qty"] * scale
        dest["lengthM"] += _f(m["lengthM"]) * scale
        if m.get("weightKg") is None or dest["weightKg"] is None:
            dest["weightKg"] = None
        else:
            dest["weightKg"] += _f(m["weightKg"]) * scale
    materials = list(grouped.values())
    # Section roll-up rows for factory (used kg + purchase kg).
    # Shared-screen mixed stock remains separate by actual purchased length.
    for sid, source_nest in nests.items():
        if not isinstance(source_nest, Mapping):
            continue
        stock_groups = source_nest.get("stockBreakdown") if q.get("sharedPrivacyScreen") else None
        for group in stock_groups or [source_nest]:
            nest = {**source_nest, **group}
            materials.append({
                "kind": "section_total", "name": f"TOTAL {_str(nest.get('sectionName') or sid)}",
                "seriesId": "structural", "sectionId": nest.get("sectionId",sid) if q.get("sharedPrivacyScreen") else sid,
                "role": "section_total", "pcs": nest.get("bars"), "unit": "bars",
                "lengthM": nest.get("usedM"), "cutLengthM": nest.get("usedM"),
                "weightKg": nest.get("usedKg"), "purchaseKg": nest.get("purchaseKg"), "bars": nest.get("bars"),
                "stock": f"{_f(nest.get('stockLengthFt')):g} ft",
                "rate": nest.get("purchaseRate"), "rateUnit": nest.get("purchaseRateUnit"),
                "amount": (nest.get("purchaseAmount") or 0)+(nest.get("coatingAmount") or 0) if stock_groups and nest.get("purchaseAmount") is not None else (nest.get("purchase") or {}).get("amount") if isinstance(nest.get("purchase"), Mapping) else None,
                "colour": _str(nest.get("finish")) if q.get("sharedPrivacyScreen") else _colour_label(line),
                "remarks": f"used {nest.get('usedKg')} kg · purchase {nest.get('purchaseKg')} kg · bars {nest.get('bars')}" + (f" · coating {nest.get('coatingBasisQty'):g} {nest.get('coatingUnit')} × {nest.get('coatingRate'):g}" if q.get("sharedPrivacyScreen") and nest.get("coatingRate") is not None else ""),
                **({"mixedScreenStock":True,"plotStockHold":bool(q.get("screenLayout",{}).get("runs"))} if stock_groups else {}),
            })
    hardware: list[dict[str, Any]] = []
    for h in q.get("hardware") or []:
        if not isinstance(h, Mapping) or (q.get("sharedPrivacyScreen") and h.get("isCharge")):
            continue
        hardware.append({
            "kind": "hardware",
            "name": _str(h.get("name") or h.get("catalogueId")) + (f" · {h['panelId']}" if q.get("screenLayout",{}).get("runs") and h.get("panelId") else ""),
            "qty": _f(h.get("qty")) * scale,
            "unit": "PC",
            "rate": h.get("unitRate"),
            "amount": h.get("amount"),
            "remarks": "included in package" if h.get("includedInPackage") else h.get("qtyBasis"),
        })
    elevation = None
    cad_sheets=[]
    if include_elevations and q.get("widthMm") and q.get("heightMm"):
        from base64 import b64encode
        from WEOS.factory.gate_engine import gate_svg
        try:
            config = opts.get("gate") if isinstance(opts.get("gate"), Mapping) else {}
            drawing = gate_svg(config, quote=q)
            if q.get("sharedPrivacyScreen"):
                from WEOS.factory.shared_screen_cad import svg_sheets
                cad_sheets=["data:image/svg+xml;base64,"+b64encode(sheet.encode()).decode() for sheet in svg_sheets(q)]
            if drawing:
                elevation = "data:image/svg+xml;base64," + b64encode(drawing.encode()).decode()
        except (AttributeError, TypeError, ValueError, KeyError, ZeroDivisionError):
            pass
    return {
        "elevationData": elevation,
        **({"elevationSheets":cad_sheets} if cad_sheets else {}),
        "lineId": _str(line.get("lineId") or line.get("id")),
        "product": "Aluminium vertical louvers" if q.get("fixedFrameThrough") else _str((product or {}).get("displayName") or _product_label(line)),
        "productId": _str((product or {}).get("id") or line.get("product")),
        "qty": _f(line.get("qty") or line.get("quantity"), 1),
        "size": f"{_f(line.get('width') or q.get('widthMm')):g} × {_f(line.get('height') or q.get('heightMm')):g} mm",
        "colour": _colour_label(line),
        "materials": materials,
        "hardware": hardware,
        "glass": {"name": "—", "areaSft": 0},
        "designCost": (q.get("cost") or {}).get("total") if isinstance(q.get("cost"), Mapping) else q.get("sellingTotal"),
        "costBreakdown": q.get("cost") if isinstance(q.get("cost"), Mapping) else None,
        "nests": nests,
        "weight": q.get("weight"),
        "coating": q.get("coating"),
        "incomplete": [msg for msg in (q.get("incomplete") or [])
                       if not (q.get("geometryVerified") is True and str(msg).endswith(("weightKgPerM", "purchase rate")))],
        **({"geometryVerified": q.get("geometryVerified") is True,
            "procurementWarnings": [
                ("Missing profile weight: " if str(msg).endswith("weightKgPerM") else "Missing profile rate: ") + str(msg)
                for msg in (q.get("incomplete") or []) if str(msg).endswith(("weightKgPerM", "purchase rate"))] + list(q.get("procurementWarnings") or [])}
           if q.get("fixedFrameThrough") or q.get("sharedPrivacyScreen") else {}),
    }


def _ventilator_preset_config(line):
    opts=line.get("options") or {}
    cfg=opts.get("ventilator") if isinstance(opts,Mapping) else None
    if not isinstance(cfg,Mapping): cfg=line.get("ventilator")
    return cfg if isinstance(cfg,Mapping) and cfg.get("layoutPreset") else None


def _ventilator_preset_materials(line,cfg,include_elevations=False):
    # Do not send a ventilator through generic window nesting or silently issue
    # an ordinary rectangular pane where a special fan cutout is required.
    from base64 import b64encode
    from WEOS.factory.ventilator_engine import compute_ventilator,ventilator_svg
    opts=line.get("options") or {}
    q=opts.get("ventilatorQuote") if isinstance(opts,Mapping) else None
    out={"product":"Casement ventilator","qty":_f(line.get("qty") or line.get("quantity"),1),
         "geometryVerified":False,"stockPlanPending":True,"materials":[],"hardware":[],"glass":{},
         "colour":_colour_label(line),"procurementWarnings":["HOLD: confirm ventilator profile stock and vendor deductions before ordering or cutting."]}
    try:
        if not isinstance(q,Mapping) or not q.get("presetPlan"):
            q=compute_ventilator(cfg)
        plan=q["presetPlan"]
        if any(p.get("fan") and p.get("role","").startswith("louvers") for p in plan["panels"]):
            out["procurementWarnings"].append("HOLD: historical fan/louver overlap. Edit layout to specify an independent fan bay or glass cutout.")
            return out
        out["materials"]=[dict(c,kind="profile",cutLengthM=c.get("lengthM"),colour=q["colour"]) for c in plan["cuts"]]
        order_keys={"mullion_connector","casement_hardware","handle","hinge"}
        out["hardware"]=[{"name":r["label"],"qty":r["qty"],"unit":r["unit"]} for r in q["items"] if r["key"] in order_keys]
        panes=[]
        for p in plan["panes"]:
            p=dict(p)
            if p.get("cutout"):
                hole=p["cutout"]
                p["position"]+=f" · Ø{hole['diameterMm']:g} mm central cutout; verify before toughening"
                p["templateRequired"]=True
            panes.append(p)
        out["glass"]={"name":q["glassLabel"],"panes":panes,
                      "areaSft":sum(p["widthMm"]*p["heightMm"] for p in panes)/92903.04}
        out["procurementWarnings"].extend(plan["checks"])
        if include_elevations:
            out["elevationData"]="data:image/svg+xml;base64,"+b64encode(ventilator_svg(cfg,q).encode()).decode()
    except (ValueError,TypeError,KeyError):
        out["procurementWarnings"].append("Exact saved ventilator preset plan unavailable; reopen for verification.")
    return out


def materials_rows_for_line(line: Mapping[str, Any], *, design: Mapping[str, Any] | None = None,
                            include_elevations: bool = False) -> dict[str, Any]:
    """One quote line → materials, hardware, glass with catalogue names."""
    from WEOS.factory.design_cost import compute_design_cost
    from WEOS.factory.quote_item_snapshot import product_id_of

    vent_cfg=_ventilator_preset_config(line)
    if vent_cfg:
        return _ventilator_preset_materials(line,vent_cfg,include_elevations)
    opts = line.get("options") or {}
    from WEOS.factory.design_cost import c40_gallery_preset_marker
    marker_present,_=c40_gallery_preset_marker(line)
    if marker_present and (line.get("sectionSeries") or opts.get("sectionSeries") or product_id_of(line))=="40mm_casement_standard":
        gallery_cost=design if isinstance(design,Mapping) else compute_design_cost(line)
        if gallery_cost.get("reason")=="c40_gallery_workshop_hold":
            checks=list(gallery_cost.get("costIssues") or ["C40 gallery workshop profile needs verification."])
            # A held DGU or modified variant must never inherit a generic
            # standard stock plan or issue the unverified bead dimensions.
            return {"product":_product_label(line),"colour":_colour_label(line),
                    "qty":_f(line.get("qty") or line.get("quantity"),1),"materials":[],"hardware":[],"glass":{},
                    "c50CutPlan":{"state":"hold","seriesId":"40mm_casement_standard","cuts":[],"panes":[],"checks":checks},
                    "geometryVerified":False,"stockPlanPending":True,"procurementWarnings":checks}
    cfg = opts.get("shower") if isinstance(opts, Mapping) else None
    if not isinstance(cfg, Mapping):
        cfg = line.get("shower")
    if isinstance(cfg, Mapping) and cfg.get("showerDesigner") is True and not cfg.get("partitionConfig"):
        from WEOS.factory.shower_workshop import shower_workshop_row
        try:
            return shower_workshop_row(line, cfg, include_elevations=include_elevations)
        except ValueError as exc:
            return {"product": "Shower", "qty": _f(line.get("qty"), 1), "showerWorkshop": True,
                    "geometryVerified": False, "incomplete": [str(exc)], "glass": {}}
    if isinstance(cfg, Mapping) and cfg.get("partitionConfig"):
        from base64 import b64encode
        from WEOS.factory.glass_partition_engine import compute_partition, partition_svg

        try:
            q = compute_partition({**cfg, "widthMm": line.get("width") or cfg.get("widthMm"),
                                  "heightMm": line.get("height") or cfg.get("heightMm"),
                                  "qty": line.get("qty") or cfg.get("qty") or 1})
        except ValueError as exc:
            return {"product": "Glass Partition Systems", "qty": _f(line.get("qty"), 1),
                    "geometryVerified": False, "incomplete": [str(exc)], "glass": {}}
        b = q["partitionSetup"]
        roles = {panel["label"]: panel["role"].title() for panel in q["panels"]}
        mats = [{"kind": "profile", "name": c["profile"],
                 "sides": f'{c["panel"]} · {roles[c["panel"]]}' if c["panel"] in roles else c["panel"],
                 "pcs": c["quantity"], "ends": c["angle"],
                 **({"clearSpanMm": c["length_mm"]} if c.get("templateRequired")
                    else {"cutLengthM": c["length_mm"]/1000})}
                for c in q["cuts"]]
        for r in q["items"]:
            stock = []
            if r["key"] == "track":
                by_length = {}
                for bar in r.get("stockPlan") or []:
                    ft = bar["stockLengthFt"]
                    by_length[ft] = by_length.get(ft, 0) + 1
                stock = sorted(by_length.items())
            elif r["key"] in ("vertical", "horizontal", "divider", "custom_divider"):
                stock = [(b["profileStockMm"]/304.8, r["qty"])]
            for length, bars in stock:
                mats.append({"kind": "section_total", "name": r["label"], "stock": f"{length:g} ft",
                             "pcs": bars, "partitionStock": True, "unit": "bars"})
        draw = (("data:image/svg+xml;base64," + b64encode(partition_svg(q).encode()).decode())
                if include_elevations else None)
        return {"product": f"Telescopic {q['partitionConfig']} · Glass Partition Systems",
                "colour": _colour_label(line), "qty": q["qty"], "materials": mats,
                "hardware": [{"name": r["label"], "qty": r["qty"], "unit": r["unit"]}
                             for r in q["items"] if r["key"] in ("gi", "divider_connector", "sliding_kit")],
                "glass": {"name": q["glassLabel"], "areaSft": q["glassStockAreaSqft"],
                          "panes": [{**g, "position": (f"{g['panel']} / {g['zone']}" if q["customLayout"] else g["panel"])}
                                    for g in q["glassCuts"]], "partitionZones": q["customLayout"],
                          "glassKgPerWindow": q["glassKg"]},
                "partitionGlassBilling": q["glassStockAreaSqft"],
                "designCost": q["costTotal"] if q["costComplete"] else None,
                "elevationData": draw, "geometryVerified": not q["customLayoutChecks"],
                "incomplete": q["customLayoutChecks"]}

    specialty = specialty_materials_world(line)
    if specialty == "shower":
        # An old/incomplete shower must not fall back to a sliding window BOM.
        return {"product": "Shower", "qty": _f(line.get("qty") or line.get("quantity"), 1),
                "showerWorkshop": True, "geometryVerified": False, "glass": {},
                "procurementWarnings": ["Reopen this shower in the Shower Designer and save its layout before ordering."]}

    product: dict[str, Any] = {}
    pid = product_id_of(line) if line else None
    if pid:
        try:
            from WEOS.factory.product_loader import load_product

            product = load_product(pid, strict=False)
        except Exception:
            product = {"id": pid, "displayName": _product_label(line)}

    # Gate / grill / privacy — factory list from gateQuote nests + cuts
    try:
        from WEOS.factory.line_kind import is_gate_cart_line

        if is_gate_cart_line(line):
            return _materials_rows_for_gate(line, product=product, include_elevations=include_elevations)
    except Exception:
        pass

    from WEOS.factory.line_kind import is_pergola_cart_line
    if is_pergola_cart_line(line):
        from WEOS.factory.pergola_engine import calculate, drawing
        pg = calculate(line)
        metals = [
            {**cut, "kind": "profile", "qty": cut["pcs"], "unit": "RM",
             "cutLengthM": cut["lengthMm"]/1000, "roleLabel": cut["role"],
             "purchaseKg": None, "colour": _colour_label(line)}
            for cut in pg["cuts"]
        ]
        metals.extend(
            {"kind": "section_total", "name": stock["name"], "sectionId": stock["sectionId"],
             "pcs": stock["barCount"], "qty": stock["barCount"], "unit": "bars",
             "stock": f"{stock['stockLengthMm']:g} mm",
             "purchaseKg": stock["purchaseKg"], "amount": stock["amount"],
             "remarks": f"Offcuts {stock['offcutMm']:g} mm; kerf {stock['kerfTotalMm']:g} mm"}
            for stock in pg["stock"]
        )
        coverings = [
            {"kind": "roof_cover", "name": cover["name"], "pcs": cover["pcs"], "qty": cover["pcs"], "unit": "PC",
             "remarks": f"{cover['widthMm']:g} x {cover['heightMm']:g} x {cover['thicknessMm']:g} mm · {cover['spec']}"}
            for cover in pg["covers"]
        ]
        floor = pg.get("floor") or {}
        if floor.get("areaSqft") is not None:
            coverings.append(dict(kind="floor", name=floor.get("spec") or "Floor allowance",
                                  qty=floor["areaSqft"], unit="sft", widthMm=floor["widthMm"],
                                  depthMm=floor["depthMm"], remarks=f"Scope: {floor['scope']}"))
        fixes = [{"kind":"hardware", "name":" · ".join(filter(None, (f["name"],f.get("spec")))),
                  "qty":f["qty"], "unit":"PC"} for f in pg.get("fixings") or [] if f.get("qty") is not None]
        elevation = None
        if include_elevations and pg.get("width") and pg.get("depth") and pg.get("postHeight"):
            from base64 import b64encode
            try:
                svg = drawing(pg, allow_draft=False)
                if svg:
                    elevation = "data:image/svg+xml;base64," + b64encode(svg.encode()).decode()
            except (AttributeError, TypeError, ValueError, KeyError, ZeroDivisionError):
                pass
        return {
            "lineId": line.get("lineId"), "product": _product_label(line), "productId": pid,
            "qty": pg.get("qty"), "size": f"{pg['width']} W × {pg['depth']} D × {pg['postHeight']} H mm",
            "width": pg["width"], "depth": pg["depth"], "height": pg["postHeight"], "elevationData": elevation,
            "colour": _colour_label(line), "materials": metals + coverings, "hardware": fixes,
            "glass": {"name": "—", "areaSft": 0}, "designCost": pg["total"],
            "costBreakdown": pg["costs"], "weight": pg["weights"],
            "incomplete": pg["errors"] + pg["missing"], "nests": {},
        }

    if specialty:
        # Fail closed when the dedicated material list isn't available. A saved
        # window series/program on the line isn't evidence of a valid BOM.
        return {"product": _product_label(line), "productId": pid,
                "qty": _f(line.get("qty") or line.get("quantity"), 1),
                "geometryVerified": False, "glass": {},
                "procurementWarnings": ["No verified material list for this design. Generate its product-specific list before ordering."]}

    if design is None:
        design = compute_design_cost(line, product=product)
    from WEOS.factory.glass_compatibility import line_glass_issue, checked_cost
    glass_issue = line_glass_issue(line, product)
    if glass_issue:
        return {"lineId":line.get("lineId"), "product":_product_label(line), "productId":pid,
                "qty":_f(line.get("qty"),1), "geometryVerified":False, "stockPlanPending":True,
                "materials":[], "hardware":[], "glass":{}, "procurementWarnings":[glass_issue],
                "costIssues":[glass_issue]}
    design = checked_cost(line, product, dict(design))
    glazing_hold = bool(design.get("glazingFabricationHold"))
    materials: list[dict[str, Any]] = []
    hardware: list[dict[str, Any]] = []

    waste = design.get("wastage") if isinstance(design.get("wastage"), Mapping) else {}
    waste_m = _f(waste.get("wastageMetres"))
    waste_pct = _f(waste.get("wastagePercent"))
    stock_std = waste.get("stdLengthM")
    line_qty = max(_f(line.get("qty") or line.get("quantity"), 1.0), 1.0)

    colour_raw = _str(line.get("colour") or line.get("color") or (line.get("options") or {}).get("colour"))
    finish_family = _str(design.get("coatingFinishFamily") or "")
    coat_brand = _str(design.get("coatingBrand") or "")
    if not finish_family and colour_raw:
        try:
            from WEOS.factory.commercial_defaults import finish_family_for_colour, default_coating_brand
            finish_family = finish_family_for_colour(colour_raw)
            coat_brand = coat_brand or default_coating_brand()
        except Exception:
            finish_family = "plain"
    colour_detail = _colour_label(line)
    if finish_family:
        colour_detail = f"{colour_detail} · {finish_family}"
        if coat_brand:
            colour_detail = f"{colour_detail} · {coat_brand}"

    for p in design.get("profiles") or []:
        pcs = p.get("pcs")
        if pcs is None:
            pcs = p.get("qty")
        materials.append({
            "kind": "profile",
            "name": _str(p.get("catalogueName") or p.get("name")),
            "seriesId": _str(p.get("seriesId") or design.get("seriesId") or product.get("id") or ""),
            "sectionId": _str(p.get("sectionId") or ""),
            "role": _str(p.get("role") or p.get("use") or ""),
            "roleLabel": _str(p.get("roleLabel") or ""),
            "qty": p.get("qty"),
            "pcs": pcs,
            "unit": p.get("unit") or "RM",
            "lengthM": p.get("lengthM") or p.get("metres"),
            "cutLengthM": p.get("lengthM"),
            **({"verticalRuleConfirmed": True} if p.get("verticalRuleConfirmed") else {}),
            "sides": _str(p.get("sides") or p.get("remarks") or p.get("use") or ""),
            "use": _str(p.get("use") or ""),
            "stock": _str(p.get("stock")) or (f"{_f(stock_std):g} m stock" if stock_std else ""),
            "weightKg": p.get("weightKg"),
            "weightKgPerM": p.get("weightKgPerM"),
            "aluminiumPerM": p.get("aluminiumPerM"),
            "coatingPerM": p.get("coatingPerM"),
            "aluminiumAmount": p.get("aluminiumAmount"),
            "coatingAmount": p.get("coatingAmount"),
            "amount": p.get("amount"),
            "rate": p.get("rate"),
            "rateUnit": p.get("rateUnit"),
            "colour": _str(p.get("colour") or colour_raw) or colour_detail,
            "finishFamily": finish_family or None,
            "coatingBrand": coat_brand or None,
            "wastageM": None,
            "wastagePercent": waste_pct if waste_pct > 0 else None,
            "remarks": p.get("remarks") or p.get("use") or "",
            "joint": p.get("ends") or p.get("joint"),
        })
    def _hw_display(h: Mapping[str, Any]) -> tuple[str, str]:
        try:
            from WEOS.factory.hardware_brands import resolve_hardware_brand

            brand = resolve_hardware_brand(
                h,
                brand=h.get("brand"),
                origin=h.get("origin") or h.get("hardwareOrigin"),
                name=h.get("catalogueName") or h.get("name") or h.get("description"),
            )
        except Exception:
            brand = _str(h.get("brand"))
        nm = _str(h.get("catalogueName") or h.get("name") or h.get("description"))
        if brand and brand.lower() not in nm.lower():
            nm = f"{brand} {nm}".strip()
        return nm, brand

    for h in design.get("hardware") or []:
        if not isinstance(h, Mapping):
            continue
        nm, brand = _hw_display(h)
        hardware.append({
            "kind": "hardware",
            "name": nm,
            "brand": brand,
            "qty": h.get("qty"),
            "pcs": h.get("qty"),
            **({"physicalPieces": h["physicalPieces"]} if "physicalPieces" in h else {}),
            "unit": h.get("unit") or "PC",
            "unitRate": h.get("unitRate") if h.get("unitRate") is not None else h.get("rate"),
            "amount": h.get("amount"),
            "remarks": h.get("remarks") or "",
            "source": _str(h.get("source")),
        })

    # Mesh fabric (in-track standard/premium · rolling · collapsible)
    mesh_lines = list(design.get("meshLines") or [])
    if not mesh_lines:
        try:
            from WEOS.factory.mesh_addon import mesh_fabric_for_line, mesh_fabric_material_row

            fabric = mesh_fabric_for_line(line)
            if fabric:
                mesh_lines = [mesh_fabric_material_row(fabric)]
        except Exception:
            mesh_lines = []
    for m in mesh_lines:
        if not isinstance(m, Mapping):
            continue
        materials.append({
            "kind": "mesh",
            "name": _str(m.get("catalogueName") or m.get("name") or "Mesh"),
            "qty": m.get("qty") or m.get("areaSft"),
            "pcs": m.get("pcs") or 1,
            "unit": m.get("unit") or "sft",
            "areaSft": m.get("areaSft") or m.get("qty"),
            "widthMm": m.get("widthMm"),
            "heightMm": m.get("heightMm"),
            "fabricCutsMm": m.get("fabricCutsMm"),
            "unitRate": m.get("unitRate") if m.get("unitRate") is not None else m.get("rate"),
            "amount": m.get("amount"),
            "sides": _str(m.get("formula") or m.get("type") or ""),
            "use": "mesh_fabric",
            "stock": "—",
            "remarks": _str(m.get("remarks") or m.get("formula") or ""),
        })
    # A reopened line can carry the previous drawing's generated hardware.
    for h in (line.get("hardware") or []) if not design.get("ok") else ():
        if isinstance(h, Mapping):
            nm, brand = _hw_display(h)
            if nm and not any(x["name"] == nm for x in hardware):
                hardware.append({
                    "kind": "hardware",
                    "name": nm,
                    "brand": brand,
                    "qty": h.get("qty") or h.get("quantity"),
                    "pcs": h.get("qty") or h.get("quantity"),
                    "unit": h.get("unit") or "PC",
                    "unitRate": h.get("unitRate") if h.get("unitRate") is not None else h.get("rate"),
                    "amount": h.get("amount"),
                    "remarks": "",
                })

    from base64 import b64encode
    from WEOS.factory.line_kind import line_world
    from WEOS.factory.svg_export import elevation_svg_for_line

    elevation_data = None
    if include_elevations and line_world(line) in {"window", "other"} and pid and line.get("width") and line.get("height"):
        # Regenerate from the saved line's options. No arbitrary cached preview
        # SVG, uploaded photo, or current cart values are used in this report.
        try:
            drawing = elevation_svg_for_line({k:v for k,v in line.items() if k != "preview"}, style="preview")
            if drawing:
                elevation_data = "data:image/svg+xml;base64," + b64encode(drawing.encode("utf-8")).decode("ascii")
        except (TypeError, ValueError, KeyError):
            pass
    glass_name = _glass_catalogue_name(line)
    g = design.get("glass") if isinstance(design.get("glass"), Mapping) else {}
    glass_row = {
        "kind": "glass",
        "name": _str(g.get("catalogueName") or g.get("packName") or g.get("name") or glass_name),
        "packName": _str(g.get("packName") or g.get("catalogueName") or g.get("name") or glass_name),
        "qty": g.get("paneCount") or 1,
        "pcs": g.get("paneCount") or 1,
        "panes": g.get("panes") or [],
        "areaBasis": g.get("areaBasis"),
        "unit": "sft",
        "areaSft": g.get("areaSft"),
        "widthMm": g.get("widthMm") or line.get("width"),
        "heightMm": g.get("heightMm") or line.get("height"),
        "sizeLabel": g.get("sizeLabel") or (
            f"{line.get('width')}×{line.get('height')} mm"
            if line.get("width") and line.get("height") else ""
        ),
        "thicknessMm": g.get("thicknessMm"),
        "colour": g.get("colour"),
        "kindGlass": g.get("kind"),
        "unitRate": g.get("unitRate"),
        "amount": g.get("amount"),
        "remarks": "",
    }

    from WEOS.factory.c50_workshop import build_casement_workshop_plan

    # Never replace a mixed job's (or an invalid mixed layout's empty) module
    # cuts with the legacy full-opening C40/C50 factory plan.
    from WEOS.factory.layout_options import normalize_partitions
    line_opts = line.get("options") if isinstance(line.get("options"), Mapping) else {}
    external_fixed = any(p["role"] in {"fix", "fixed"} for p in
                         normalize_partitions(line.get("partitions") or line_opts.get("partitions")))
    fabrication = None if glazing_hold or external_fixed or design.get("externalFixedModules") or design.get("mixedCasementBay") else build_casement_workshop_plan(line)
    if fabrication:
        materials = [m for m in materials if m.get("kind") != "profile"]
        materials.extend(dict(cut, kind="profile", colour=colour_raw, cutLengthM=cut.get("lengthM")) for cut in fabrication["cuts"])
        panes = fabrication["panes"]
        glass_row.update(panes=panes, qty=len(panes), pcs=len(panes),
                         widthMm=panes[0]["widthMm"] if panes else None,
                         heightMm=panes[0]["heightMm"] if panes else None,
                         sizeLabel=" + ".join(f"{p['widthMm']:g}×{p['heightMm']:g} mm" for p in panes),
                         areaSft=sum(p["widthMm"] * p["heightMm"] for p in panes) / 92903.04 if panes else None,
                         areaBasis="Workshop cut sizes" if panes else "Workshop geometry: hold",
                         glazingUnit=fabrication.get("glazingUnit"),
                         glassKgPerWindow=fabrication.get("glassKgPerWindow"))

    return {
        "c50CutPlan": fabrication,
        "stockPlanPending": bool(fabrication),
        "lineId": line.get("lineId"),
        "serial": line.get("serial"),
        "product": _product_label(line),
        "productId": pid,
        "width": line.get("width"),
        "height": line.get("height"),
        "qty": line_qty,
        "colour": colour_detail,
        "colourId": colour_raw,
        "finishFamily": finish_family or None,
        "coatingBrand": coat_brand or None,
        "location": _str(line.get("locationName") or line.get("positionName") or ""),
        "missingClip": design.get("missingClip", False),
        "materials": materials,
        "hardware": hardware,
        "glass": glass_row,
        "elevationData": elevation_data,
        "interlocks": design.get("interlocks") if isinstance(design.get("interlocks"), Mapping) else None,
        "wastageM": waste_m if waste_m > 0 else None,
        "wastagePercent": waste_pct if waste_pct > 0 else None,
        "stockStdM": stock_std,
        # Rules: purchase includes balance; expose bar nest for materials print.
        "purchasedMetres": design.get("purchasedMetres"),
        "balanceMetres": design.get("balanceMetres"),
        "balanceCost": design.get("balanceCost"),
        "nestGroups": design.get("nestGroups") if isinstance(design.get("nestGroups"), list) else None,
        "costEngine": design.get("costEngine"),
        "costIssues": (design.get("costIssues") or []) + ((design.get("glazingValidation") or {}).get("checks",[]) if glazing_hold else []),
        "separateRailCuts": design.get("separateRailCuts") or [],
        **({"gulfHeightSetup": design["gulfHeightSetup"]} if design.get("gulfHeightSetup") else {}),
        "geometryVerified": not glazing_hold and (fabrication["state"] == "sized" if fabrication else design.get("geometryVerified") is True),
        "glassWeightPerShutterKg": design.get("shutterGlassWeightKg"),
        "selectedWheel": design.get("selectedWheel"),
        "automaticGlassWheels": design.get("automaticGlassWheels"),
        "rollerLoadVerified": design.get("rollerLoadVerified"),
        "usedProfileKgPerWindow": design.get("usedProfileKgPerWindow"),
        "designCost": design.get("total") if design.get("ok") else None,
        "aluminiumCost": design.get("aluminiumCost"),
        "coatingCost": design.get("coatingCost"),
        "costBreakdown": design.get("breakdown") if isinstance(design.get("breakdown"), Mapping) else None,
    }


def _selection_conflicts(line: Mapping[str, Any], row: Mapping[str, Any]) -> list[str]:
    """Report clear disagreements; never guess the intended specification."""
    opts = line.get("options") if isinstance(line.get("options"), Mapping) else {}
    note = " ".join(_str(line.get(key)) for key in ("description", "note", "notes"))
    issues = []
    track_count = _f(line.get("trackCount") or opts.get("trackCount"))
    for note_count in sorted({_f(x) for x in re.findall(r"\b(\d+(?:\.\d+)?)\s*[- ]?tracks?\b", note, re.I)}):
        if track_count > 0 and note_count and abs(note_count - track_count) > 0.001:
            issues.append(f"Line note says {note_count:g}-track; selected design is {track_count:g}-track.")
    glass = row.get("glass") or {}
    glass_mm = _f(glass.get("thicknessMm"))
    glass_name = _str(glass.get("name"))
    if not glass_mm:
        label_size = re.search(r"^\s*(\d+(?:\.\d+)?)\s*mm\b", glass_name, re.I)
        if label_size:
            glass_mm = _f(label_size.group(1))
    # Compare only unambiguous single-glass claims, not individual layers of a DGU/laminate.
    if glass_mm and not re.search(r"\b(dgu|laminated|insulated|double)\b", glass_name, re.I):
        for mm in sorted({_f(x) for x in re.findall(
            r"\b(\d+(?:\.\d+)?)\s*mm\s+(?:(?:clear|toughened)\s+){0,2}(?:glass|toughened)\b", note, re.I
        )}):
            if abs(mm - glass_mm) > 0.01:
                issues.append(f"Line note says {mm:g} mm glass; selected glass is {glass_mm:g} mm.")
    hardware = row.get("hardware") or []
    lock_names = " ".join(_str(h.get("name")) for h in hardware if "lock / handle" in _str(h.get("name")).lower())
    specified = " ".join(_str(line.get(k) or opts.get(k)) for k in ("handleName", "locking", "lockType")) + " " + note
    if re.search(r"\bmulti[ _-]*(?:point|poitn)\b", specified, re.I) and re.search(r"\bsingle[ _-]*point\b", lock_names, re.I):
        issues.append("Specified lock is multipoint; parts list contains single-point lock. Confirm catalogue item.")
    if _str(line.get("system") or opts.get("system")).lower() == "sliding" and lock_names:
        from WEOS.factory.window_specs import sliding_fixed_indices

        raw_count = _f(line.get("glassShutters") or opts.get("glassCount") or opts.get("glassShutters"))
        if (isfinite(raw_count) and raw_count > 0 and sliding_fixed_indices(line, int(raw_count))
                and not any(h.get("source", "").endswith(".operableLock") for h in hardware)):
            issues.append("Fixed and moving shutters share the hardware tally. Verify wheels and handles for moving shutters only.")
    parts = row.get("materials") or []
    profiles = [p for p in parts if p.get("kind") == "profile" and _f(p.get("cutLengthM")) > 0]
    if not profiles and not row.get("showerWorkshop"):
        issues.append("No section cuts generated. Check that the selected series has a compatible fabrication setup.")
    if glass_name not in ("", "—", "-", "None") and not glass.get("panes") and not _f(glass.get("areaSft")):
        issues.append("Glass package selected, but no usable glass takeoff was generated.")
    part_names = " ".join(_str(p.get("name")) for p in [*parts, *hardware])
    if re.search(r"(?:SS\s*304|stainless steel).{0,30}track rail|track rail.{0,30}(?:SS\s*304|stainless steel)", note, re.I) and re.search(r"(?:track rail.{0,20}aluminium|aluminium.{0,20}track rail)", part_names, re.I):
        issues.append("Specified SS304/stainless track rail conflicts with the aluminium rail in the estimate.")
    if any("wheel" in _str(h.get("name")).casefold() for h in hardware) and not (row.get("rollerLoadVerified") if row.get("automaticGlassWheels") else row.get("geometryVerified")):
        issues.append("Verify the wheel rating per piece or set against full sash weight (glass plus aluminium) before ordering.")
    return issues


@memoize_export_catalogue_reads
def build_quote_materials_list(
    lines: Sequence[Mapping[str, Any]],
    *,
    customer: str | None = None,
    quote_date: str | None = None,
    colour: str | None = None,
    project_name: str | None = None,
    quote_id: str | None = None,
    project_id: str | None = None,
    include_elevations: bool = False,
    shower_warehouse: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Aggregate materials/hardware for all cart lines.

    Rulebook v2: quote-wide commercial nest + purchase list + allocated wastage
    are attached so the printable list matches quote costing (not isolated lines).
    """
    from WEOS.factory.line_addons import is_line_cancelled
    from WEOS.factory.line_kind import design_serial_label, is_gate_cart_line, is_pergola_cart_line
    from WEOS.factory.customer_line_view import unpriced_quote_lines

    active = [ln for ln in lines if isinstance(ln, Mapping) and not is_line_cancelled(ln)]
    # Dedicated product lists bypass window nesting, so no window profiles
    # can leak into estimates even if a saved line has a stale window series.
    generic = [(i, ln if ln.get("lineId") or ln.get("id") else {**ln, "lineId": f"L{i+1}"})
               for i, ln in enumerate(active) if not specialty_materials_world(ln) and not _ventilator_preset_config(ln)]
    quote_pack: dict[str, Any] = {}
    packed_by_index: dict[int, Mapping[str, Any]] = {}
    try:
        from WEOS.factory.design_cost import compute_quote_design_costs

        if generic:
            quote_pack = compute_quote_design_costs([ln for _, ln in generic],
                                                    persist_remnants=False, use_approved_stock=False)
            for (idx, _), item in zip(generic, quote_pack.get("lines") or []):
                if isinstance(item, Mapping):
                    packed_by_index[idx] = item
    except Exception:
        quote_pack = {}
        packed_by_index = {}

    unpriced = set(unpriced_quote_lines(active))
    rows = []
    for i, ln in enumerate(active):
        packed = packed_by_index.get(i, {})
        lid = _str(ln.get("lineId") or ln.get("id"))
        cost = packed.get("cost")
        row = materials_rows_for_line(ln, design=cost if isinstance(cost, Mapping) else None,
                                      include_elevations=include_elevations)
        row["lineId"] = row.get("lineId") or lid or packed.get("lineId") or f"L{i+1}"
        row["quantitiesAreLineTotals"] = is_pergola_cart_line(ln) or is_gate_cart_line(ln)
        row["serial"] = design_serial_label(i, ln).split(" · ", 1)[0]
        row["procurementIssues"] = row.pop("procurementWarnings", []) + _selection_conflicts(ln, row)
        if row.get("c50CutPlan"):
            row["procurementIssues"].extend(row["c50CutPlan"]["checks"])
        if row["serial"] in unpriced:
            row["procurementIssues"].append("No priced product amount on the quote. Recheck the quote before releasing this item.")
        row["location"] = _str(ln.get("locationName") or ln.get("positionName"))
        row["width"] = row.get("width") or ln.get("width")
        row["height"] = row.get("height") or ln.get("height")
        rows.append(row)
    # Overlay quote-wide Al / balance / allocated wastage onto each printable row.
    for i, packed in packed_by_index.items():
        cost = packed.get("cost")
        if not isinstance(cost, Mapping):
            continue
        rows[i]["purchasedMetres"] = cost.get("purchasedMetres")
        rows[i]["balanceMetres"] = cost.get("balanceMetres")
        rows[i]["balanceCost"] = cost.get("balanceCost")
        rows[i]["aluminiumCost"] = cost.get("aluminiumCost")
        rows[i]["coatingCost"] = cost.get("coatingCost")
        rows[i]["usedAluminiumCost"] = cost.get("usedAluminiumCost")
        rows[i]["allocatedWastageAluminium"] = cost.get("allocatedWastageAluminium")
        rows[i]["allocatedWastageCoating"] = cost.get("allocatedWastageCoating")
        rows[i]["nestGroups"] = cost.get("nestGroups") if isinstance(cost.get("nestGroups"), list) else rows[i].get("nestGroups")
        rows[i]["designCost"] = cost.get("total") if cost.get("ok") else rows[i].get("designCost")
        rows[i]["costBreakdown"] = cost.get("breakdown") if isinstance(cost.get("breakdown"), Mapping) else rows[i].get("costBreakdown")
        waste = cost.get("wastage") if isinstance(cost.get("wastage"), Mapping) else {}
        if waste.get("wastageMetres") is not None or cost.get("balanceMetres") is not None:
            rows[i]["wastageM"] = _f(waste.get("balanceMetres") or cost.get("balanceMetres") or waste.get("wastageMetres"))
            rows[i]["wastagePercent"] = waste.get("wastagePercent")
        rows[i]["quoteNestFamily"] = cost.get("quoteNestFamily")
        rows[i]["wastageShare"] = cost.get("wastageShare")
        for k in ("usedCutCostPerWindow", "stockBasisCostPerWindow", "stockBalanceCost"):
            rows[i][k] = cost.get(k)

    # Expose physical fit checks without altering the commercial costing basis.
    # Do not use commercial generic bars for exact workshop profiles. Re-nest
    # only non-workshop lines if present: avoids removing unrelated external
    # fixed modules of the same series or counting the generic casement twice.
    from WEOS.factory.c50_workshop import plan_casement_workshop_stock
    has_workshop = any(r.get("c50CutPlan") for r in rows)
    if has_workshop:
        non_workshop = [ln for i, ln in generic if not rows[i].get("c50CutPlan")]
        generic_purchase = []
        if non_workshop:
            try:
                from WEOS.factory.design_cost import compute_quote_design_costs
                generic_purchase = compute_quote_design_costs(non_workshop, persist_remnants=False,
                                                             use_approved_stock=False).get("purchaseList") or []
            except Exception:
                for row in rows:
                    if not row.get("c50CutPlan"):
                        row["stockPlanPending"] = True
                        row["procurementIssues"].append("Non-workshop stock nesting not available; verify before ordering.")
        purchase = [dict(item) for item in generic_purchase]
        purchase.extend(plan_casement_workshop_stock(rows, active))
    else:
        purchase = [dict(item) for item in quote_pack.get("purchaseList") or []]
    by_line = {_str(row.get("lineId")): row for row in rows if row.get("lineId")}
    for item in purchase:
        overlength = item.get("overlengthCuts") or []
        if not overlength:
            continue
        item["buyBlocked"] = True
        item["bars"] = None
        item["purchaseKg"] = None
        for cut in overlength:
            target = by_line.get(_str(cut.get("lineId")))
            if target is not None:
                target["procurementIssues"].append(
                    f"{item.get('sectionName')}: {cut['pieces']:g} × {cut['cutLengthMm']:g} mm "
                    f"exceeds {float(item.get('stdLengthM') or 0) * 1000:g} mm stock."
                )

    # Roll up by catalogue name
    mat_roll: dict[str, dict[str, Any]] = {}
    hw_roll: dict[str, dict[str, Any]] = {}
    glass_roll: dict[str, dict[str, Any]] = {}
    pane_roll: dict[tuple, dict[str, Any]] = {}
    for row in rows:
        lq = 1 if row.get("quantitiesAreLineTotals") else _f(row.get("qty"), 1)
        for m in row.get("materials") or []:
            key = _str(m.get("name")).lower()
            if not key:
                continue
            identity = (key, m.get("seriesId"), m.get("sectionId"), m.get("colour"), m.get("unit"), m.get("stock") if m.get("mixedScreenStock") else None)
            slot = mat_roll.setdefault(
                identity,
                {
                    "name": m["name"],
                    "seriesId": m.get("seriesId"), "sectionId": m.get("sectionId"),
                    "colour": m.get("colour"), "metres": 0.0,
                    "qty": 0.0,
                    "unit": "pcs" if m.get("kind") == "profile" else m.get("unit"),
                    "sides": set(),
                    "stock": _str(m.get("stock")),
                    "weightKg": 0.0,
                    "wastageM": 0.0,
                    "remarks": [],
                },
            )
            pcs = m.get("pcs")
            if pcs is None:
                pcs = m.get("qty") or m.get("lengthM") or 1
            quantity = m.get("areaSft") if m.get("kind") == "mesh" else pcs
            slot["qty"] = _f(slot["qty"]) + _f(quantity) * lq
            slot["metres"] += _f(m.get("cutLengthM")) * _f(pcs) * lq
            if m.get("sides"):
                slot["sides"].add(_str(m.get("sides")))
            if m.get("stock") and not slot.get("stock"):
                slot["stock"] = _str(m.get("stock"))
            if m.get("weightKg") is not None:
                slot["weightKg"] = _f(slot.get("weightKg")) + _f(m.get("weightKg")) * lq
            if m.get("wastageM") is not None:
                slot["wastageM"] = _f(slot.get("wastageM")) + _f(m.get("wastageM")) * lq
            if m.get("remarks"):
                slot["remarks"].append(str(m["remarks"]))
        for h in row.get("hardware") or []:
            key = _str(h.get("name")).lower()
            if not key:
                continue
            unit = h.get("unit") or "PC"
            slot = hw_roll.setdefault((key, unit), {"name": h["name"], "qty": 0.0, "unit": unit})
            slot["qty"] = _f(slot["qty"]) + _f(h.get("qty")) * lq
        g = row.get("glass") or {}
        gname = _str(g.get("name"))
        if g.get("glazingUnit"):
            gname = f"{gname} ({g['glazingUnit']})"
        if g.get("partitionZones"):
            for pane in g.get("panes") or []:
                name = pane["name"]
                slot = glass_roll.setdefault(name.lower(), {"name":name, "areaSft":0.0, "unit":"sft"})
                slot["areaSft"] += _f(pane.get("billAreaSqft")) * lq
                if pane.get("templateRequired"):
                    # A curved or angled blank is not a cut-ready rectangular pane.
                    continue
                w,h = _f(pane.get("widthMm")),_f(pane.get("heightMm"))
                entry = pane_roll.setdefault((name,w,h), {"name":name,"widthMm":w,"heightMm":h,
                                                              "pieces":0,"items":set()})
                entry["pieces"] += lq * _f(pane.get("qty"),1)
                entry["items"].add(row["serial"])
        elif gname and gname != "—":
            slot = glass_roll.setdefault(gname.lower(), {"name": gname, "areaSft": 0.0, "unit": "sft"})
            slot["areaSft"] = _f(slot["areaSft"]) + _f(g.get("areaSft")) * lq
            for pane in g.get("panes") or []:
                if not isinstance(pane, Mapping) or pane.get("templateRequired"):
                    continue
                w, h = _f(pane.get("widthMm")), _f(pane.get("heightMm"))
                if not w or not h:
                    continue
                size = (gname, w, h)
                entry = pane_roll.setdefault(size, {"name": gname, "widthMm": w, "heightMm": h,
                                                   "pieces": 0, "items": set()})
                entry["pieces"] += lq * _f(pane.get("qty"), 1)
                entry["items"].add(row["serial"])

    for slot in mat_roll.values():
        sides = slot.get("sides")
        if isinstance(sides, set):
            slot["sides"] = ", ".join(sorted(sides)) if sides else ""
        if not slot.get("weightKg"):
            slot["weightKg"] = None
        if not slot.get("wastageM"):
            slot["wastageM"] = None

    # Dominant colour from lines if not provided
    colours = sorted({_str(r.get("colour")) for r in rows if r.get("colour") and r.get("colour") != "—"})
    from WEOS.factory.shower_workshop import shower_purchase_plan
    return {
        "showerPurchasePlan": shower_purchase_plan(rows, shower_warehouse),
        "customer": _str(customer) or "—",
        "date": _str(quote_date) or date.today().isoformat(),
        "colour": _str(colour) or (", ".join(colours) if colours else "—"),
        "projectName": _str(project_name) or "",
        "quoteId": _str(quote_id),
        "projectId": _str(project_id),
        "lineCount": len(rows),
        "lines": rows,
        "materialsSummary": sorted(mat_roll.values(), key=lambda x: str(x["name"]).lower()),
        "hardwareSummary": sorted(hw_roll.values(), key=lambda x: str(x["name"]).lower()),
        "glassSummary": sorted(glass_roll.values(), key=lambda x: str(x["name"]).lower()),
        "glassPanes": [dict(row, items=sorted(row["items"])) for _, row in sorted(pane_roll.items())],
        "purchaseList": purchase,
        "purchaseSummary": quote_pack.get("purchaseSummary") if not has_workshop and isinstance(quote_pack.get("purchaseSummary"), Mapping) else None,
        "commercialPurchaseSummary": quote_pack.get("purchaseSummary") if has_workshop else None,
        "familyWastage": quote_pack.get("familyWastage") if isinstance(quote_pack.get("familyWastage"), Mapping) else None,
        "wastageAllocation": quote_pack.get("wastageAllocation") if isinstance(quote_pack.get("wastageAllocation"), Mapping) else None,
        "rulebook": quote_pack.get("rulebook") or "v2",
    }


def materials_list_html(pack: Mapping[str, Any]) -> str:
    """Printable HTML document."""
    esc = (
        lambda s: str(s or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )
    def _mat_bits(m: Mapping[str, Any]) -> str:
        bits: list[str] = []
        pcs = m.get("pcs")
        if pcs is None:
            pcs = m.get("qty")
        if pcs is not None and pcs != "":
            bits.append(f"{esc(pcs)} pcs")
        if m.get("kind") == "mesh" and m.get("areaSft") is not None:
            bits.append(f"{esc(m['areaSft'])} sq ft/window")
            if m.get("amount") is not None:
                bits.append(f"₹{esc(m['amount'])}/window")
        if m.get("lengthM") is not None:
            bits.append(f"{esc(round(_f(m.get('lengthM')), 3))} m cut")
        if m.get("cutLengthM") and not _f(m.get("aluminiumPerM")):
            bits.append("material rate missing")
        if m.get("sides"):
            bits.append(f"sides: {esc(m.get('sides'))}")
        if m.get("use"):
            bits.append(f"use: {esc(m.get('use'))}")
        if m.get("colour"):
            bits.append(f"colour: {esc(m.get('colour'))}")
        if m.get("finishFamily"):
            bits.append(esc(m.get("finishFamily")))
        if m.get("coatingBrand"):
            bits.append(esc(m.get("coatingBrand")))
        if m.get("stock"):
            bits.append(f"stock: {esc(m.get('stock'))}")
        if m.get("weightKg") is not None:
            bits.append(f"{esc(round(_f(m.get('weightKg')), 3))} kg")
        elif m.get("weightKgPerM") is not None:
            bits.append(f"{esc(round(_f(m.get('weightKgPerM')), 3))} kg/m")
        if m.get("wastageM") is not None:
            wp = m.get("wastagePercent")
            bits.append(
                f"wastage {esc(round(_f(m.get('wastageM')), 3))} m"
                + (f" ({esc(wp)}%)" if wp is not None else "")
            )
        return " · ".join(bits)

    def _hw_bits(h: Mapping[str, Any]) -> str:
        bits: list[str] = []
        if h.get("brand"):
            bits.append(esc(h.get("brand")))
        pcs = h.get("pcs") if h.get("pcs") is not None else h.get("qty")
        if pcs is not None and pcs != "":
            bits.append(f"{esc(pcs)} {esc(h.get('unit') or 'PC')}")
        if h.get("unitRate") is not None and _f(h.get("unitRate")) > 0:
            bits.append(f"₹{esc(round(_f(h.get('unitRate')), 1))}")
        elif _f(pcs) > 0:
            bits.append("rate missing")
        if h.get("amount") is not None and _f(h.get("amount")) > 0:
            bits.append(f"= ₹{esc(round(_f(h.get('amount')), 2))}")
        return " · ".join(bits)

    rows_html = []
    for ln in pack.get("lines") or []:
        def _id_role_bits(m: Mapping[str, Any]) -> str:
            bits: list[str] = []
            if m.get("role") or m.get("roleLabel"):
                bits.append(esc(m.get("roleLabel") or m.get("role")))
            if m.get("sectionId"):
                bits.append(esc(m.get("sectionId")))
            if m.get("seriesId"):
                bits.append(esc(m.get("seriesId")))
            return (" [" + " · ".join(bits) + "]") if bits else ""

        mats = "".join(
            f"<li><strong>{esc(m.get('name'))}</strong>{_id_role_bits(m)}"
            f"{(' — ' + _mat_bits(m)) if _mat_bits(m) else ''}"
            f"</li>"
            for m in (ln.get("materials") or [])
        ) or "<li class=muted>—</li>"
        if ln.get("missingClip"):
            mats += "<li>Selected series is missing the glazing clip for this glass.</li>"
        hws = "".join(
            f"<li><strong>{esc(h.get('name'))}</strong>"
            f"{(' — ' + _hw_bits(h)) if _hw_bits(h) else ''}</li>"
            for h in (ln.get("hardware") or [])
        ) or "<li class=muted>—</li>"
        g = ln.get("glass") or {}
        g_bits = []
        if g.get("packName") or g.get("name"):
            g_bits.append(esc(g.get("packName") or g.get("name")))
        if g.get("colour"):
            g_bits.append(f"colour {esc(g.get('colour'))}")
        if g.get("thicknessMm") is not None:
            g_bits.append(f"{esc(g.get('thicknessMm'))} mm")
        if g.get("sizeLabel"):
            g_bits.append(esc(g.get("sizeLabel")))
        if g.get("areaBasis") != "pane_after_deductions" and g.get("areaBasis"):
            g_bits.append(esc(g["areaBasis"]))
        if g.get("qty") is not None:
            g_bits.append(f"qty {esc(g.get('qty'))}")
        if g.get("areaSft") is not None:
            g_bits.append(f"{esc(g.get('areaSft'))} sft")
        if g.get("unitRate") is not None and _f(g.get("unitRate")) > 0:
            g_bits.append(f"₹{esc(round(_f(g.get('unitRate')), 1))}/sft")
        inter = ln.get("interlocks") if isinstance(ln.get("interlocks"), Mapping) else {}
        inter_note = ""
        if inter:
            inter_note = (
                f"<p class=muted style=margin:.25rem 0 0>Interlocks: slim {esc(inter.get('slim'))}"
                f" · renf {esc(inter.get('renf'))}"
                f" · mesh slim {esc(inter.get('meshSlim'))}"
                + (f" · glass reducer {esc(inter.get('glassReducerPcs'))} pcs" if _f(inter.get("glassReducerPcs")) > 0 else "")
                + f" ({esc(inter.get('rule'))})</p>"
            )
        purch_note = ""
        if ln.get("aluminiumCost") is not None or ln.get("usedAluminiumCost") is not None:
            alloc_al = ln.get("allocatedWastageAluminium")
            used_al = ln.get("usedAluminiumCost")
            purch_note = (
                f"<p class=muted style=margin:.25rem 0 0>Quote Al (v2): "
                f"used ₹{esc(round(_f(used_al if used_al is not None else ln.get('aluminiumCost')), 2))}"
                f" · allocated wastage ₹{esc(round(_f(alloc_al), 2))}"
                f" · total Al ₹{esc(round(_f(ln.get('aluminiumCost')), 2))}"
                f" · powder ₹{esc(round(_f(ln.get('coatingCost')), 2))}"
                f" · family balance {esc(round(_f(ln.get('balanceMetres')), 3))} m"
                f"</p>"
            )
            inter_note = (inter_note or "") + purch_note
        if ln.get("usedCutCostPerWindow") is not None:
            inter_note += (
                f"<p class=muted>Cost per window before profit: used cuts ₹{esc(ln['usedCutCostPerWindow'])}"
                f" · new-stock basis ₹{esc(ln.get('stockBasisCostPerWindow'))}."
                f" Stock balance for this line ₹{esc(ln.get('stockBalanceCost'))} (already included in new-stock basis)."
                + (f" · Used profile weight {esc(ln['usedProfileKgPerWindow'])} kg/window"
                   if ln.get("usedProfileKgPerWindow") is not None else "")
                + "</p>"
            )
        if ln.get("costIssues"):
            inter_note += "<p><strong>Estimate only:</strong> " + "; ".join(esc(x) for x in ln["costIssues"]) + "</p>"
        waste_note = ""
        if ln.get("wastageM") is not None:
            waste_note = (
                f" · wastage {esc(round(_f(ln.get('wastageM')), 3))} m"
                + (f" ({esc(ln.get('wastagePercent'))}%)" if ln.get("wastagePercent") is not None else "")
            )
        rows_html.append(
            f"""<section class="line">
  <h3>{esc(ln.get('serial') or '')} {esc(ln.get('product'))}
    <span class="muted">{esc(ln.get('width'))}×{esc(ln.get('height'))} mm · qty {esc(ln.get('qty'))}
    · {esc(ln.get('colour'))}{(' · ' + esc(ln.get('location'))) if ln.get('location') else ''}{waste_note}</span></h3>
  <div class="cols">
    <div><h4>Sections used</h4><ul>{mats}</ul>{inter_note}</div>
    <div><h4>Hardware</h4><ul>{hws}</ul></div>
    <div><h4>Glass</h4><p>{' · '.join(g_bits) if g_bits else '—'}</p></div>
  </div>
</section>"""
        )

    def summary_table(title: str, items: Sequence[Mapping[str, Any]], qty_key: str = "qty") -> str:
        body = "".join(
            f"<tr><td>{esc(it.get('name'))} {esc(it.get('seriesId'))} {esc(it.get('colour'))}</td>"
            f"<td class=num>{esc(round(_f(it.get(qty_key)), 3) if it.get(qty_key) is not None else '')}</td>"
            f"<td>{esc(it.get('unit'))}</td>"
            f"<td class=num>{esc(round(_f(it.get('metres')), 3)) if it.get('metres') else ''} </td>"
            f"<td>{esc(it.get('sides') or '')}</td>"
            f"<td>{esc(it.get('stock') or '')}</td>"
            f"<td class=num>{esc(round(_f(it.get('weightKg')), 3) if it.get('weightKg') is not None else '')}</td>"
            f"<td class=num>{esc(round(_f(it.get('wastageM')), 3) if it.get('wastageM') is not None else '')}</td></tr>"
            for it in items
        ) or "<tr><td colspan=8 class=muted>None</td></tr>"
        return (
            f"<h2>{esc(title)}</h2><table><thead><tr>"
            f"<th>Name</th><th>Pcs / qty</th><th>Unit</th><th>Total cut m</th><th>Sides</th>"
            f"<th>Section stock</th><th>Weight kg</th><th>Wastage m</th>"
            f"</tr></thead><tbody>{body}</tbody></table>"
        )

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"/>
<title>Materials &amp; hardware — {esc(pack.get('customer'))}</title>
<style>
  body{{font-family:Segoe UI,system-ui,sans-serif;margin:1.5rem;color:#1a1a1a;font-size:14px}}
  h1{{font-size:1.35rem;margin:0 0 .35rem}}
  h2{{font-size:1.05rem;margin:1.2rem 0 .4rem;border-bottom:1px solid #ccc;padding-bottom:.2rem}}
  h3{{font-size:.95rem;margin:.8rem 0 .35rem}}
  h4{{font-size:.8rem;margin:.2rem 0;text-transform:uppercase;letter-spacing:.04em;color:#555}}
  .meta{{color:#444;margin-bottom:1rem;line-height:1.5}}
  .muted{{color:#777;font-weight:400;font-size:.85em}}
  .cols{{display:grid;grid-template-columns:1fr 1fr 1fr;gap:1rem}}
  ul{{margin:.2rem 0 .5rem;padding-left:1.1rem}}
  table{{border-collapse:collapse;width:100%;margin-bottom:1rem}}
  th,td{{border:1px solid #ddd;padding:.35rem .5rem;text-align:left}}
  th{{background:#f4f4f4}}
  td.num{{text-align:right}}
  .line{{border:1px solid #e5e5e5;border-radius:8px;padding:.6rem .8rem;margin:.6rem 0}}
  @media print{{body{{margin:.8rem}} .noprint{{display:none}}}}
  @media(max-width:720px){{.cols{{grid-template-columns:1fr}}}}
</style></head><body>
<button class="noprint" onclick="window.print()" style="float:right;padding:.4rem .8rem;cursor:pointer">Print</button>
<h1>Materials &amp; hardware list</h1>
<div class="meta">
  <div><strong>Customer:</strong> {esc(pack.get('customer'))}</div>
  <div><strong>Date:</strong> {esc(pack.get('date'))}</div>
  <div><strong>Colour:</strong> {esc(pack.get('colour'))}</div>
  {('<div><strong>Project:</strong> ' + esc(pack.get('projectName')) + '</div>') if pack.get('projectName') else ''}
  <div class="muted">{esc(pack.get('lineCount'))} product line(s) on quote</div>
</div>
{summary_table('Materials (catalogue names)', pack.get('materialsSummary') or [])}
{summary_table('Hardware (catalogue names)', pack.get('hardwareSummary') or [])}
{summary_table('Glass', pack.get('glassSummary') or [], qty_key='areaSft')}
{_purchase_list_html(pack)}
<h2>Per product</h2>
{''.join(rows_html) or '<p class=muted>No lines on quote.</p>'}
</body></html>"""


def _purchase_list_html(pack: Mapping[str, Any]) -> str:
    """Purchase list block for printable materials (rulebook v2 §2)."""
    esc = (
        lambda s: str(s or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )
    rows = pack.get("purchaseList") or []
    if not rows:
        return ""
    body = "".join(
        f"<tr><td>{esc(it.get('sectionName') or it.get('key'))}</td>"
        f"<td>{esc(it.get('profileFamily') or '')}</td>"
        f"<td class=num>{esc(it.get('bars'))}</td>"
        f"<td class=num>{esc(it['usedKg']) if it.get('usedKg') is not None else '—'}</td>"
        f"<td class=num>{esc(it['purchaseKg']) if it.get('purchaseKg') is not None else '—'}</td>"
        f"<td class=num>{esc(it.get('stdLengthFt') if it.get('stdLengthFt') is not None else round(_f(it.get('stdLengthM')) / 0.3048, 2) if _f(it.get('stdLengthM')) else '')}</td>"
        f"<td class=num>{esc(round(_f(it.get('purchasedMetres')), 3) if it.get('purchasedMetres') is not None else '')}</td>"
        f"<td class=num>{esc(round(_f(it.get('aluminiumCost')), 2) if it.get('aluminiumCost') is not None else '')}</td>"
        f"<td class=num>{esc(round(_f(it.get('coatingCost')), 2) if it.get('coatingCost') is not None else '')}</td>"
        f"<td class=num>{esc(round(_f(it.get('balanceMetres')), 3) if it.get('balanceMetres') is not None else '')}</td></tr>"
        for it in rows if isinstance(it, Mapping)
    )
    summary = pack.get("purchaseSummary") if isinstance(pack.get("purchaseSummary"), Mapping) else {}
    foot = ""
    if summary:
        foot = (
            f"<p class=muted>Purchase summary: {esc(summary.get('bars'))} bars · "
            f"{esc(round(_f(summary.get('purchasedMetres')), 3))} m · "
            f"Al ₹{esc(round(_f(summary.get('aluminiumCost')), 2))} · "
            f"powder ₹{esc(round(_f(summary.get('coatingCost')), 2))} "
            f"(new-material quote basis; old stock not applied)</p>"
        )
    return (
        f"<h2>Purchase list (full bars)</h2>"
        f"<table><thead><tr>"
        f"<th>Section</th><th>Family</th><th>Bars</th><th>Used kg</th><th>Purchase kg</th><th>Std ft</th>"
        f"<th>Bought m</th><th>Al ₹</th><th>Powder ₹</th><th>Balance m</th>"
        f"</tr></thead><tbody>{body}</tbody></table>{foot}"
    )
