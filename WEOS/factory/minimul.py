"""MINIMUL uses its own section numbers and never falls back to another series' BOM."""
from __future__ import annotations

import math
from collections.abc import Mapping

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


def _valid_glass(glass, options):
    return (str(glass.get("makeup") or "single").lower() not in ("dgu", "igu", "double", "triple")
            and not (_num(glass.get("airGapMm")) or 0)
            and options["glassThicknessMinMm"] <= (_num(glass.get("overallMm") or glass.get("thicknessMm")) or 0)
            <= options["glassThicknessMaxMm"])


def compute_minimul_cost(line: Mapping, product: Mapping) -> dict:
    opts = line.get("options") or {}
    saved_layout = line.get("layout") or {}

    def pick(*keys, default=None):
        return next((src[key] for key in keys for src in (line, opts, saved_layout)
                     if src.get(key) is not None and src[key] != ""), default)

    rules = product["minimulRules"]
    limits = product["catalogue"]
    rates = rules["rates"]
    cuts = rules["cutInputs"]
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
        glass = get_glass(str(pick("glass", "glassId", default="5mm_clear_toughened")))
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
    sections = {p["sectionNo"]: p for p in get_series("minimul")["sections"]}
    roles = [("shutter_top", "topShutterSection"), ("shutter_bottom", "bottomShutterSection")]
    if meeting:
        roles.append(("meeting", "meetingSection"))
    ded_keys = ("installGapWidthMm", "installGapHeightMm", "trackHorizontalDeductionMm",
                "shutterHeightDeductionMm", "closingGapMm", "interlockOverlapMm",
                "sashHorizontalDeductionMm", "glassWidthDeductionMm", "glassHeightDeductionMm",
                "capDeductionMm", "railDeductionMm", "adapterDeductionMm")
    val = {k: _num(cuts.get(k)) for k in ded_keys}
    length_ok = all(v is not None and v >= 0 for v in val.values())
    frame_w = frame_h = runner_w = sash_w = sash_h = rail_w = adapter_w = cap_h = pane_w = pane_h = rail_member_w = None
    if length_ok:
        frame_w, frame_h = w-val["installGapWidthMm"], h-val["installGapHeightMm"]
        runner_w = frame_w-val["trackHorizontalDeductionMm"]
        sash_h = frame_h-val["shutterHeightDeductionMm"]
        sash_w = (runner_w-val["closingGapMm"] + (g//2)*val["interlockOverlapMm"])/g
        rail_member_w = sash_w-val["sashHorizontalDeductionMm"]
        pane_w, pane_h = sash_w-val["glassWidthDeductionMm"], sash_h-val["glassHeightDeductionMm"]
        cap_h, rail_w = frame_h-val["capDeductionMm"], runner_w-val["railDeductionMm"]
        adapter_w = runner_w-val["adapterDeductionMm"]
        length_ok = min(frame_w, frame_h, runner_w, sash_h, rail_member_w, pane_w, pane_h, cap_h, rail_w, adapter_w) > 0
    if not length_ok:
        issues.append("MINIMUL: enter verified opening, shutter, glass, cap and rail deductions before cutting.")
        frame_w = frame_h = runner_w = sash_w = sash_h = rail_w = adapter_w = cap_h = pane_w = pane_h = rail_member_w = None
    for _, k in roles:
        if _num(cuts.get(k)) not in sections:
            issues.append(f"MINIMUL: confirm { {'topShutterSection':'top shutter section', 'bottomShutterSection':'bottom shutter section', 'meetingSection':'centre meeting section'}[k] }.")
    stock = _num(cuts.get("stockLengthMm"))
    if not stock or stock <= 0:
        issues.append("MINIMUL: confirm supplier stock length; 12 ft on the drawing is the weight reference.")
    al_rate, coat_rate = (_num(rates.get(k)) for k in ("aluminiumPerKg", "coatingPerRft"))
    if not al_rate or al_rate <= 0:
        issues.append("MINIMUL: enter aluminium ₹/kg.")
    if coat_rate is None or coat_rate < 0:
        issues.append("MINIMUL: enter coating ₹/rft (0 if not charged).")
    profiles, cut_specs, hardware = [], [], []
    al = coating = adapters = 0.0

    def part(sec_no, use, pcs, mm):
        nonlocal al, coating, adapters
        if not pcs or sec_no not in sections:
            return
        card = sections[sec_no]
        kg_m = _num(card.get("weightKgPerM")) or 0
        metres = mm*pcs/1000 if mm else None
        used_kg = kg_m*metres if metres else None
        amount = (_num(rates.get("adapterPerRft")) or 0)*(metres or 0)/.3048 if sec_no == 3 else (al_rate or 0)*(used_kg or 0)
        coated = (coat_rate or 0)*(metres or 0)/.3048 if sec_no != 3 else 0
        if sec_no == 3: adapters += amount
        else: al += amount
        coating += coated
        profiles.append(dict(name=card["name"], catalogueName=card["name"], seriesId="minimul", sectionId=card["id"],
            use=use, role=card["role"], wMm=card["widthMm"], hMm=card["sectionDepthMm"], wallMm=card["wallThicknessMm"],
            ends="90° / 90°", pcs=pcs, qty=pcs, lengthM=mm/1000 if mm else None, metres=metres,
            weightKgPerM=kg_m, weightKg=used_kg, amount=round(amount+coated,2), aluminiumAmount=round(amount,2),
            coatingAmount=round(coated,2), aluminiumPerM=amount/metres if metres else None, colour=pick("colour", default="white"),
            stock=f"{stock:g} mm stock" if stock else "", stdLengthM=stock/1000 if stock else None))
        if mm:
            if stock and mm > stock:
                issues.append(f"MINIMUL: {card['name']} cut exceeds stock length.")
            cut_specs.extend(dict(lengthM=mm/1000, stdM=stock/1000 if stock else None, weightKgPerM=kg_m,
                key=card["id"], sectionName=card["name"], sectionId=card["id"], seriesId="minimul",
                use=use, startAngle=90, endAngle=90) for _ in range(pcs))

    part(5,"track",2,frame_h)
    part(6,"track",2,runner_w)
    part(1,"shutter_handle",g,sash_h)
    part(10,"interlock_slim",interlocks["slim"],sash_h)
    part(4,"interlock_renf",interlocks["renf"],sash_h)
    part(7,"track_cap",2,cap_h)
    part(3,"track_adapter",2,adapter_w)
    for role, key in roles:
        part(_num(cuts.get(key)),role,1 if role=="meeting" else g,sash_h if role=="meeting" else rail_member_w)

    def hw(name, qty, unit, rate_key, **details):
        rate = _num(rates.get(rate_key))
        if rate is None:
            issues.append(f"MINIMUL: confirm {name} rate.")
        hardware.append(dict(name=name, qty=qty, unit=unit, unitRate=rate, amount=round((qty or 0)*(rate or 0),2), **details))
    hw("MINIMUL bottom wheel",g*2,"PC","wheelPerPc")
    hw("MINIMUL shutter handle",g,"PC","handlePerPc")
    hw("SS304 bottom track rail",2*rail_w/304.8 if rail_w else None,"RFT","railPerRft",pieces=2,cutLengthMm=rail_w)
    hw("Track EPDM",2*(frame_w+frame_h)/1000 if frame_w else None,"RM","epdmPerM")
    hw("Shutter brush · one run all around",g*2*(sash_w+sash_h)/1000 if sash_w else None,"RM","brushPerM")
    gl_area = pane_w*pane_h*g/92903.04 if pane_w else 0
    gl_rate = _num(glass.get("rate")) or 0
    gl_unit = str(glass.get("rateUnit") or "sqft").lower()
    gamount = gl_rate * gl_area * (.09290304 if gl_unit in ("sqm", "m2") else 1)
    if not gl_rate:
        issues.append("MINIMUL: glass rate is not set.")
    if gl_unit not in ("sqft","sft","ft2","sqm","m2"):
        issues.append("MINIMUL: unsupported glass rate unit.")
    labour_rate, install_rate = window_service_rates_for_cost(line,(product["setup"]["sliding"].get("costing") or {}))
    if pick("supplyOnly"):
        install_rate = 0
    area = w*h/92903.04
    labour, install = labour_rate*area, install_rate*area
    hw_amount = sum(r["amount"] for r in hardware)
    known = al + coating + adapters + hw_amount + gamount + (labour + install if length_ok else 0)
    complete = not issues
    # Amounts already known remain visible but are never promoted to an automatic price.
    interlocks = {**interlocks, "glassReducerPcs": 0, "notes": "No unspecified glass reducer included."}
    base.update(dict(costIssues=list(dict.fromkeys(issues)), issueType="setup" if issues else None,
        costComplete=complete, blockedFinalCost=not complete, geometryVerified=complete, profiles=profiles, hardware=hardware,
        cutSpecs=cut_specs if complete else [], interlocks=interlocks,
        total=round(known*q,2) if complete else 0, unitTotal=round(known,2) if complete else 0,
        perWindowCost=round(known,2) if complete else None, materialsSubtotalKnown=round(known*q,2),
        areaSft=round(area,3), aluminiumCost=round((al+adapters)*q,2), coatingCost=round(coating*q,2),
        hardwareCost=round(hw_amount*q,2), glassCost=round(gamount*q,2), labourPerSft=labour_rate, installationPerSft=install_rate,
        labourAmount=round(labour*q,2) if length_ok else 0, installationAmount=round(install*q,2) if length_ok else 0))
    epdm,brush=hardware[-2]["amount"],hardware[-1]["amount"]
    base.update(epdmCost=round(epdm*q,2),brushCost=round(brush*q,2),
                breakdown=dict(aluminium=round(al+adapters,2),coating=round(coating,2),
                               hardware=round(hw_amount-epdm-brush,2),epdm=epdm,brush=brush,glass=round(gamount,2)))
    if complete:
        panes = [dict(widthMm=pane_w,heightMm=pane_h)]*g
        from WEOS.factory.design_cost import _window_unit_weight
        base["windowUnitWeight"] = _window_unit_weight(cut_specs,panes,glass["id"],estimated=False)
        base["glass"] = dict(panes=panes, areaSft=gl_area, unitRate=gl_rate,
                             unitWeightKg=glass_weight(glass,width_mm=pane_w,height_mm=pane_h)["weightKg"])
    return base
