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
    track_span = setting("trackSpanMm", w, minimum=1)
    track_ft = ceil_stock(track_span / MM_PER_FT, track_stocks, "Track length (ft)")
    thickness = number(cfg.get("glassThicknessMm"), "glass thickness", 1, 100)
    if thickness not in basis["thicknessMm"]:
        raise ValueError("Glass thickness is not supported by this partition system")
    treatment = cfg.get("partitionGlassFinish") or "none"
    treatment_rates = basis["glassFinishRates"]
    if treatment == "ready_nano":
        if thickness != basis["readyNanoThicknessMm"]:
            raise ValueError("Ready-made nano-coated glass requires 10 mm glass")
        glass_rate = setting("readyNanoRate")
        treatment_rate = 0
    elif treatment == "none" or treatment in treatment_rates:
        glass_rate = setting("glassRate")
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
    profile("Top sliding track", track_span, 1, "Opening")
    row("vertical", "Vertical profile – full stock", n * 2, "pc", vertical_rate)
    row("horizontal", "Top / bottom profile – full stock", n, "pc", horizontal_rate)
    row("divider", "Vertical divider – full stock", dividers, "pc", divider_rate)
    row("gi", "Heavy-duty GI corner connector", n * basis["cornersPerPanel"], "pc", corner_rate)
    row("divider_connector", "Divider connector", dividers * basis["connectorsPerDivider"], "pc", divider_connector_rate)
    row("sliding_kit", f"Sliding hardware kit {key}", 1, "set", kit_rate)
    row("track", "Top sliding track – full stock", track_ft, "ft", track_rate)
    row("glass", "Glass – stock billing area", glass_area, "sqft", glass_rate)
    if treatment_rate:
        row("glass_finish", {"frosting":"Frosting","nr":"NR","nano_coating":"Nano coating"}[treatment], glass_area, "sqft", treatment_rate)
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
                    installationPerSet=install, markupPercent=markup, trackSpanMm=track_span)
    snapshot["readyNanoRate" if treatment == "ready_nano" else "glassRate"] = glass_rate
    if treatment in treatment_rates:
        snapshot["glassFinishRate"] = treatment_rate
    glass_label = f"{thickness:g} mm ready-made nano-coated glass" if treatment == "ready_nano" else (
        str(cfg.get("glassLabel") or f"{thickness:g} mm glass")[:100]
        + (f" + { {'frosting':'frosting','nr':'NR','nano_coating':'nano coating'}[treatment]}" if treatment in treatment_rates else ""))
    for pane in panes:
        pane["name"] = pane["spec"] = glass_label
    return dict(partitionConfig=key, partitionSetup=snapshot, shape="straight", operation="sliding",
                frameKind="profile", doorSide=cfg.get("doorSide") or "right", handle=bool(cfg.get("handle", True)),
                widthMm=w, heightMm=h, qty=qty, panelWidthMm=pw, nominalPanelWidthMm=raw_w,
                panels=panels, footprint=dict(kind="straight", frontMm=w),
                colour=finish, glassLabel=glass_label, glassThicknessMm=thickness,
                glassColour=cfg.get("glassColour"), glassStockAreaSqft=round(glass_area, 5),
                areaSqft=round(area, 5), glassCuts=panes, cuts=cuts, items=rows, missingRates=missing,
                unitCost=unit_cost, costTotal=round(unit_cost * qty, 2), costComplete=not missing,
                saleUnit=sale_unit, billableQty=round(billing, 6), sellingPerUnit=rate, sellingTotal=selling,
                glassKg=round(sum(g["qty"] * g["widthMm"] * g["heightMm"] for g in panes) * thickness * 2.5e-6, 3))


def partition_svg(q):
    """Legacy shower CAD style, with the calculated 16×45 telescopic leaves."""
    from WEOS.factory.shower_engine import (
        _d_handle_on_glass, _open_arrow, _shower_dim_axis, _slide_wheel_connectors, _sliding_header_svg,
    )

    w, h = q["widthMm"], q["heightMm"]
    b = q["partitionSetup"]
    face, overlap = b["profileFaceMm"], b["overlapMm"]
    centre = q["partitionConfig"] == "2+2"
    track = b["trackSpanMm"]
    s = min(575 / max(w, track), 335 / h)
    W, H, tw = w*s, h*s, track*s
    x0, y0 = 42., 22.
    x1, y1 = x0+W, y0+H
    overall_w, overall_h = max(W,tw)+85, H+108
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
    _sliding_header_svg(out, x0, y0, tw, track_h*.72, track_h*.28, stroke, sw)
    roles = q["panels"]
    positions = []
    for i, p in enumerate(roles):
        pw, ph = p["widthMm"]*s, p["heightMm"]*s
        x = x0 + i*(pw-overlap*s)
        if centre and i >= 2:
            x += (overlap+b["movementGapMm"])*s
        y = y1-p["bottomGapMm"]*s-ph
        moving = p["role"] != "fixed"
        # Paint fixed leaves behind; within each sliding bank, paint the lead
        # leaf last so the stile/joint behind its overlap doesn't show through.
        lead = (i in (1,2)) if centre else (i == (0 if q["doorSide"] == "left" else len(roles)-1))
        order = (i if not centre else (i if i < 2 else len(roles)-1-i))
        if not centre and q["doorSide"] == "left":
            order = len(roles)-1-i
        positions.append((moving, order, i, x, y, pw, ph, lead, p))

    fittings = []
    for moving, _, i, x, y, pw, ph, lead, p in sorted(positions):
        xx, yy = x+pw, y+ph
        tf, rf = face*s, b["horizontalFaceMm"]*s
        sa, sb = y+collar, yy-collar
        gx, gr, gt, gb = x+tf, xx-tf, y+rf, yy-rf
        m = min(tf, rf-collar)
        fill = "#e9f5fb" if moving else "#f3f8fb"
        out.append(f'<g aria-label="{escape(p["label"])}" data-partition-panel="{i+1}">'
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
            # Slim floor-to-glass brackets are shown only on each fixed leaf.
            # With no set gap, the bracket remains a small mark at the floor.
            for side, fx, sign in (("left", x+tf*.72, 1), ("right", xx-tf*.72, -1)):
                foot = min(5, pw*.10)*sign
                fy = max(y1-9, min(yy-2, y1-2))
                fittings.append(f'<path d="M{fx:.2f},{fy:.2f} V{y1:.2f} h{foot:.2f}"'
                                f' fill="none" stroke="#111" stroke-width=".95" stroke-linejoin="round"'
                                f' data-floor-connector="{side}"/>')
        if moving and lead and q["handle"]:
            side = ("right" if i == 1 else "left") if centre else q["doorSide"]
            _d_handle_on_glass(out, gr if side=="right" else gx, y+ph*.54, min(ph*.14,26), pw, side=side)
            _open_arrow(out, x+pw*.25, x+pw*.75, y+ph*.68, toward_left=side=="right")
        out.append(f'<text x="{x+pw/2:.2f}" y="{y+ph*.78:.2f}" fill="#334155" text-anchor="middle" font-size="8">'
                   f'{"SLIDE" if moving else "FIX"}</text></g>')

    out.extend(fittings)
    dy = y1+15
    _shower_dim_axis(out,x0,dy,x1,dy)
    _shower_dim_axis(out,x0-15,y0,x0-15,y1)
    out.append(f'<text x="{x0+W/2:.2f}" y="{dy+14:.2f}" text-anchor="middle" font-size="10">{w:g} mm</text>'
               f'<text x="{x0-22:.2f}" y="{y0+H/2:.2f}" transform="rotate(-90 {x0-22:.2f} {y0+H/2:.2f})"'
               f' text-anchor="middle" font-size="10">{h:g} mm</text>')
    plan_y = dy+32
    out.append(f'<g data-partition-plan="1"><text x="{x0:.2f}" y="{plan_y:.2f}" fill="#334155" font-size="8">PLAN · {escape(q["partitionConfig"])}</text>')
    # Offset lanes diagrammatically to make the overlapping leaves legible.
    for moving, bank, i, x, _, pw, _, _, _ in positions:
        lane = (bank+1) if moving else 0
        tick = plan_y + 8 + lane*2.7
        out.append(f'<rect x="{x:.2f}" y="{tick:.2f}" width="{pw:.2f}" height="2.25"'
                   f' stroke="#405260" stroke-width=".5" fill="{"#dbeefb" if moving else "#f3f8fb"}"/>')
    return "".join(out)+"</g></svg>"
