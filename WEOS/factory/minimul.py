"""MINIMUL uses its own section numbers and never falls back to another series' BOM."""
from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path
from collections.abc import Mapping

from WEOS.factory.commercial_defaults import finish_family_for_colour
from WEOS.factory.glass_catalogue import get_glass, glass_weight
from WEOS.factory.product_setup import assign_sliding_interlocks, sliding_meeting_required
from WEOS.factory.section_catalogue import get_series
from WEOS.factory.window_service_rates import window_service_rates_for_cost


def _num(v):
    try:
        n = float(v)
        return n if math.isfinite(n) else None
    except (TypeError, ValueError):
        return None


@lru_cache(maxsize=1)
def _current_rate_defaults():
    source = Path(__file__).resolve().parents[1] / "products" / "minimul" / "product.json"
    return json.loads(source.read_text(encoding="utf-8"))["minimulRules"]["rates"]


def _effective_rates(recipe):
    """Add the new schedule to pre-existing workspace copies; retain saved edits."""
    defaults = _current_rate_defaults()
    stored = recipe.get("rates") or {}
    out = {key: stored[key] if key in stored else value for key, value in defaults.items()}
    # Migrate the previous stock pair (both ₹6,000) to the confirmed
    # ₹3,000/shutter schedule. Keep genuinely customized workspace packages.
    legacy_pair = _num(stored.get("hardwarePack2")) == 6000 and _num(stored.get("hardwarePack4")) == 6000
    if out.get("hardwarePack4") is None or legacy_pair:
        out["hardwarePack4"] = defaults["hardwarePack4"]
    return out


def checked_fabrication_inputs(current, patch, sections):
    """Workspace editor may update only fields defined by this product's recipe."""
    result = {
        **current,
        **{group: dict(current.get(group) or {}) for group in ("rates", "cutInputs", "partSections")},
    }
    result["rates"] = _effective_rates(current)
    known = {row["sectionNo"] for row in sections}
    for group, values in patch.items():
        if group not in ("rates", "cutInputs", "partSections") or not isinstance(values, Mapping):
            raise ValueError(f"Unknown fabrication settings group: {group}")
        for key, value in values.items():
            if key not in result[group]:
                raise ValueError(f"Unknown fabrication setting: {key}")
            n = _num(value)
            optional_blank = value is None or value == ""
            if (not optional_blank and (isinstance(value, bool) or n is None or n < 0)
                or (key.endswith("Section") and not optional_blank and n not in known)
                or (key.endswith("Ft") and not optional_blank and n <= 0)
                or (group == "partSections" and optional_blank)):
                raise ValueError(f"Invalid fabrication setting: {key}")
            result[group][key] = None if optional_blank else n
    return result


def fabrication_inputs(product, sections):
    recipe = product.get("minimulRules")
    if not isinstance(recipe, Mapping):
        return None
    return {
        "values": {"rates": _effective_rates(recipe), "cutInputs": recipe.get("cutInputs") or {},
                   "partSections": recipe.get("partSections") or {}},
        "sections": [{"number": row["sectionNo"], "die": row.get("dieNo"), "label": row["name"]} for row in sections],
    }


def drawing_interlock_cards(product, *, height, glass_count, track_count, opening):
    recipe = product["minimulRules"]["partSections"]
    sections = {p["sectionNo"]: p for p in get_series(product["sectionSeries"])["sections"]}
    assignment = assign_sliding_interlocks(glass_count=glass_count, track_count=track_count,
                                           opening=opening, opening_height_mm=height)
    cards = {}
    for kind, key in (("slim", "slimInterlockSection"), ("renf", "reinforcedInterlockSection")):
        section = sections.get(recipe[key])
        if section and assignment[kind]:
            cards[kind] = {"qty": assignment[kind], "section": {
                "wMm": section.get("widthMm"), "hMm": section.get("sectionDepthMm"),
            }}
    return cards


def _valid_glass(glass, options):
    return (str(glass.get("makeup") or "single").lower() not in ("dgu", "igu", "double", "triple")
            and not (_num(glass.get("airGapMm")) or 0)
            and options["glassThicknessMinMm"] <= (_num(glass.get("overallMm") or glass.get("thicknessMm")) or 0)
            <= options["glassThicknessMaxMm"])


def minimul_installation(product, interlocks, *, sections=None):
    part = product["minimulRules"]["partSections"]
    if sections is None:
        sections = {p["sectionNo"]: p for p in get_series(product["sectionSeries"])["sections"]}
    track = [_num((sections.get(part[k]) or {}).get("sectionDepthMm"))
             for k in ("jambTrackSection", "topTrackSection", "bottomTrackSection")]
    used = [_num((sections.get(part[k]) or {}).get("sectionDepthMm"))
            for k, count in (("slimInterlockSection", interlocks["slim"]),
                             ("reinforcedInterlockSection", interlocks["renf"])) if count]
    track_depth = max(track) if all(d and d > 0 for d in track) else None
    interlock_depth = max(used) if used and all(d and d > 0 for d in used) else None
    return dict(trackDepthMm=track_depth, interlockDepthMm=interlock_depth,
                fixingDepthMm=round(track_depth + interlock_depth, 2) if track_depth and interlock_depth else None,
                bottomTrackRecessed=True)


def compute_minimul_cost(line: Mapping, product: Mapping) -> dict:
    opts = line.get("options") or {}
    saved_layout = line.get("layout") or {}

    def pick(*keys, default=None):
        return next((src[key] for key in keys for src in (line, opts, saved_layout)
                     if src.get(key) is not None and src[key] != ""), default)

    rules = product["minimulRules"]
    limits = product["catalogue"]
    rates = _effective_rates(rules)
    cuts = rules["cutInputs"]
    section_map = rules["partSections"]
    w, h = _num(pick("width")), _num(pick("height"))
    g = _num(pick("glassShutters", "glassCount", default=2))
    q = max(_num(pick("qty", "quantity")) or 1, 1)
    track = _num(pick("trackCount", default=2))
    issues = []
    if track != limits["trackCount"] or g not in limits["glassCounts"]:
        issues.append("MINIMUL supports 2 tracks with 2 or 4 glass shutters only.")
    if not w or w <= 0 or not h or not 0 < h <= limits["maxHeightMm"]:
        issues.append("MINIMUL opening dimensions must be positive; maximum height 12 ft.")
    mesh_on, mesh_type = bool(pick("mesh")), str(pick("meshType", default=""))
    if (_num(pick("meshShutters", "meshCount")) or 0) > 0 or (mesh_on and mesh_type != "rolling"):
        issues.append("MINIMUL has no in-track mesh; select separate rolling mesh.")
    fixed = pick("fixedShutters")
    if pick("partitions") or (fixed and str(fixed).lower() not in ("none", "[]")):
        issues.append("MINIMUL dimensions here apply to the sliding module only.")
    opening = str(pick("opening", "openingType", default="center" if g == 4 else "side")).lower()
    if g == 4 and opening not in ("center", "centre", "center_opening", "centre_opening"):
        issues.append("Use centre opening for the MINIMUL 2-track / 4-glass layout.")
    if str(pick("system", default="sliding")).lower() != "sliding":
        issues.append("MINIMUL is a sliding window series.")
    try:
        glass = get_glass(str(pick("glass", "glassId", default="10mm_toughened")))
    except FileNotFoundError:
        glass = {}
    if not _valid_glass(glass, limits):
        issues.append("Select 5–13.5 mm non-DGU glass for MINIMUL.")

    base = dict(ok=True, costEngine="live", costComplete=False, blockedFinalCost=True,
                geometryVerified=False, profitAmount=0, total=0, unitTotal=0,
                perWindowCost=None, materialsSubtotalKnown=0, issueType="configuration",
                costIssues=issues, profiles=[], hardware=[], cutSpecs=[], saleUnit="sqft",
                system="sliding", profileFamily="sliding", currency="INR")
    if issues:
        return base
    g = int(g)
    interlocks = assign_sliding_interlocks(glass_count=g, opening=opening, track_count=track, opening_height_mm=h)
    meeting = sliding_meeting_required(g, track, opening)
    series_id = product["sectionSeries"]
    sections = {p["sectionNo"]: p for p in get_series(series_id)["sections"]}
    roles = [("shutter_top", "topShutterSection"), ("shutter_bottom", "bottomShutterSection")]
    if any(_num(n) not in sections for n in section_map.values()):
        issues.append("A required frame or sash profile is not assigned.")
    if meeting:
        roles.append(("meeting", "meetingSection"))
    ded_keys = ("installGapWidthMm", "installGapHeightMm", "trackHorizontalDeductionMm",
                "shutterHeightDeductionMm", "closingGapMm", "interlockOverlapMm",
                "sashHorizontalDeductionMm", "glassWidthDeductionMm", "glassHeightDeductionMm",
                "topTrackDeductionMm", "topCapDeductionMm", "topCornerDeductionMm", "railDeductionMm", "adapterDeductionMm")
    val = {k: _num(cuts.get(k)) for k in ded_keys}
    length_ok = all(v is not None and v >= 0 for v in val.values())
    frame_w = frame_h = runner_w = sash_w = sash_h = rail_w = adapter_w = cap_h = pane_w = pane_h = rail_member_w = top_w = corner_w = None
    if length_ok:
        frame_w, frame_h = w-val["installGapWidthMm"], h-val["installGapHeightMm"]
        runner_w = frame_w-val["trackHorizontalDeductionMm"]
        sash_h = frame_h-val["shutterHeightDeductionMm"]
        sash_w = (runner_w-val["closingGapMm"] + (g//2)*val["interlockOverlapMm"])/g
        rail_member_w = sash_w-val["sashHorizontalDeductionMm"]
        pane_w, pane_h = sash_w-val["glassWidthDeductionMm"], sash_h-val["glassHeightDeductionMm"]
        top_w = frame_w-val["topTrackDeductionMm"]
        cap_h, rail_w = frame_w-val["topCapDeductionMm"], runner_w-val["railDeductionMm"]
        corner_w = frame_w-val["topCornerDeductionMm"]
        adapter_w = runner_w-val["adapterDeductionMm"]
        length_ok = min(frame_w, frame_h, runner_w, sash_h, rail_member_w, pane_w, pane_h, cap_h, rail_w, adapter_w, top_w, corner_w) > 0
    if not length_ok:
        issues.append("MINIMUL: enter verified opening, shutter, glass, cap and rail deductions before cutting.")
        frame_w = frame_h = runner_w = sash_w = sash_h = rail_w = adapter_w = cap_h = pane_w = pane_h = rail_member_w = top_w = corner_w = None
    for _, k in roles:
        if _num(cuts.get(k)) not in sections:
            issues.append(f"MINIMUL: confirm { {'topShutterSection':'top shutter section', 'bottomShutterSection':'bottom shutter section', 'meetingSection':'centre meeting section'}[k] }.")
    stock_options = sorted({round(n*304.8, 3) for key in ("stockShortFt", "stockLongFt")
                            if (n := _num(cuts.get(key))) is not None and n > 0})
    if not stock_options:
        issues.append("MINIMUL: enter supplier stock lengths.")
    al_rate = _num(rates.get("aluminiumPerKg"))
    if not al_rate or al_rate <= 0:
        issues.append("MINIMUL: enter aluminium ₹/kg.")
    finish = finish_family_for_colour(pick("finishFamily", "colour", "finish", default="white"))
    coat_finish = "Texture" if finish == "texture" else "Plain"
    wood_factor = 1 + (_num(rates.get("woodUpliftPct")) or 0)/100 if finish == "wooden" else 1
    if finish == "wooden" and _num(rates.get("woodUpliftPct")) is None:
        issues.append("MINIMUL: enter the wooden coating uplift.")

    def coat_group(section_no, use):
        if use == "track":
            return "frame"
        if use == "interlock_renf":
            return "reinforced"
        if use in ("track_centre_cap", "track_corner_patti"):
            return "trim"
        if use in ("shutter_handle", "shutter_bottom", "interlock_slim"):
            return "sash"
        if use in ("shutter_top", "meeting"):
            if section_no in (section_map["handleSection"], section_map["slimInterlockSection"],
                              _num(cuts.get("bottomShutterSection"))):
                return "sash"
            if section_no == section_map["reinforcedInterlockSection"]:
                return "reinforced"
            return "topShutter" if use == "shutter_top" else "meeting"
        return None

    def approx_length(use, side):
        """Opening-based allowances are used only for an internal budget."""
        if use == "track":
            return h if side == "vertical" else w
        if use.startswith("interlock") or use in ("shutter_handle", "meeting"):
            return h
        if use in ("shutter_top", "shutter_bottom"):
            return w/g
        return w

    profiles, cut_specs, hardware = [], [], []
    al = coating = adapters = exact_materials = 0.0

    def part(sec_no, use, pcs, mm, *, side=None, linear=False):
        nonlocal al, coating, adapters, exact_materials
        if not pcs or sec_no not in sections:
            return
        card = sections[sec_no]
        kg_m = _num(card.get("weightKgPerM")) or 0
        stock = next((n for n in stock_options if mm and n >= mm - .001), None)
        stock_label = " / ".join(f"{n/304.8:g} ft" for n in stock_options)
        metres = mm*pcs/1000 if mm else None
        budget_metres = metres if metres is not None else approx_length(use, side)*pcs/1000
        used_kg = kg_m*metres if metres else None
        if not kg_m:
            issues.append(f"MINIMUL: missing weight for {card['name']}.")
        adapter_rate = _num(rates.get("adapterPerRft"))
        if linear and adapter_rate is None:
            issues.append("MINIMUL: enter the rail adapter rate.")
        amount = (adapter_rate or 0)*budget_metres/.3048 if linear else (al_rate or 0)*kg_m*budget_metres
        group = None if linear else coat_group(sec_no, use)
        coat_rate = _num(rates.get(f"{group}{coat_finish}PerRft")) if group else 0
        if coat_rate is None:
            issues.append(f"MINIMUL: enter the coating rate for {card['name']}.")
        effective_coat = (coat_rate or 0)*wood_factor
        coated = effective_coat*budget_metres/.3048
        if linear:
            adapters += amount
        else:
            al += amount
        if metres is not None:
            exact_materials += amount + coated
        coating += coated
        profiles.append(dict(name=card["name"], catalogueName=card["name"], seriesId=series_id, sectionId=card["id"],
            use=use, sides=side, role=card["role"], wMm=card["widthMm"], hMm=card["sectionDepthMm"], wallMm=card["wallThicknessMm"],
            ends="90° / 90°", pcs=pcs, qty=pcs, lengthM=mm/1000 if mm else None, metres=metres,
            weightKgPerM=kg_m, weightKg=used_kg, amount=round(amount+coated,2), aluminiumAmount=round(amount,2),
            coatingRatePerRft=round(effective_coat, 4), coatingPerM=round(effective_coat/.3048,4), budgetMetres=budget_metres if metres is None else None,
            coatingAmount=round(coated,2), aluminiumPerM=amount/budget_metres if budget_metres else None, colour=pick("colour", default="white"),
            stock=stock_label, stdLengthM=stock/1000 if stock else None))
        if mm:
            if stock_options and not stock:
                issues.append(f"MINIMUL: {card['name']} cut exceeds stock length.")
            cut_specs.extend(dict(lengthM=mm/1000, stdM=stock/1000 if stock else None, weightKgPerM=kg_m,
                key=card["id"], sectionName=card["name"], sectionId=card["id"], seriesId=series_id,
                use=use, startAngle=90, endAngle=90) for _ in range(pcs))

    part(section_map["jambTrackSection"], "track", 2, frame_h, side="vertical")
    part(section_map["topTrackSection"], "track", 1, top_w, side="top")
    part(section_map["bottomTrackSection"], "track", 1, runner_w, side="bottom")
    part(section_map["handleSection"], "shutter_handle", g, sash_h, side="vertical")
    part(section_map["slimInterlockSection"], "interlock_slim", interlocks["slim"], sash_h)
    part(section_map["reinforcedInterlockSection"], "interlock_renf", interlocks["renf"], sash_h)
    part(section_map["topCapSection"], "track_centre_cap", 1, cap_h, side="horizontal")
    part(section_map["topCornerSection"], "track_corner_patti", 1, corner_w, side="horizontal")
    part(section_map["railAdapterSection"], "track_adapter", 2, adapter_w, side="horizontal", linear=True)
    for role, key in roles:
        part(_num(cuts.get(key)),role,1 if role=="meeting" else g,sash_h if role=="meeting" else rail_member_w)

    def hw(name, qty, unit, rate_key, *, budget_qty=None, **details):
        rate = _num(rates.get(rate_key))
        if rate is None:
            issues.append(f"MINIMUL: confirm {name} rate.")
        bill_qty = qty if qty is not None else (budget_qty or 0)
        hardware.append(dict(name=name, qty=qty, budgetQty=budget_qty if qty is None else None,
                             unit=unit, unitRate=rate, amount=round(bill_qty*(rate or 0),2), **details))
    # List the parts for purchasing but charge the agreed package only once.
    for name, qty, key in (("MINIMUL bottom wheel", g*2, "wheelPerPc"),
                           ("MINIMUL shutter handle", g, "handlePerPc")):
        hardware.append(dict(name=name, qty=qty, unit="PC", unitRate=0, amount=0,
                             includedInHardwarePack=True, referenceUnitRate=_num(rates.get(key)),
                             remarks="Included in hardware pack"))
    hw(f"MINIMUL hardware pack · {g} glass shutters", 1, "SET", f"hardwarePack{g}")
    hw("SS304 bottom track rail",2*rail_w/304.8 if rail_w else None,"RFT","railPerRft",budget_qty=2*w/304.8,pieces=2,cutLengthMm=rail_w)
    hw("Track EPDM",2*(frame_w+frame_h)/1000 if frame_w else None,"RM","epdmPerM",budget_qty=2*(w+h)/1000)
    hw("Shutter brush · one run all around",g*2*(sash_w+sash_h)/1000 if sash_w else None,"RM","brushPerM",budget_qty=2*(g*h+w)/1000)
    gl_area = pane_w*pane_h*g/92903.04 if pane_w else w*h/92903.04
    gl_rate = _num(glass.get("rate")) or 0
    gl_unit = str(glass.get("rateUnit") or "sqft").lower()
    gamount = gl_rate * gl_area * (.09290304 if gl_unit in ("sqm", "m2") else 1)
    if not gl_rate:
        issues.append("MINIMUL: glass rate is not set.")
    if gl_unit not in ("sqft","sft","ft2","sqm","m2"):
        gamount = 0.0
        issues.append("MINIMUL: unsupported glass rate unit.")
    service = dict(product["setup"]["sliding"].get("costing") or {})
    if _num(rates.get("labourPerSft")) is not None:
        service["labourPerSft"] = rates["labourPerSft"]
    labour_rate, install_rate = window_service_rates_for_cost(line,service)
    if pick("supplyOnly"):
        install_rate = 0
    area = w*h/92903.04
    labour, install = labour_rate*area, install_rate*area
    hw_amount = sum(r["amount"] for r in hardware)
    material_total = al + coating + adapters + hw_amount + gamount
    known = exact_materials + sum(r["amount"] for r in hardware if r["qty"] is not None)
    if pane_w is not None:
        known += gamount
    complete = not issues
    total = material_total + labour + install
    # Amounts already known remain visible but are never promoted to an automatic price.
    interlocks = {**interlocks, "glassReducerPcs": 0, "notes": "No unspecified glass reducer included."}
    base.update(dict(costIssues=list(dict.fromkeys(issues)), issueType="setup" if issues else None,
        costComplete=complete, blockedFinalCost=not complete, geometryVerified=complete, profiles=profiles, hardware=hardware,
        cutSpecs=cut_specs if complete else [], interlocks=interlocks,
        total=round(total*q,2) if complete else 0, unitTotal=round(total,2) if complete else 0,
        perWindowCost=round(total,2) if complete else None, materialsSubtotalKnown=round(known*q,2),
        budgetEstimateTotal=None if complete else round(total*q,2),
        budgetEstimatePerWindow=None if complete else round(total,2),
        budgetBasis=None if complete else ("Uses opening allowances where cut sizes are pending. "
                                           "Unconfirmed sections/rates and optional add-ons are excluded. "
                                           "Not for quote or cutting."),
        coatingFinishFamily=finish,
        areaSft=round(area,3), aluminiumCost=round((al+adapters)*q,2), coatingCost=round(coating*q,2),
        hardwareCost=round(hw_amount*q,2), glassCost=round(gamount*q,2), labourPerSft=labour_rate, installationPerSft=install_rate,
        labourAmount=round(labour*q,2), installationAmount=round(install*q,2)))
    epdm,brush=hardware[-2]["amount"],hardware[-1]["amount"]
    base.update(epdmCost=round(epdm*q,2),brushCost=round(brush*q,2),
                breakdown=dict(aluminium=round(al+adapters,2),coating=round(coating,2),
                               hardware=round(hw_amount-epdm-brush,2),epdm=epdm,brush=brush,glass=round(gamount,2)))
    base["installationGeometry"] = minimul_installation(product, interlocks, sections=sections)
    panes = [dict(widthMm=pane_w, heightMm=pane_h)]*g if length_ok else []
    from WEOS.factory.design_cost import _window_unit_weight
    unknown_parts = [{"sectionName": role.replace("_", " ").title() + " section"}
                     for role, key in roles if _num(cuts.get(key)) not in sections]
    # When deductions aren't known, still show known-catalogue profile mass
    # using the same opening-based length allowances as the series budget.
    weight_cuts = cut_specs if length_ok else [
        dict(lengthM=p["budgetMetres"], weightKgPerM=p["weightKgPerM"], sectionName=p["name"])
        for p in profiles if p.get("budgetMetres")
    ]
    base["windowUnitWeight"] = _window_unit_weight(
        weight_cuts + unknown_parts, panes, glass["id"], estimated=not length_ok)
    if complete:
        base["glass"] = dict(panes=panes, areaSft=gl_area, unitRate=gl_rate,
                             unitWeightKg=glass_weight(glass,width_mm=pane_w,height_mm=pane_h)["weightKg"])
    return base
