"""16×45 glass-partition fabrication and commercial schedule.

Use the catalogue defaults only when a saved quote has no override. Each quote
line snapshots its effective setup so a future price change doesn't rewrite it.
"""
from __future__ import annotations

from functools import lru_cache
import json
import math
from pathlib import Path
from xml.sax.saxutils import escape

MM_PER_FT = 304.8
SQMM_PER_SQFT = MM_PER_FT ** 2


@lru_cache(maxsize=1)
def partition_catalogue():
    return json.loads((Path(__file__).resolve().parents[1] / "seed_data/glass_partition.json").read_text())


def compute_partition(cfg):
    basis = partition_catalogue()
    overrides = cfg.get("partitionSetup") or {}
    if not isinstance(overrides, dict):
        raise ValueError("Invalid glass partition setup")

    def number(raw, label, minimum=0, maximum=1e8):
        try:
            n = float(raw)
        except (TypeError, ValueError):
            raise ValueError(f"Enter {label}") from None
        if not math.isfinite(n) or not minimum <= n <= maximum:
            raise ValueError(f"Invalid {label}")
        return n

    def setting(key, default=None, **limits):
        val = overrides.get(key)
        if val is None or val == "":
            val = basis.get(key, default)
        return None if val is None else number(val, key, **limits)

    def stocks(key):
        raw = overrides.get(key)
        if not raw:
            raw = basis[key]
        if isinstance(raw, str):
            raw = raw.split(",")
        if not isinstance(raw, list) or len(raw) > 50:
            raise ValueError(f"Invalid {key}")
        return sorted(set(number(x, key, minimum=1) for x in raw))

    def ceil_stock(size, options, label):
        for stock in options:
            if stock + 1e-6 >= size:
                return stock
        raise ValueError(f"{label}: {size:g} exceeds the largest configured stock")

    key = cfg["partitionConfig"]
    kit = basis["kits"].get(key) if isinstance(key, str) else None
    if not kit:
        raise ValueError("Choose a supported glass partition configuration")
    w = number(cfg.get("widthMm"), "opening width", 1, 30000)
    h = number(cfg.get("heightMm"), "opening height", 1, 12000)
    qty = number(cfg.get("qty", 1), "quantity", 1, 10000)
    if qty != int(qty):
        raise ValueError("Quantity must be a whole number")
    qty = int(qty)
    face = setting("profileFaceMm", minimum=1)
    depth = setting("profileDepthMm", minimum=1)
    rail_face = setting("horizontalFaceMm", minimum=1)
    collar = setting("horizontalCollarMm")
    if collar >= rail_face:
        raise ValueError("The horizontal collar must be smaller than the complete horizontal profile face")
    divider_face = setting("dividerFaceMm", minimum=1)
    bite = setting("glassBiteMm")
    divider_bite = setting("dividerBiteMm")
    if bite >= min(face, rail_face) or 2 * divider_bite >= divider_face:
        raise ValueError("Glass insertion must fit inside the profile face")
    overlap = setting("overlapMm")
    movement = setting("movementGapMm")
    header = setting("topTrackMm", minimum=1)
    allowance = setting("hardwareAllowanceMm")
    moving_gap = setting("slidingBottomGapMm")
    fixed_gap = setting("fixedBottomGapMm")
    step = setting("cutStepMm", minimum=0.01, maximum=10)
    cut = lambda n: round(math.floor((n + 1e-8) / step) * step, 4)
    profile_stock = setting("profileStockMm", minimum=1)
    track_stocks = stocks("trackStockFt")
    glass_heights = stocks("glassHeightStockMm")
    glass_widths = stocks("glassWidthStockMm")

    n = kit["fixed"] + kit["sliding"]
    raw_w = ((w - movement) / 2 + overlap) / 2 if kit.get("centre") else (
        w - movement + overlap * kit["sliding"]
    ) / n
    pw = cut(raw_w)
    if pw <= 2 * face or (pw <= overlap and not kit.get("centre")):
        raise ValueError("Opening is too narrow for this panel layout")
    if 2 * pw > profile_stock:
        raise ValueError("Both horizontal cuts must fit on one configured stock length")

    finish = cfg.get("colour") or "matt_black"
    defaults = basis["finishes"].get(str(finish), {})
    vertical_rate = setting("verticalRate", defaults.get("vertical"))
    horizontal_rate = setting("horizontalRate", defaults.get("horizontal"))
    divider_rate = setting("dividerRate", defaults.get("divider"))
    track_rate = setting("trackRatePerFt")
    corner_rate = setting("cornerRate")
    divider_connector_rate = setting("dividerConnectorRate")
    kit_rate = setting("kitRate", kit["rate"])
    labour = setting("labourPerSqft")
    install = setting("installationPerSet")
    markup = setting("markupPercent", 0, maximum=10000)
    track_span = w  # each lane runs across the entire opening
    track_count = kit.get("trackCount", n)
    depth_per_lane = setting("laneDepthMm", minimum=1)
    fixing_depth = track_count * depth_per_lane
    support = basis["supportPlyLayersMm"] if key != "1+1" else []
    track_ft = ceil_stock(track_span / MM_PER_FT, track_stocks, "Track length (ft)")
    masses = {key: setting(key) for key in ("verticalStockKg", "horizontalStockKg", "dividerStockKg",
              "trackKgPerFt", "cornerConnectorKg", "hardwareKgPerSet", "glassDensityKgM3")}
    thickness = number(cfg.get("glassThicknessMm"), "glass thickness", 1, 100)
    if thickness not in basis["thicknessMm"]:
        raise ValueError("Glass thickness is not supported by this partition system")
    treatment = cfg.get("partitionGlassFinish") or "none"
    treatment_rates = basis["glassFinishRates"]
    treatment_labels = {"frosting": "Frosting", "nr": "NR", "nano_coating": "Nano coating", "extra_clear": "Extra clear"}
    glass_id = str(cfg.get("glassId") or "")
    fluted = basis["flutedRates"].get(f"{thickness:g}", {})
    fluted_colour = next((c for c in fluted if glass_id in (
        f"fluted_{thickness:g}_{c}", f"fluted_{thickness:g}mm_{c}",
        f"{thickness:g}mm_fluted_{c}", f"fluted_{thickness:g}_{c}_tuff")), None)
    if glass_id.startswith("partition_fluted_"):
        fluted_colour = glass_id.removeprefix("partition_fluted_")
        if fluted_colour not in fluted:
            raise ValueError("Fluted glass is available only in 6 mm or 8 mm")
    if treatment == "ready_nano":
        if thickness != basis["readyNanoThicknessMm"]:
            raise ValueError("Ready-made nano-coated glass requires 10 mm glass")
        glass_rate = setting("readyNanoRate")
        treatment_rate = 0
    elif treatment == "none" or treatment in treatment_rates:
        glass_rate = setting("glassRate", fluted.get(fluted_colour))
        treatment_rate = setting("glassFinishRate", treatment_rates.get(treatment, 0))
    else:
        raise ValueError("Choose a recognised glass finish")

    rows, panes, cuts, panels, missing = [], [], [], [], []
    glass_area = 0.0
    def row(key, label, count, unit, rate):
        if not count:
            return
        if rate is None:
            missing.append(label)
        rows.append(dict(key=key, label=label, qty=round(count, 4), unit=unit, rate=rate,
                         amount=None if rate is None else round(count * rate, 2)))

    def profile(label, length, count, panel, angle=90, collar_square=False):
        ends = f"{angle}° / {angle}°"
        if collar_square:
            ends += " · projecting collar square (90°)"
        cuts.append(dict(profile=label, length_mm=length, quantity=count, panel=panel,
                         angle=ends, cut_angle=angle, collarSquare=collar_square,
                         total_length_mm=round(length * count, 4)))

    if kit.get("centre"):
        roles = ["fixed", "sliding", "sliding", "fixed"]
    else:
        roles = ["fixed"] + ["sliding"] * kit["sliding"]
        if cfg.get("doorSide") == "left":
            roles.reverse()

    dividers = 0
    for i, role in enumerate(roles, 1):
        name = f"P{i}"
        gap = fixed_gap if role == "fixed" else moving_gap
        ph = cut(h - header - allowance - gap)
        gh = cut(ph - 2 * rail_face + 2 * bite)
        if gh <= 0 or ph > profile_stock:
            raise ValueError("Panel height does not fit inside the opening and configured profile stock")
        bill_h = ceil_stock(gh, glass_heights, "Glass height (mm)")
        panel = dict(label=name, role=role, type=role, widthMm=pw, heightMm=ph, bottomGapMm=gap)
        panels.append(panel)
        profile(f"Vertical profile ({face:g}×{depth:g} mm)", ph, 2, name, angle=45)
        profile("Top / bottom panel profile", pw, 2, name, angle=45, collar_square=True)

        divider = pw - 2 * face + 2 * bite > glass_widths[-1]
        if divider:
            dividers += 1
            # Divider terminates against the inside faces of the horizontal members.
            profile("Vertical glass divider", cut(ph - 2 * rail_face), 1, name)
        panel["hasDivider"] = divider
        inside = (pw - 2 * face - (divider_face if divider else 0)) / (2 if divider else 1)
        gw = cut(inside + bite + (divider_bite if divider else bite))
        if gw <= 0:
            raise ValueError("Glass width must be positive")
        bill_w = ceil_stock(gw, glass_widths, "Glass width after divider (mm)")
        pc = 2 if divider else 1
        glass_area += pc * bill_w * bill_h / SQMM_PER_SQFT
        panes.append(dict(panel=name, widthMm=gw, heightMm=gh, width_mm=gw, height_mm=gh,
                          billingWidthMm=bill_w, billingHeightMm=bill_h,
                          thicknessMm=thickness, thickness_mm=thickness, qty=pc, quantity=pc))
    profile("Top track · full width", track_span, track_count, "Opening")
    row("vertical", "Vertical profile – full stock", n * 2, "pc", vertical_rate)
    row("horizontal", "Top / bottom profile – full stock", n, "pc", horizontal_rate)
    row("divider", "Vertical divider – full stock", dividers, "pc", divider_rate)
    row("gi", "Heavy-duty GI corner connector", n * basis["cornersPerPanel"], "pc", corner_rate)
    row("divider_connector", "Divider connector", dividers * basis["connectorsPerDivider"], "pc", divider_connector_rate)
    row("sliding_kit", f"Sliding hardware kit {key}", 1, "set", kit_rate)
    row("track", "Top track – full stock", track_ft * track_count, "ft", track_rate)
    rows[-1].update(stockCount=track_count, stockLengthFt=track_ft)
    row("glass", "Glass – stock billing area", glass_area, "sqft", glass_rate)
    if treatment_rate:
        row("glass_finish", treatment_labels[treatment], glass_area, "sqft", treatment_rate)
    row("labour", "Making – stock glass area", glass_area, "sqft", labour)
    if not cfg.get("partitionSupplyOnly"):
        row("installation", "Installation", 1, "set", install)
    unit_cost = round(sum(r["amount"] or 0 for r in rows), 2)
    area = w * h / SQMM_PER_SQFT
    sale_unit = "opening" if cfg.get("saleUnit") == "opening" else "sqft"
    billing = qty * (1 if sale_unit == "opening" else area)
    manual = cfg.get("manualRatePerUnit")
    rate = None
    if manual not in (None, ""):
        rate = number(manual, "selling rate")
        selling = round(rate * billing, 2)
    elif not missing and markup:
        unit_sell = round(unit_cost * (1 + markup / 100), 2)
        rate = round(unit_sell / (1 if sale_unit == "opening" else area), 6)
        selling = round(unit_sell * qty, 2)
    else:
        selling = 0
    snapshot = dict(profileFaceMm=face, profileDepthMm=depth, horizontalFaceMm=rail_face, horizontalCollarMm=collar,
                    dividerFaceMm=divider_face, glassBiteMm=bite, dividerBiteMm=divider_bite,
                    overlapMm=overlap, movementGapMm=movement, topTrackMm=header, hardwareAllowanceMm=allowance,
                    slidingBottomGapMm=moving_gap, fixedBottomGapMm=fixed_gap, cutStepMm=step,
                    profileStockMm=profile_stock, trackStockFt=track_stocks, glassHeightStockMm=glass_heights,
                    glassWidthStockMm=glass_widths, verticalRate=vertical_rate, horizontalRate=horizontal_rate,
                    dividerRate=divider_rate, trackRatePerFt=track_rate, cornerRate=corner_rate,
                    dividerConnectorRate=divider_connector_rate, kitRate=kit_rate, labourPerSqft=labour,
                    installationPerSet=install, markupPercent=markup, trackSpanMm=track_span,
                    laneDepthMm=depth_per_lane, **masses)
    snapshot["readyNanoRate" if treatment == "ready_nano" else "glassRate"] = glass_rate
    if treatment in treatment_rates:
        snapshot["glassFinishRate"] = treatment_rate
    glass_label = f"{thickness:g} mm ready-made nano-coated glass" if treatment == "ready_nano" else (
        (f"{thickness:g} mm {fluted_colour} fluted glass" if fluted_colour else
         str(cfg.get("glassLabel") or f"{thickness:g} mm glass")[:100])
        + (f" + {treatment_labels[treatment]}" if treatment in treatment_rates else ""))
    for pane in panes:
        pane["name"] = pane["spec"] = glass_label
    # Installed weight uses cut lengths and cut glass area, not purchase slabs/bars.
    density = masses["glassDensityKgM3"]
    glass_kg = sum(g["qty"] * g["widthMm"] * g["heightMm"] for g in panes) * thickness * density / 1e9
    alu_kg = (sum(2 * p["heightMm"] * masses["verticalStockKg"]
                  + 2 * p["widthMm"] * masses["horizontalStockKg"]
                  + (cut(p["heightMm"] - 2 * rail_face) * masses["dividerStockKg"] if p["hasDivider"] else 0)
                  for p in panels) / profile_stock
              + track_span / MM_PER_FT * track_count * masses["trackKgPerFt"])
    hardware_kg = n * basis["cornersPerPanel"] * masses["cornerConnectorKg"] + masses["hardwareKgPerSet"]
    unit_weight = dict(aluminiumKg=round(alu_kg, 4), glassKg=round(glass_kg, 4),
                       hardwareKg=round(hardware_kg, 4), totalKg=round(alu_kg + glass_kg + hardware_kg, 4),
                       estimatedGeometry=True)
    ply = "+".join(map(str, support))
    fixing_note = (f"Level {ply} mm plywood backing required; no direct beam fixing. "
                   "Verify substrate and anchors for the estimated installed load before fitting."
                   if support else "Plywood backing not mandatory for 1+1; verify level substrate and anchors before fitting.")
    return dict(partitionConfig=key, partitionSetup=snapshot, shape="straight", operation="sliding",
                frameKind="profile", doorSide=cfg.get("doorSide") or "right", handle=bool(cfg.get("handle", True)),
                widthMm=w, heightMm=h, qty=qty, panelWidthMm=pw, nominalPanelWidthMm=raw_w,
                panels=panels, footprint=dict(kind="straight", frontMm=w),
                colour=finish, glassLabel=glass_label, glassThicknessMm=thickness,
                glassColour=fluted_colour or cfg.get("glassColour"), glassStockAreaSqft=round(glass_area, 5),
                areaSqft=round(area, 5), glassCuts=panes, cuts=cuts, items=rows, missingRates=missing,
                unitCost=unit_cost, costTotal=round(unit_cost * qty, 2), costComplete=not missing,
                saleUnit=sale_unit, billableQty=round(billing, 6), sellingPerUnit=rate, sellingTotal=selling,
                trackCount=track_count, fixingDepthMm=fixing_depth, fixingPlyMm=support,
                fixingNote=fixing_note, glassKg=round(glass_kg, 3), windowUnitWeight=unit_weight,
                costPerSqft=round(unit_cost / area, 2), sellingPerSqft=round(selling / (area * qty), 2) if rate is not None else None)


def partition_svg(q):
    """Legacy shower CAD style, with the calculated 16×45 telescopic leaves."""
    from WEOS.factory.shower_engine import (
        _d_handle_on_glass, _shower_dim_axis, _slide_wheel_connectors, _sliding_header_svg,
        shower_pull_geometry,
    )

    w, h = q["widthMm"], q["heightMm"]
    b = q["partitionSetup"]
    look = partition_catalogue()["drawing"]
    face, overlap = b["profileFaceMm"], b["overlapMm"]
    centre = q["partitionConfig"] == "2+2"
    track = b["trackSpanMm"]
    s = min(575 / max(w, track), 335 / h)
    W, H, tw = w*s, h*s, track*s
    x0, y0 = 42., 22.
    x1, y1 = x0+W, y0+H
    overall_w, overall_h = max(W,tw)+85, H+133
    stroke, sw = "#111", 0.85
    track_h = b["topTrackMm"]*s
    collar = b["horizontalCollarMm"]*s
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {overall_w:.2f} {overall_h:.2f}"'
           f' width="{overall_w:.2f}" height="{overall_h:.2f}" data-model-system="shower" font-family="sans-serif"'
           f' data-weos-dimension-style="cad-arrows-v1" data-elevation-box="0 0 {overall_w:.2f} {H+67:.2f}">',
           f'<title>Glass partition {escape(q["partitionConfig"])} · {w:g} × {h:g} mm</title>',
           '<defs><marker id="shArrow" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">'
           '<path d="M0,0 L6,3 L0,6 Z" fill="#0b3d7a"/></marker></defs>']
    # Cover seam is the same graphical proportion as the legacy shower, not a
    # second length deduction from the measured header thickness.
    header = []
    _sliding_header_svg(header, x0, y0, tw, track_h*.72, track_h*.28, stroke, sw)
    roles = q["panels"]
    fixed = [j for j, leaf in enumerate(roles) if leaf["role"] == "fixed"]
    positions = []
    for i, p in enumerate(roles):
        pw, ph = p["widthMm"]*s, p["heightMm"]*s
        x = x0 + i*(pw-overlap*s)
        if centre and i >= 2:
            x += (overlap+b["movementGapMm"])*s
        moving = p["role"] != "fixed"
        stop = min(fixed, key=lambda j: abs(i-j))
        bank_order = abs(i-stop)
        lift_mm = bank_order * look["overlapStepMm"]
        yy = y1-p["bottomGapMm"]*s
        # Only the illustrated top is raised to expose each lap. Actual
        # bottom clearances, panel sizes, and factory cuts are untouched.
        y = yy-ph-lift_mm*s
        toward_left = stop < i
        lead = (i in (1,2)) if centre else (i == (0 if q["doorSide"] == "left" else len(roles)-1))
        positions.append((moving, bank_order, i, x, y, pw, yy, lead, p, toward_left, lift_mm))

    fittings = []
    for moving, _, i, x, y, pw, yy, lead, p, toward_left, lift_mm in sorted(positions):
        xx, ph = x+pw, yy-y
        tf, rf = face*s, b["horizontalFaceMm"]*s
        sa, sb = y+collar, yy-collar
        gx, gr, gt, gb = x+tf, xx-tf, y+rf, yy-rf
        m = min(tf, rf-collar)
        fill = "#e9f5fb" if moving else "#f3f8fb"
        out.append(f'<g aria-label="{escape(p["label"])}" data-partition-panel="{i+1}"'
                   f' data-role="{p["role"]}" data-overlap-step-mm="{lift_mm:g}" data-floor-gap-mm="{p["bottomGapMm"]:g}">'
                   f'<rect x="{x:.2f}" y="{sa:.2f}" width="{pw:.2f}" height="{sb-sa:.2f}" fill="#f2f2f3" stroke="{stroke}" stroke-width="{sw}"/>'
                   f'<rect x="{gx:.2f}" y="{gt:.2f}" width="{gr-gx:.2f}" height="{gb-gt:.2f}" fill="{fill}" stroke="{stroke}" stroke-width=".65"/>')
        if collar:
            for cy in (y,sb):
                out.append(f'<rect x="{gx:.2f}" y="{cy:.2f}" width="{gr-gx:.2f}" height="{collar:.2f}"'
                           ' fill="#ececef" stroke="#111" stroke-width=".58" data-collar-angle="90"/>')
        for a,bx,d,e in ((x,sa,x+m,sa+m),(xx,sa,xx-m,sa+m),(x,sb,x+m,sb-m),(xx,sb,xx-m,sb-m)):
            out.append(f'<path d="M{a:.2f},{bx:.2f}L{d:.2f},{e:.2f}"'
                       ' fill="none" stroke="#111" stroke-width=".65" data-miter="45"/>')
        if p["hasDivider"]:
            d = b["dividerFaceMm"]*s
            out.append(f'<rect x="{x+(pw-d)/2:.2f}" y="{gt:.2f}" width="{d:.2f}" height="{gb-gt:.2f}" fill="#f2f2f3" stroke="#111" stroke-width=".65"/>')
        if moving:
            fittings.append(f'<g data-top-hardware="1" aria-label="Two top rollers connected to the track">')
            if pw >= 12:
                inset = min(max(pw*.20,14),pw*.34)
                for hanger_x in (x+inset, xx-inset):
                    fittings.append(f'<path d="M{hanger_x:.2f},{y0+track_h:.2f}V{sa:.2f}"'
                                    ' fill="none" stroke="#111" stroke-width=".85" data-hanger="1"/>')
                _slide_wheel_connectors(fittings, x, pw, y0+track_h, stroke, .65)
            else:
                for hanger_x in (x+pw*.30, x+pw*.70):
                    fittings.append(f'<path d="M{hanger_x:.2f},{y0+track_h:.2f}V{sa:.2f}"'
                                    ' fill="none" stroke="#111" stroke-width=".65" data-hanger="1"/>'
                                    f'<circle cx="{hanger_x:.2f}" cy="{y0+track_h:.2f}" r="{min(1.35,pw*.12):.2f}"'
                                    ' fill="#fff" stroke="#111" stroke-width=".6" data-roller="1"/>')
            fittings.append("</g>")
        else:
            for side, fx in (("left", x+tf*.72), ("right", xx-tf*.72)):
                fittings.append(f'<path d="M{fx:.2f},{y0+track_h:.2f}V{sa:.2f}" fill="none" stroke="#111"'
                                f' stroke-width=".95" data-fixed-top-connector="{side}"/>')
            # Slim floor-to-glass brackets are shown only on each fixed leaf.
            # With no set gap, the bracket remains a small mark at the floor.
            for side, fx, sign in (("left", x+tf*.72, 1), ("right", xx-tf*.72, -1)):
                foot = min(5, pw*.10)*sign
                fy = max(y1-9, min(yy-2, y1-2))
                fittings.append(f'<path d="M{fx:.2f},{fy:.2f} V{y1:.2f} h{foot:.2f}"'
                                f' fill="none" stroke="#111" stroke-width=".95" stroke-linejoin="round"'
                                f' data-floor-connector="{side}"/>')
        if moving:
            # All sliding leaves travel toward their own fixed end.
            arrow_y = min(gb,max(gt,y1-H*.34))
            ax = x+pw*(.22 if toward_left else .78)
            start = x+pw*(.78 if toward_left else .22)
            tail = ax+(1 if toward_left else -1)*min(4, pw*.1)
            out.append(f'<line x1="{start:.2f}" x2="{ax:.2f}" y1="{arrow_y:.2f}" y2="{arrow_y:.2f}"'
                       f' stroke="#0b3d7a" stroke-width=".9" data-arrow="1"'
                       f' data-arrow-dir="{"left" if toward_left else "right"}"/>'
                       f'<path d="M{ax:.2f},{arrow_y:.2f} L{tail:.2f},{arrow_y-1.65:.2f}'
                       f' L{tail:.2f},{arrow_y+1.65:.2f} Z" fill="#0b3d7a"/>')
        if moving and lead and q["handle"]:
            side = "right" if toward_left else "left"
            handle_h, handle_w = look["pullHeightMm"]*s, look["pullWidthMm"]*s
            cy = y1-look["pullCentreFromFloorMm"]*s
            if gr-gx >= handle_w and gt <= cy-handle_h/2 and cy+handle_h/2 <= gb:
                # Reuse the classic D silhouette, scaled from its true bounding
                # box to exactly the requested width and height on elevation.
                d = shower_pull_geometry(0, 0, 200, 1000, side=side)
                xmin = min(d["anchorX"]-d["mountR"],d["barX"]-d["grip"]/2)
                xmax = max(d["anchorX"]+d["mountR"],d["barX"]+d["grip"]/2)
                left = gr-handle_w if side=="right" else gx
                sx, sy = handle_w/(xmax-xmin), handle_h/d["barH"]
                out.append(f'<g data-d-handle-size-mm="{look["pullWidthMm"]:g}×{look["pullHeightMm"]:g}"'
                           f' data-handle-from-floor-mm="{look["pullCentreFromFloorMm"]:g}"'
                           f' transform="translate({left:.3f} {cy:.3f}) scale({sx:.6f} {sy:.6f}) translate({-xmin:.3f} 0)">')
                _d_handle_on_glass(out,0,0,200,1000,side=side,stroke_width=.68/min(sx,sy))
                out.append("</g>")
        out.append(f'<text x="{x+pw/2:.2f}" y="{y+ph*.78:.2f}" fill="#334155" text-anchor="middle" font-size="8">'
                   f'{"SLIDE" if moving else "FIX"}</text></g>')

    out.extend(header)
    out.extend(fittings)
    dy = y1+15
    _shower_dim_axis(out,x0,dy,x1,dy)
    _shower_dim_axis(out,x0-15,y0,x0-15,y1)
    out.append(f'<text x="{x0+W/2:.2f}" y="{dy+14:.2f}" text-anchor="middle" font-size="10">{w:g} mm</text>'
               f'<text x="{x0-22:.2f}" y="{y0+H/2:.2f}" transform="rotate(-90 {x0-22:.2f} {y0+H/2:.2f})"'
               f' text-anchor="middle" font-size="10">{h:g} mm</text>')
    plan_y = dy+32
    out.append(f'<g data-partition-plan="1"><text x="{x0:.2f}" y="{plan_y:.2f}" fill="#334155" font-size="8">PLAN · {escape(q["partitionConfig"])} · {q["trackCount"]} tracks · Fixing depth {q["fixingDepthMm"]:g} mm</text>')
    # Offset lanes diagrammatically to make the overlapping leaves legible.
    for lane in range(q["trackCount"]):
        tick = plan_y + 9 + lane*4
        out.append(f'<path d="M{x0:.2f},{tick:.2f}h{tw:.2f}" stroke="#94a3b8" stroke-width=".55"'
                   f' data-plan-track="{lane + 1}"/>')
    for moving, bank, i, x, _, pw, _, _, _, _, _ in positions:
        lane = bank
        tick = plan_y + 8 + lane*4
        out.append(f'<rect x="{x:.2f}" y="{tick:.2f}" width="{pw:.2f}" height="2.25"'
                   f' stroke="#405260" stroke-width=".5" fill="{"#dbeefb" if moving else "#f3f8fb"}"/>')
    out.append(f'<text x="{x0:.2f}" y="{plan_y+37:.2f}" fill="#334155" font-size="8">'
               f'Panel width: {q["panelWidthMm"]:g} mm each</text>')
    return "".join(out)+"</g></svg>"
