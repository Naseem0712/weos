"""Rectangular pergola takeoff. Dimensions in mm; plan is not a structural approval."""
from collections import defaultdict
from collections.abc import Mapping
from math import ceil, isfinite
from xml.sax.saxutils import escape

from WEOS.factory.structural_catalogue import amount_for_purchase, list_structural_sections, resolve_kg_per_m


def number(value, minimum=0, maximum=100000):
    try:
        value = float(value)
        return value if isfinite(value) and minimum <= value <= maximum else None
    except (ValueError, TypeError):
        return None


def calculate(line, lookup=None):
    options = line.get("options") or {}
    if not isinstance(options, Mapping):
        options = {}
    cfg = options.get("pergola") or {}
    if not isinstance(cfg, Mapping):
        cfg = {}
    w, d = (number(line.get(key), 1) for key in ("width", "height"))
    q = number(line.get("qty") or line.get("quantity") or 1, 1, 1000)
    h = number(cfg.get("postHeightMm"), 1)
    roof = cfg.get("roof")
    out = dict(width=w, depth=d, postHeight=h, roof=roof, cuts=[], covers=[], stock=[],
               errors=[], missing=[], warnings=[
                   "Takeoff only: verify spans, wind/uplift, point loads, connections and anchors with the project engineer.",
                   "Plan is unsloped. Verify drainage, slope, seals and final roof cut sizes before ordering or fabrication.",
                   "Mixed MS/aluminium requires suitable isolation and compatible fixings.",
               ], costs={}, total=None, weights={})
    errors, missing = out["errors"], out["missing"]
    if not all((w, d, h, q)) or q != int(q):
        errors.append("Enter width, projection and post cut height in mm, and a whole quantity.")
        return out
    q = int(q)
    out["qty"] = q
    if roof not in ("louvers", "glass", "polycarbonate", "open"):
        errors.append("Choose a roof covering.")
        return out
    pitch = number(cfg.get("rafterMaxPitchMm"), 1)
    clear_pitch = number(cfg.get("rafterClearGapMm"), 0) if cfg.get("rafterClearGapMm") not in (None, "") else None
    kerf = number(cfg.get("kerfMm"), 0, 50)
    if (pitch is None and clear_pitch is None) or kerf is None:
        errors.append("Enter maximum rafter centre spacing and saw kerf.")
        return out
    if lookup is None:
        lookup = {row["sectionId"]: row for row in list_structural_sections()}.get
    selections = cfg.get("sections")
    if not isinstance(selections, Mapping):
        selections = {}
    cards = {}
    by_id = {}
    sides = cfg.get("sides")
    sides = sides if isinstance(sides, Mapping) else {}
    grid = cfg.get("roofGrid")
    grid = grid if isinstance(grid, Mapping) else {}
    edge_names = ("front", "back", "left", "right")
    edge_cfg = {name: sides.get(name) if isinstance(sides.get(name), Mapping) else {} for name in edge_names}
    raw_by_role = {role: selections.get(role) for role in
                   ["post", "front", "side", "rafter"] + (["louver"] if roof == "louvers" else [])}
    for name, edge in edge_cfg.items():
        if edge.get("mode", "open") not in ("open", "wall", "louvers", "rafters"):
            errors.append(f"{name}: select open, wall, louvers or rafters.")
        if edge.get("mode") in ("louvers", "rafters"):
            raw_by_role[f"{name}_infill"] = {"id": edge.get("sectionId"), "rotate": edge.get("rotate")}
    if grid.get("crossEnabled") is True:
        raw_by_role["roof_cross"] = {"id": grid.get("crossSectionId"), "rotate": grid.get("crossRotate")}
    for role, raw in raw_by_role.items():
        sid = raw.get("id") if isinstance(raw, Mapping) else raw
        rotate = raw.get("rotate") is True if isinstance(raw, Mapping) else False
        if isinstance(sid, str) and sid not in by_id:
            by_id[sid] = lookup(sid)
        card = by_id.get(sid) if isinstance(sid, str) else None
        if not card or card.get("materialFamily") not in ("iron", "aluminium") or card.get("shape") == "sheet":
            errors.append(f"Select a valid catalogue profile for {role}.")
            continue
        a, b = (number(card.get(k), 1) for k in ("widthMm", "heightMm"))
        if b is None and card.get("shape") in ("hollow_round", "solid_round", "hollow_sq", "solid_sq"):
            b = a
        if a is None or b is None:
            errors.append(f"{role}: catalogue section is missing width/depth.")
            continue
        cards[role] = (card, b, a) if rotate else (card, a, b)
    if errors:
        return out
    _, pw, pd = cards["post"]
    _, ff, fh = cards["front"]
    _, sf, sh = cards["side"]
    _, rf, rh = cards["rafter"]
    iw, idp = w - 2 * sf, d - 2 * ff
    if min(iw, idp) <= 0 or w < 2 * pw or d < 2 * pd:
        errors.append("Selected profiles cannot fit within the entered footprint.")
        return out
    if cfg.get("rafterClearGapMm") not in (None, "") and clear_pitch is None:
        errors.append("Enter a valid non-negative rafter clear gap.")
        return out
    if clear_pitch is not None:
        pitch = clear_pitch + rf
        out["rafterRequestedClearGapMm"] = clear_pitch
        out["warnings"].append("Roof rafters are distributed evenly at or below the requested centre pitch. Clear openings at the side beams can differ from interior bays.")
    intervals = ceil(iw / pitch)
    rafters = intervals - 1
    step = iw / intervals
    if intervals > 200 or (rafters and step <= rf):
        errors.append("Rafter spacing is too tight for the profile, or exceeds 200 roof bays.")
        return out
    # Front/back beams run full width. Side beams and rafters butt between them.
    post_cfg = cfg.get("posts")
    post_cfg = post_cfg if isinstance(post_cfg, Mapping) else {}
    xc = number(post_cfg.get("xCount", 2), 2, 20)
    zc = number(post_cfg.get("zCount", 2), 2, 20)
    insets = [number(post_cfg.get(f"inset{edge}Mm", 0)) for edge in ("Left", "Right", "Front", "Back")]
    if xc is None or zc is None or int(xc) != xc or int(zc) != zc or None in insets:
        errors.append("Use whole perimeter post counts (2–20 along each axis) and non-negative edge insets.")
        return out
    left, right, front, back = insets
    pitch_x = (w - left - right - pw) / (xc - 1)
    pitch_z = (d - front - back - pd) / (zc - 1)
    if pitch_x < pw or pitch_z < pd:
        errors.append("Post footprints overlap or exceed the footprint; reduce insets or post count.")
        return out
    xs = [left + i * pitch_x for i in range(int(xc))]
    zs = [front + i * pitch_z for i in range(int(zc))]
    post_positions = [dict(xMm=round(x, 3), zMm=round(z, 3)) for i, x in enumerate(xs)
                      for j, z in enumerate(zs) if i in (0, len(xs)-1) or j in (0, len(zs)-1)]
    out["postPositions"] = post_positions
    out["postCount"] = len(post_positions)
    if any(insets):
        out["warnings"].append("Inset posts may not sit directly under perimeter beams. Verify the transfer detail, beam cantilever and support alignment.")
    runs = [("post", h, len(post_positions)), ("front", w, 2), ("side", idp, 2), ("rafter", idp, rafters)]
    out["sideWork"], out["roofCrossMembers"] = {}, []
    def fill_positions(span, face, gap):
        count = int((span + gap + 1e-8) // (face + gap))
        inset = (span - count * face - (count - 1) * gap) / 2
        return count, inset

    for edge, spec in edge_cfg.items():
        mode = spec.get("mode", "open")
        axis, foot = (xs, pw) if edge in ("front", "back") else (zs, pd)
        room = w if edge in ("front", "back") else d
        edge_data = dict(mode=mode, direction=spec.get("direction", "vertical"), spanMm=room, heightMm=h, members=[])
        out["sideWork"][edge] = edge_data
        if mode in ("open", "wall"):
            if mode == "wall":
                out["warnings"].append(f"{edge.title()} wall is a drawing reference only; wall construction is excluded.")
            continue
        role = f"{edge}_infill"
        face = cards[role][1]
        gap = number(spec.get("gapMm"))
        if gap is None or edge_data["direction"] not in ("vertical", "horizontal"):
            errors.append(f"{edge}: enter orientation and non-negative clear gap.")
            continue
        vertical = edge_data["direction"] == "vertical"
        for first, second in zip(axis, axis[1:]):
            start, span = first + foot, second - first - foot
            if span <= 0:
                errors.append(f"{edge}: posts leave no clear bay for infill.")
                break
            n, offset = fill_positions(span if vertical else h, face, gap)
            if not n or n + len(edge_data["members"]) > 300:
                errors.append(f"{edge}: profile cannot fit, or more than 300 infill pieces per side.")
                break
            length = h if vertical else span
            runs.append((role, length, n))
            for i in range(n):
                pos = offset + i * (face + gap)
                edge_data["members"].append(dict(uMm=round(start + (pos if vertical else 0), 3),
                    vMm=round(0 if vertical else pos, 3), lengthMm=round(length, 3), faceMm=face))
    if "roof_cross" in cards:
        if cards["roof_cross"][2] != rh or roof != "open":
            out["warnings"].append("Verify cross-member top-face alignment and clearance to the roof covering before fabrication.")
        gap = number(grid.get("crossGapMm"))
        face = cards["roof_cross"][1]
        if gap is None:
            errors.append("Enter a non-negative roof cross member clear gap.")
        else:
            n, offset = fill_positions(idp, face, gap)
            if not n or n * intervals > 1500:
                errors.append("Cross profile cannot fit, or roof grid exceeds 1500 cuts.")
            else:
                bays = [(sf + i*step + (rf/2 if i else 0),
                         step - (rf/2 if i else 0) - (rf/2 if i < intervals-1 else 0)) for i in range(intervals)]
                for x, length in bays:
                    runs.append(("roof_cross", length, n))
                    out["roofCrossMembers"].extend(dict(xMm=round(x, 3), zMm=round(ff + offset + j*(face+gap), 3),
                        lengthMm=round(length, 3), faceMm=face) for j in range(n))
    if errors:
        return out
    if roof == "louvers":
        lf = cards["louver"][1]
        gap = number(cfg.get("louverGapMm"))
        if gap is None or lf > idp:
            errors.append("Enter clear louver gap and select a blade that fits the roof.")
            return out
        count = int((idp + gap) // (lf + gap))
        if count > 300:
            errors.append("Louver count exceeds 300.")
            return out
        inset = (idp - count * lf - (count - 1) * gap) / 2
        runs.append(("louver", iw, count))
        out["louvers"] = [ff + inset + i * (lf + gap) for i in range(count)]
    elif roof in ("glass", "polycarbonate"):
        # One surface-mounted panel per rafter bay, spaced by a user-specified
        # perimeter setback from each bay edge, not an assumed glazing bite.
        gap = number(cfg.get("coverSetbackMm"))
        thickness = number(cfg.get("coverThicknessMm"), .01)
        if gap is None or thickness is None or min(step, idp) <= 2 * gap:
            errors.append("Enter roof thickness and a panel edge setback that leaves a positive panel size.")
            return out
        area = (step - 2 * gap) * (idp - 2 * gap) / 304.8**2
        spec = str(cfg.get("coverSpec") or "").strip()[:80]
        out["covers"] = [dict(name=roof.title(), spec=spec, widthMm=round(step - 2 * gap, 3),
                              heightMm=round(idp - 2 * gap, 3), thicknessMm=thickness,
                              pcs=intervals*q, areaSqft=area*intervals*q)]
        out["coverSetback"] = gap
    out.update(iw=iw, idp=idp, rafterPitch=step, intervals=intervals,
               profiles={k: {"face": face, "depth": depth, "name": str(card.get("pickerLabel") or card["name"])}
                         for k, (card, face, depth) in cards.items()})
    groups = defaultdict(list)
    structure_ready = True
    grouped_runs = defaultdict(int)
    for role, length, pcs in runs:
        if pcs:
            grouped_runs[(role, round(length, 3))] += pcs
    for (role, length), pcs in grouped_runs.items():
        card, face, dep = cards[role]
        sid = card["sectionId"]
        length = round(length, 3)
        weight = resolve_kg_per_m(card)
        kgm = number(weight.get("weightKgPerM"), .000001)
        if kgm is None:
            missing.append(f"{role}: profile weight per metre")
        cut = dict(role=role, memberRole=role, side=role.removesuffix("_infill") if role.endswith("_infill") else None, name=card["name"], sectionName=card["name"], catalogueName=card["name"],
                   sectionId=sid, lengthMm=length, cutLengthMm=length, pcs=pcs*q, pieces=pcs*q,
                   pcsPerUnit=pcs, lengthM=length*pcs*q/1000, faceMm=face, depthMm=dep,
                   thicknessMm=card.get("thicknessMm"), weightKg=length*pcs*q*kgm/1000 if kgm else None,
                   weightKgPerM=kgm,
                   material=card["materialFamily"], weightSource=weight.get("weightSource"), angle="90°")
        out["cuts"].append(cut)
        groups[sid].append(cut)
    for sid, rows in groups.items():
        card = by_id[sid]
        stock = number(card.get("stockLengthMm"), 1)
        if stock is None:
            stock = number(card.get("stockLengthFt"), .01)
            if stock:
                stock *= 304.8
        kgm = number(resolve_kg_per_m(card).get("weightKgPerM"), .000001)
        # First fit decreasing. Bin state stores matching profile IDs only,
        # with kerf per cut and reusable remainder shown separately.
        bars = []
        if stock is None or any(c["lengthMm"] + kerf > stock + 1e-8 for c in rows):
            missing.append(f"{card['name']}: set a stock length long enough for the cuts (including kerf)")
            structure_ready = False
            continue
        if sum(c["pcs"] for c in rows) > 5000:
            errors.append(f"{card['name']}: reduce quantity; stock plan supports 5000 cuts per profile.")
            return out
        for row in sorted(rows, key=lambda c: -c["lengthMm"]):
            length = row["lengthMm"]
            for _ in range(row["pcs"]):
                bar = next((b for b in bars if b["remainingMm"] + 1e-8 >= length + kerf), None)
                if bar is None:
                    bar = dict(remainingMm=stock, cuts=[])
                    bars.append(bar)
                bar["remainingMm"] = round(bar["remainingMm"] - length - kerf, 6)
                bar["cuts"].append(dict(role=row["role"], lengthMm=length))
        full_m = stock * len(bars) / 1000
        rate = number(card.get("purchaseRate"), 0, 1e9)
        unit = str(card.get("purchaseRateUnit") or "kg").lower()
        bill = amount_for_purchase(section={**card, "purchaseRate": rate}, used_m=full_m,
                                   used_kg=full_m * kgm if kgm else 0, bars=len(bars))
        amount = bill.get("amount") if (kgm or unit not in ("kg", "per_kg")) else None
        if amount is None:
            structure_ready = False
            missing.extend(bill.get("missing") or [f"{card['name']}: stock purchase cost"])
        out["stock"].append(dict(sectionId=sid, name=card["name"], stockLengthMm=stock,
                                 purchaseKg=full_m*kgm if kgm else None,
                                 bars=bars, barCount=len(bars), kerfMm=kerf,
                                 kerfTotalMm=sum(len(b["cuts"]) for b in bars)*kerf,
                                 offcutMm=sum(b["remainingMm"] for b in bars), purchaseRate=rate,
                                 purchaseRateUnit=unit, amount=amount))
    for family in ("iron", "aluminium"):
        rows = [c for c in out["cuts"] if c["material"] == family]
        out["weights"][family+"Kg"] = (sum(c["weightKg"] for c in rows)
                                         if all(c["weightKg"] is not None for c in rows) else None)
    metal_weights = (out["weights"]["ironKg"], out["weights"]["aluminiumKg"])
    out["weights"]["totalMetalKg"] = sum(metal_weights) if all(v is not None for v in metal_weights) else None
    out["weights"]["fullStockKg"] = (sum(group["purchaseKg"] for group in out["stock"])
        if len(out["stock"]) == len(groups) and all(group["purchaseKg"] is not None for group in out["stock"]) else None)
    if any(c["weightSource"] == "theoretical" for c in out["cuts"]):
        out["warnings"].append("Some MS weights are theoretical; verify the supplier's actual kg/m.")
    if fh != sh or rh != sh:
        out["warnings"].append("Different beam/rafter depths: align top faces and detail the underside connections.")
    out["costs"]["Metal stock"] = (sum(p["amount"] for p in out["stock"]) if structure_ready else None)
    area = w*d*q / 304.8**2
    rates = [("Labour", "labourRate", area), ("Installation", "installRate", area),
             ("Coating and fixings (per pergola)", "extrasPerUnit", q)]
    if out["covers"]:
        rates.append(("Roof covering", "coverRate", out["covers"][0]["areaSqft"]))
    for label, key, measure in rates:
        rate = number(cfg.get(key), 0, 1e9)
        out["costs"][label] = round(rate * measure, 2) if rate is not None else None
        if rate is None:
            missing.append(f"Enter {label.lower()} rate (use 0 if excluded).")
    if all(v is not None for v in out["costs"].values()) and not errors:
        out["total"] = round(sum(out["costs"].values()), 2)
    return out


def drawing(p):
    if p["errors"] or "profiles" not in p:
        return None
    w, d, h = p["width"], p["depth"], p["postHeight"]
    s = min(350/w, 220/d)
    x, y = 38, 88
    rows = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 680 940" role="img" data-model-system="pergola">',
            '<rect width="100%" height="100%" fill="white"/>']
    def label(a,b,t,size=11):
        rows.append(f'<text x="{a:g}" y="{b:g}" font-family="Arial" font-size="{size}" fill="#17212f">{escape(str(t))}</text>')
    def rect(a,b,c,e,role,dash=False):
        rows.append(f'<rect x="{a:.4f}" y="{b:.4f}" width="{c:.4f}" height="{e:.4f}" '
                    f'fill="none" stroke="#263244" stroke-width=".75" data-role="{role}"'
                    + (' stroke-dasharray="3 2"' if dash else '') + '/>')
    label(24,24,"Pergola 2D plan & side elevation",17)
    label(24,44,f"{w:g} W × {d:g} projection × {h:g} post cut (mm) · {p['roof']}")
    label(x,y-15,f"Top plan · Rafter pitch {p['rafterPitch']:.1f} mm")
    post, front, side, rafter = (p["profiles"][k] for k in ("post","front","side","rafter"))
    ff, sf, rf = (m["face"] for m in (front,side,rafter))
    for yy in (0,d-ff):
        rect(x,y+yy*s,w*s,ff*s,"beam")
    for xx in (0,w-sf):
        rect(x+xx*s,y+ff*s,sf*s,p["idp"]*s,"beam")
    for i in range(1,p["intervals"]):
        xx = sf + i*p["rafterPitch"] - rf/2
        rect(x+xx*s,y+ff*s,rf*s,p["idp"]*s,"rafter")
    for point in p["postPositions"]:
        rect(x+point["xMm"]*s,y+point["zMm"]*s,post["face"]*s,post["depth"]*s,"post",True)
    for piece in p["roofCrossMembers"]:
        rect(x+piece["xMm"]*s,y+piece["zMm"]*s,piece["lengthMm"]*s,piece["faceMm"]*s,"roof-cross")
    if p["roof"] == "louvers":
        for yy in p["louvers"]:
            rect(x+sf*s,y+yy*s,p["iw"]*s,p["profiles"]["louver"]["face"]*s,"louver")
    elif p["covers"]:
        g = p["coverSetback"]
        for i in range(p["intervals"]):
            rect(x+(sf+i*p["rafterPitch"]+g)*s,y+(ff+g)*s,(p["rafterPitch"]-2*g)*s,
                 (p["idp"]-2*g)*s,"roof-panel",True)
    counts = p.get("postCount", 0)
    label(426,102,f"Perimeter posts: {counts}")
    label(426,122,"All dimensions in mm",10)
    label(426,142,"Inset posts are dashed in plan",10)
    for i, (role, profile) in enumerate(p["profiles"].items()):
        label(38,326+i*12,f"{role.replace('_', ' ').title()}: {profile['face']:g} × {profile['depth']:g} mm · {profile['name']}",9)
    for i, edge in enumerate(("front", "back", "left", "right")):
        info = p["sideWork"][edge]
        horizontal = edge in ("front", "back")
        span, beam, face = ((w, front, post["face"]) if horizontal else (d, side, post["depth"]))
        bd = beam["depth"]
        e = min(272/span,160/(h+bd))
        ex, ey = (42 + (i%2)*330, 497 + (i//2)*211)
        label(ex,ey-13,f"{edge.title()} · {info['mode']} · {span:g} W × {h:g} H")
        rect(ex,ey,span*e,bd*e,"beam")
        pos_key, other_key = ("xMm","zMm") if horizontal else ("zMm","xMm")
        plane = (min if edge in ("front","left") else max)(pt[other_key] for pt in p["postPositions"])
        for pt in p["postPositions"]:
            if pt[other_key] == plane:
                rect(ex+pt[pos_key]*e,ey+bd*e,face*e,h*e,"post")
        if info["mode"] == "wall":
            rect(ex,ey+bd*e,span*e,h*e,"wall",True)
            label(ex+5,ey+bd*e+12,"Wall reference only",8)
        for member in info["members"]:
            vertical = info["direction"] == "vertical"
            rect(ex+member["uMm"]*e,ey+(bd+member["vMm"])*e,
                 (member["faceMm"] if vertical else member["lengthMm"])*e,
                 (member["lengthMm"] if vertical else member["faceMm"])*e,"side-infill")
    label(38,918,"Takeoff drawing only. Confirm supports, connections and roof drainage before fabrication.")
    return "".join(rows) + "</svg>"
