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


def _perimeter_posts(cfg, w, d, pw, pd):
    """Perimeter coordinates from outer edges to post outside faces."""
    post_cfg = cfg.get("posts")
    post_cfg = post_cfg if isinstance(post_cfg, Mapping) else {}
    xc = number(post_cfg.get("xCount", 2), 2, 20)
    zc = number(post_cfg.get("zCount", 2), 2, 20)
    insets = [number(post_cfg.get(f"inset{edge}Mm", 0)) for edge in ("Left", "Right", "Front", "Back")]
    pair = [post_cfg.get("centerSpanWidthMm"), post_cfg.get("centerSpanDepthMm")]
    if post_cfg.get("useCenterSpans") is True or any(v not in (None, "") for v in pair):
        cx, cz = (number(value, 1) for value in pair)
        if cx is None or cz is None:
            raise ValueError("Enter both overall post-centre spans or clear both to use face insets.")
        dx, dz = (w - cx - pw) / 2, (d - cz - pd) / 2
        if min(dx,dz) < -1e-8:
            raise ValueError("Post-centre spans plus the selected post faces exceed the roof footprint.")
        insets = [max(0,value) for value in (dx,dx,dz,dz)]
    if xc is None or zc is None or int(xc) != xc or int(zc) != zc or None in insets:
        raise ValueError("Use whole perimeter post counts (2–20 along each axis) and non-negative edge insets.")
    left, right, front, back = insets
    pitch_x = (w - left - right - pw) / (xc - 1)
    pitch_z = (d - front - back - pd) / (zc - 1)
    if pitch_x < pw or pitch_z < pd:
        raise ValueError("Post footprints overlap or exceed the footprint; reduce insets or post count.")
    xs = [left + i * pitch_x for i in range(int(xc))]
    zs = [front + i * pitch_z for i in range(int(zc))]
    post_positions = [dict(xMm=round(x, 3), zMm=round(z, 3)) for i, x in enumerate(xs)
                      for j, z in enumerate(zs) if i in (0, len(xs)-1) or j in (0, len(zs)-1)]
    return xs, zs, post_positions, insets


def _measure_post_frame(xs, zs, insets, pw, pd):
    """Roof offsets to outside column faces; post centres and clear openings are distinct."""
    def chain(points, face):
        centres = [round(pos + face/2, 3) for pos in points]
        return {
            "outsideMm": round(points[-1] - points[0] + face, 3),
            "overallClearMm": round(points[-1] - points[0] - face, 3),
            "centerSpanMm": round(points[-1] - points[0], 3),
            "centresMm": centres,
            "bayCentresMm": [round(b-a, 3) for a,b in zip(centres, centres[1:])],
            "clearBaysMm": [round(b-a-face, 3) for a,b in zip(centres, centres[1:])],
        }
    return dict(width=chain(xs, pw), depth=chain(zs, pd),
                insetsMm=dict(zip(("left","right","front","back"), insets)))


def _add_allowances(cfg, out, q):
    """Optional job allowances use only the entered scope, counts and rates."""
    floor = cfg.get("floor")
    if isinstance(floor, Mapping) and floor.get("enabled") is True:
        scope = floor.get("scope")
        if scope == "footprint":
            w,d = out["width"],out["depth"]
        elif scope == "post_frame":
            frame = out["postFrame"]
            w,d = frame["width"]["outsideMm"],frame["depth"]["outsideMm"]
        elif scope == "custom":
            w,d = (number(floor.get(k), 1) for k in ("widthMm","depthMm"))
        else:
            w,d = None,None
        floor_area = w*d*q/304.8**2 if w and d else None
        rate = number(floor.get("ratePerSqft"), 0, 1e9)
        spec = str(floor.get("spec") or "").strip()[:120]
        if floor_area is None:
            out["missing"].append("Select a floor scope and enter both dimensions for a custom floor.")
        if rate is None:
            out["missing"].append("Enter a floor rate per sq ft (use 0 if excluded).")
        name = "Floor covering"
        amount = round(floor_area*rate,2) if floor_area is not None and rate is not None else None
        out["floor"] = dict(scope=scope, spec=spec, widthMm=w, depthMm=d, areaSqft=floor_area,
                            qty=q, ratePerSqft=rate, amount=amount)
        out["costs"][name] = amount
        out["warnings"].append("Floor allowance is area-based only. Foundations, slab thickness and floor fixing details are not inferred.")

    fixings = cfg.get("fixings")
    if isinstance(fixings, Mapping) and fixings.get("enabled") is True:
        bases = number(fixings.get("basesPerPost"), 0, 100)
        anchors = number(fixings.get("anchorsPerBase"), 0, 100)
        base_qty = int(bases)*out["postCount"]*q if bases is not None and int(bases) == bases else None
        anchor_qty = (0 if base_qty == 0 else int(anchors)*base_qty
                      if base_qty is not None and anchors is not None and int(anchors) == anchors else None)
        if base_qty is None or anchor_qty is None:
            out["missing"].append("Enter whole base and anchor counts (per post and per base).")
        out["fixings"] = []
        for name, qty, spec_key, rate_key in (
            ("Post base fixings", base_qty, "baseSpec", "baseRate"),
            ("Base anchors", anchor_qty, "anchorSpec", "anchorRate"),
        ):
            rate = number(fixings.get(rate_key), 0, 1e9)
            spec = str(fixings.get(spec_key) or "").strip()[:120]
            if qty and rate is None:
                out["missing"].append(f"Enter a rate per piece for {name.lower()} (use 0 if excluded).")
            amount = 0 if qty == 0 else round(qty*rate,2) if qty is not None and rate is not None else None
            out["fixings"].append(dict(name=name, spec=spec, qty=qty, unit="pc", rate=rate, amount=amount))
            out["costs"][name] = amount
        out["warnings"].append("Fixing counts and rates are user-entered allowances, not anchor selection or approval.")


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
    out = dict(width=w, depth=d, postHeight=h, roof=roof, powderCoatId=line.get("colour"), cuts=[], covers=[], stock=[],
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
    out["draft"] = True
    if roof not in ("louvers", "glass", "polycarbonate", "open"):
        errors.append("Choose a roof covering.")
    primary_mode = cfg.get("rafterLayoutMode", "spacing")
    direction = cfg.get("rafterDirection", "depth")
    secondary_mode = cfg.get("roofGridLayoutMode", "spacing")
    if primary_mode not in ("spacing", "count") or secondary_mode not in ("spacing", "count"):
        errors.append("Choose spacing or count for each roof direction.")
    if direction not in ("depth", "width"):
        errors.append("Choose width or depth as the primary rafter direction.")
    count_primary = number(cfg.get("rafterCount"), 0, 199) if primary_mode == "count" else None
    pitch = number(cfg.get("rafterSpacingMm", cfg.get("rafterMaxPitchMm")), 1)
    clear_pitch = number(cfg.get("rafterClearGapMm"), 0) if "rafterSpacingMm" not in cfg and cfg.get("rafterClearGapMm") not in (None, "") else None
    kerf = number(cfg.get("kerfMm"), 0, 50)
    if primary_mode == "count":
        if count_primary is None or count_primary != int(count_primary):
            errors.append("Enter a whole interior rafter count from 0 to 199.")
    elif pitch is None and clear_pitch is None:
        errors.append("Enter maximum rafter centre spacing.")
    if kerf is None:
        errors.append("Enter saw kerf before calculating the cut list.")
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
    if count_primary == 0:
        raw_by_role.pop("rafter")
    count_cross = number(cfg.get("roofGridCount"), 0, 199) if secondary_mode == "count" else None
    if grid.get("crossEnabled") is True and count_cross != 0:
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
    def dimensions():
        return {k: {"face": face, "depth": depth, "name": str(card.get("pickerLabel") or card["name"])}
                for k, (card, face, depth) in cards.items()}

    out["draftProfiles"] = dimensions()
    out["draftSideModes"] = {edge: spec.get("mode", "open") for edge, spec in edge_cfg.items()}
    if "post" in cards:
        try:
            xs, zs, post_positions, insets = _perimeter_posts(cfg, w, d, *cards["post"][1:])
        except ValueError as exc:
            errors.append(str(exc))
        else:
            out["postPositions"] = post_positions
            out["postCount"] = len(post_positions)
            out["postFrame"] = _measure_post_frame(xs, zs, insets, *cards["post"][1:])
    if errors:
        return out
    out["draft"] = False
    _, pw, pd = cards["post"]
    _, ff, fh = cards["front"]
    _, sf, sh = cards["side"]
    _, rf, rh = cards.get("rafter", (None, 0, sh))
    iw, idp = w - 2 * sf, d - 2 * ff
    if min(iw, idp) <= 0 or w < 2 * pw or d < 2 * pd:
        errors.append("Selected profiles cannot fit within the entered footprint.")
        return out
    if primary_mode == "spacing" and "rafterSpacingMm" not in cfg and cfg.get("rafterClearGapMm") not in (None, "") and clear_pitch is None:
        errors.append("Enter a valid non-negative rafter clear gap.")
        return out
    if primary_mode == "spacing" and clear_pitch is not None:
        pitch = clear_pitch + rf
        out["rafterRequestedClearGapMm"] = clear_pitch
        out["warnings"].append("Roof rafters are distributed evenly at or below the requested centre pitch. Clear openings at the side beams can differ from interior bays.")
    primary_width = direction == "width"
    u0, v0, across, along = (ff, sf, idp, iw) if primary_width else (sf, ff, iw, idp)
    intervals = int(count_primary) + 1 if primary_mode == "count" else ceil(across / pitch)
    rafters = intervals - 1
    step = across / intervals
    out["rafterDirection"] = direction
    out["rafterCount"] = rafters
    out["roofUStart"], out["roofVStart"] = u0, v0

    def roof_rect(u, v, u_size, v_size):
        return dict(xMm=round(v if primary_width else u, 3), zMm=round(u if primary_width else v, 3),
                    widthMm=round(v_size if primary_width else u_size, 3),
                    depthMm=round(u_size if primary_width else v_size, 3))

    if intervals > 200 or (rafters and step <= rf):
        errors.append("Rafter spacing is too tight for the profile, or exceeds 200 roof bays.")
        return out
    # Front/back beams run full width. Side beams and rafters butt between them.
    if any(insets):
        out["warnings"].append("Inset posts may not sit directly under perimeter beams. Verify the transfer detail, beam cantilever and support alignment.")
    runs = [("post", h, len(post_positions)), ("front", w, 2), ("side", idp, 2), ("rafter", along, rafters)]
    out["sideWork"], out["roofCrossMembers"] = {}, []
    out["roofGridCount"] = 0
    out["roofRafters"] = [roof_rect(u0 + i*step - rf/2, v0, rf, along) for i in range(1, intervals)]
    out["rafterCentresMm"] = [round(u0 + i*step, 3) for i in range(1, intervals)]
    out["roofGridCentresMm"] = []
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
        cross_pitch = number(cfg.get("roofGridSpacingMm"), 1)
        face = cards["roof_cross"][1]
        positions = None
        if secondary_mode == "count" or "roofGridSpacingMm" in cfg:
            n = count_cross if secondary_mode == "count" else (ceil(along / cross_pitch) - 1 if cross_pitch else None)
            if n is None or int(n) != n:
                errors.append("Enter a whole interior roof grid count (0–199) or valid maximum centre spacing.")
            elif n > 199 or n * intervals > 1500 or (n and along / (n+1) <= face):
                errors.append("Cross rafters do not fit at the requested count or spacing.")
            else:
                spacing = along / (n+1)
                positions = [v0 + j*spacing - face/2 for j in range(1, int(n)+1)]
                out["roofGridPitch"] = spacing
        elif gap is None:
            errors.append("Enter a non-negative roof cross member clear gap.")
        else:
            n, offset = fill_positions(along, face, gap)
            if not n or n * intervals > 1500:
                errors.append("Cross profile cannot fit, or roof grid exceeds 1500 cuts.")
            else:
                positions = [v0 + offset + j*(face+gap) for j in range(n)]
                out["roofGridPitch"] = face + gap
        if positions is not None:
            out["roofGridCount"] = len(positions)
            out["roofGridCentresMm"] = [round(v + face/2, 3) for v in positions]
            bays = [(u0 + i*step + (rf/2 if i else 0),
                     step - (rf/2 if i else 0) - (rf/2 if i < intervals-1 else 0)) for i in range(intervals)]
            for u, length in bays:
                runs.append(("roof_cross", length, len(positions)))
                out["roofCrossMembers"].extend(dict(roof_rect(u, v, length, face), lengthMm=round(length, 3),
                                                    faceMm=face) for v in positions)
    if errors:
        return out
    if roof == "louvers":
        lf = cards["louver"][1]
        gap = number(cfg.get("louverGapMm"))
        if gap is None or lf > along:
            errors.append("Enter clear louver gap and select a blade that fits the roof.")
            return out
        count = int((along + gap) // (lf + gap))
        if count > 300:
            errors.append("Louver count exceeds 300.")
            return out
        inset = (along - count * lf - (count - 1) * gap) / 2
        runs.append(("louver", across, count))
        out["louvers"] = [v0 + inset + i * (lf + gap) for i in range(count)]
        out["roofLouvers"] = [roof_rect(u0, v, across, lf) for v in out["louvers"]]
    elif roof in ("glass", "polycarbonate"):
        # One surface-mounted panel per rafter bay, spaced by a user-specified
        # perimeter setback from each bay edge, not an assumed glazing bite.
        gap = number(cfg.get("coverSetbackMm"))
        thickness = number(cfg.get("coverThicknessMm"), .01)
        if gap is None or thickness is None or min(step, along) <= 2 * gap:
            errors.append("Enter roof thickness and a panel edge setback that leaves a positive panel size.")
            return out
        area = (step - 2 * gap) * (along - 2 * gap) / 304.8**2
        spec = str(cfg.get("coverSpec") or "").strip()[:80]
        out["covers"] = [dict(name=roof.title(), spec=spec, widthMm=round((along if primary_width else step) - 2 * gap, 3),
                              heightMm=round((step if primary_width else along) - 2 * gap, 3), thicknessMm=thickness,
                              pcs=intervals*q, areaSqft=area*intervals*q)]
        out["coverSetback"] = gap
        out["roofPanels"] = [roof_rect(u0+i*step+gap, v0+gap, step-2*gap, along-2*gap) for i in range(intervals)]
    out.update(iw=iw, idp=idp, rafterPitch=step, intervals=intervals, profiles=dimensions())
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
    _add_allowances(cfg, out, q)
    if all(v is not None for v in out["costs"].values()) and not errors:
        out["total"] = round(sum(out["costs"].values()), 2)
    return out


def drawing(p, *, allow_draft=True):
    w, d, h = p["width"], p["depth"], p["postHeight"]
    draft = allow_draft and bool(w and d and h) and (p.get("draft") or bool(p["errors"]))
    if not draft and (p["errors"] or "profiles" not in p):
        return None
    s = min(350/w, 220/d)
    x, y = 38, 88
    from WEOS.factory.svg_export import CAD_DIMENSION_REVISION, _cad_dimension_marks
    from WEOS.factory.powder_finishes import colour_structure

    floor = p.get("floor") or {}
    floor_draw = not draft and bool(floor.get("widthMm") and floor.get("depthMm"))
    canvas_h = 1130 if floor_draw else 940
    rows = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 680 {canvas_h}" role="img" data-model-system="pergola" data-weos-dimension-style="{CAD_DIMENSION_REVISION}">',
            '<rect width="100%" height="100%" fill="white"/>']
    def label(a,b,t,size=11):
        rows.append(f'<text x="{a:g}" y="{b:g}" font-family="Arial" font-size="{size}" fill="#17212f">{escape(str(t))}</text>')
    def rect(a,b,c,e,role,dash=False):
        rows.append(f'<rect x="{a:.4f}" y="{b:.4f}" width="{c:.4f}" height="{e:.4f}" '
                    f'fill="none" stroke="#263244" stroke-width=".75" data-role="{role}"'
                    + (' stroke-dasharray="3 2"' if dash else '') + '/>')
    def dimension(x0, y0, x1, y1, value, feature, axis):
        """CAD span with open arrows and witness lines to the measured edges."""
        dim_x, dim_y = (x0, axis) if y0 == y1 else (axis, y0)
        horizontal = y0 == y1
        end_x, end_y = (x1, axis) if horizontal else (axis, y1)
        ink = "#8b1e1a"
        rows.append(f'<g data-role="dimension" data-measure="{feature}" fill="none" stroke="{ink}" stroke-width=".65">')

        def line(a, b, c, d):
            rows.append(f'<line x1="{a:.2f}" y1="{b:.2f}" x2="{c:.2f}" y2="{d:.2f}"/>')

        line(dim_x, dim_y, end_x, end_y)
        for arrow in _cad_dimension_marks(dim_x, dim_y, end_x, end_y, 4.6):
            pts = " ".join(f"{x:.2f},{y:.2f}" for x, y in arrow)
            rows.append(f'<polyline points="{pts}"/>')
        if horizontal:
            direction = 1 if axis > y0 else -1
            for x in (x0, x1):
                line(x, y0 + 2 * direction, x, axis + 3 * direction)
            tx, ty = (x0 + x1) / 2, axis + 10
            rotate = ""
        else:
            direction = 1 if axis > x0 else -1
            for y in (y0, y1):
                line(x0 + 2 * direction, y, axis + 3 * direction, y)
            tx, ty = axis - 4, (y0 + y1) / 2
            rotate = f' transform="rotate(-90 {tx:.2f} {ty:.2f})"'
        rows.append(f'<text x="{tx:.2f}" y="{ty:.2f}"{rotate} text-anchor="middle" '
                    f'fill="{ink}" stroke="none" font-family="Arial" font-size="9">{value:g}</text></g>')

    if draft:
        label(24,24,"Pergola size preview",17)
        label(24,44,"DRAFT - profiles or layout incomplete. Not for pricing, ordering or cutting.",11)
        label(x,y-15,"Top plan - outer footprint")
        rect(x,y,w*s,d*s,"draft-outline",True)
        profile = p.get("draftProfiles", {})
        front_face = profile.get("front", {}).get("face")
        side_face = profile.get("side", {}).get("face")
        if front_face and 2 * front_face < d:
            for z in (0, d-front_face):
                rect(x,y+z*s,w*s,front_face*s,"beam")
        if front_face and side_face and 2*front_face < d and 2*side_face < w:
            for xx in (0, w-side_face):
                rect(x+xx*s,y+front_face*s,side_face*s,(d-2*front_face)*s,"beam")
        for i, (role, card) in enumerate(profile.items()):
            label(426,132+i*13,f"{role.replace('_', ' ').title()}: {card['face']:g} × {card['depth']:g} mm",9)
        points = p.get("postPositions", [])
        if points:
            post = profile["post"]
            for pt in points:
                rect(x+pt["xMm"]*s,y+pt["zMm"]*s,post["face"]*s,post["depth"]*s,"post")
            label(426,102,f"Selected perimeter posts: {len(points)}")
        dimension(x, y+d*s, x+w*s, y+d*s, w, "plan-width", y+d*s+10)
        dimension(x, y, x, y+d*s, d, "plan-projection", x-12)
        for i, edge in enumerate(("front","back","left","right")):
            span = w if i < 2 else d
            ex, ey = (42 + (i%2)*330, 390 + (i//2)*211)
            e = min(272/span, 150/h)
            mode = p["draftSideModes"][edge]
            mode = mode if mode in ("open", "wall", "louvers", "rafters") else "not selected"
            label(ex,ey-13,f"{edge.title()} · {mode} · post height reference")
            rect(ex,ey,span*e,h*e,"wall" if mode == "wall" else "draft-outline",True)
            if points:
                axis, other, face = ("xMm","zMm",post["face"]) if i < 2 else ("zMm","xMm",post["depth"])
                plane = (min if edge in ("front","left") else max)(pt[other] for pt in points)
                for pt in points:
                    if pt[other] == plane:
                        rect(ex+pt[axis]*e,ey,face*e,h*e,"post")
            ground = ey+h*e
            dimension(ex,ground,ex+span*e,ground,span,f"{edge}-width",ground+10)
            dimension(ex,ey,ex,ground,h,f"{edge}-post-height",ex-12)
        return colour_structure("".join(rows) + "</svg>", p.get("powderCoatId"), "pergola")

    label(24,24,"Pergola 2D plan & side elevation",17)
    label(24,44,f"{w:g} W × {d:g} projection × {h:g} post cut (mm) · {p['roof']}")
    label(x,y-15,f"Top plan · Rafter pitch {p['rafterPitch']:.1f} mm")
    post, front, side = (p["profiles"][k] for k in ("post","front","side"))
    ff, sf = (m["face"] for m in (front,side))
    for yy in (0,d-ff):
        rect(x,y+yy*s,w*s,ff*s,"beam")
    for xx in (0,w-sf):
        rect(x+xx*s,y+ff*s,sf*s,p["idp"]*s,"beam")
    for point in p["postPositions"]:
        rect(x+point["xMm"]*s,y+point["zMm"]*s,post["face"]*s,post["depth"]*s,"post",True)
    if "roofRafters" not in p:
        # Older saved calculations recorded offsets, not explicit plan rectangles.
        rf = p["profiles"]["rafter"]["face"]
        for i in range(1,p["intervals"]):
            xx = sf + i*p["rafterPitch"] - rf/2
            rect(x+xx*s,y+ff*s,rf*s,p["idp"]*s,"rafter")
        for piece in p.get("roofCrossMembers", []):
            rect(x+piece["xMm"]*s,y+piece["zMm"]*s,piece["lengthMm"]*s,piece["faceMm"]*s,"roof-cross")
        for yy in p.get("louvers", []):
            rect(x+sf*s,y+yy*s,p["iw"]*s,p["profiles"]["louver"]["face"]*s,"louver")
        if p["covers"]:
            g = p["coverSetback"]
            for i in range(p["intervals"]):
                rect(x+(sf+i*p["rafterPitch"]+g)*s,y+(ff+g)*s,(p["rafterPitch"]-2*g)*s,
                     (p["idp"]-2*g)*s,"roof-panel",True)
    for key, role in (("roofRafters", "rafter"), ("roofCrossMembers", "roof-cross"),
                      ("roofLouvers", "louver"), ("roofPanels", "roof-panel")):
        for piece in p.get(key, []) if "roofRafters" in p else ():
            rect(x+piece["xMm"]*s,y+piece["zMm"]*s,piece["widthMm"]*s,piece["depthMm"]*s,role,role == "roof-panel")
    dimension(x, y+d*s, x+w*s, y+d*s, w, "plan-width", y+d*s+10)
    dimension(x, y, x, y+d*s, d, "plan-projection", x-12)
    counts = p.get("postCount", 0)
    label(426,102,f"Perimeter posts: {counts}")
    label(426,122,"All dimensions in mm",10)
    label(426,142,"Inset posts are dashed in plan",10)
    post_frame = p.get("postFrame")
    if post_frame:
        width_info, depth_info = post_frame["width"], post_frame["depth"]
        wi, di = width_info["outsideMm"], depth_info["outsideMm"]
        inset = post_frame["insetsMm"]
        # Separate support diagram so column and roof dimensions never alias.
        fx, fy = 470, 183
        fs = min(151/w, 96/d)
        a, b = fx+inset["left"]*fs, fy+inset["front"]*fs
        label(426,166,"Post frame inside roof envelope",10)
        rect(fx,fy,w*fs,d*fs,"post-roof-reference",True)
        rect(a,b,wi*fs,di*fs,"post-frame")
        for point in p["postPositions"]:
            rect(fx+point["xMm"]*fs,fy+point["zMm"]*fs,post["face"]*fs,post["depth"]*fs,"support-post")
        dimension(a,b+di*fs,a+wi*fs,b+di*fs,wi,"post-frame-width",fy+d*fs+9)
        dimension(a,b,a,b+di*fs,di,"post-frame-depth",fx-10)
        wc, dc = width_info["centresMm"], depth_info["centresMm"]
        dimension(fx+wc[0]*fs,b+di*fs,fx+wc[-1]*fs,b+di*fs,width_info["centerSpanMm"],
                  "post-centres-width",fy+d*fs+23)
        dimension(a+wi*fs,fy+dc[0]*fs,a+wi*fs,fy+dc[-1]*fs,depth_info["centerSpanMm"],
                  "post-centres-depth",fx+w*fs+18)
        def sizes(values):
            if len(values) > 1 and max(values)-min(values) < .002:
                return f"{len(values)} × {values[0]:.1f}"
            return " / ".join(f"{v:.1f}" for v in values[:3]) + (" ..." if len(values)>3 else "")
        label(426,321,f"Clear post faces W × D: {width_info['overallClearMm']:g} × {depth_info['overallClearMm']:g}",8)
        label(426,331,f"Overall post centres: {width_info['centerSpanMm']:g} × {depth_info['centerSpanMm']:g}",8)
        label(426,343,f"Post bays c/c W / D: {sizes(width_info['bayCentresMm'])} / {sizes(depth_info['bayCentresMm'])}",8)
        label(426,355,f"Roof insets L/R/F/B: {inset['left']:g} / {inset['right']:g} / {inset['front']:g} / {inset['back']:g}",8)
    primary_centres, cross_centres = p.get("rafterCentresMm", []), p.get("roofGridCentresMm", [])
    for axis_label, centres, at in (("Main",primary_centres,369), ("Cross",cross_centres,381)):
        if len(centres) > 1:
            label(426,at,f"{axis_label} rafter centres: {len(centres)} rows @ {centres[1]-centres[0]:.1f} c/c",8)
        elif centres:
            label(426,at,f"{axis_label} rafter centre at {centres[0]:g}",8)
    floor = p.get("floor")
    if floor and floor.get("widthMm") and floor.get("depthMm"):
        label(426,392,f"Floor ({floor['scope'].replace('_',' ')}): {floor['widthMm']:g} × {floor['depthMm']:g}",8)
    for i, fixing in enumerate(p.get("fixings", [])):
        if fixing.get("qty") is not None:
            label(426,406+i*13,f"{fixing['name']}: {fixing['qty']} pc (all units)",8)
    for i, (role, profile) in enumerate(p["profiles"].items()):
        label(38,343+i*12,f"{role.replace('_', ' ').title()}: {profile['face']:g} × {profile['depth']:g} mm · {profile['name']}",9)
    for i, edge in enumerate(("front", "back", "left", "right")):
        info = p["sideWork"][edge]
        horizontal = edge in ("front", "back")
        span, beam, face = ((w, front, post["face"]) if horizontal else (d, side, post["depth"]))
        bd = beam["depth"]
        e = min(272/span,160/(h+bd))
        ex, ey = (42 + (i%2)*330, 497 + (i//2)*211)
        label(ex,ey-13,f"{edge.title()} · {info['mode']}")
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
        ground = ey + (h+bd)*e
        dimension(ex, ground, ex+span*e, ground, span, f"{edge}-width", ground+10)
        dimension(ex, ey, ex, ground, h+bd, f"{edge}-overall-height", ex-12)
    label(38,918,"Takeoff drawing only. Confirm supports, connections and roof drainage before fabrication.")
    if floor_draw:
        fw, fd = floor["widthMm"], floor["depthMm"]
        fs = min(270/fw, 118/fd)
        fx, fy = 50, 963
        label(fx,948,"Floor layout · area allowance")
        label(375,974,"Scope: " + floor["scope"].replace("_"," "),10)
        if floor.get("spec"):
            label(375,990,floor["spec"][:40],9)
        rect(fx,fy,fw*fs,fd*fs,"floor-outline",True)
        dimension(fx,fy+fd*fs,fx+fw*fs,fy+fd*fs,fw,"floor-width",fy+fd*fs+10)
        dimension(fx,fy,fx,fy+fd*fs,fd,"floor-projection",fx-12)
    return colour_structure("".join(rows) + "</svg>", p.get("powderCoatId"), "pergola")


def draw_pdf(c, plan, x, y, box_w, box_h):
    """Vector quote drawing fallback: the SVG geometry and dimension marks carry over."""
    from xml.etree import ElementTree
    svg = drawing(plan)
    if not svg:
        return False
    root = ElementTree.fromstring(svg)
    _, _, w, h = map(float, root.get("viewBox").split())
    scale = min((box_w - 8) / w, (box_h - 8) / h)
    if scale <= 0:
        return False
    ox = x + (box_w - w * scale)/2
    oy = y + (box_h + h * scale)/2

    def point(xm, ym):
        return ox + float(xm)*scale, oy - float(ym)*scale

    def colour(value, fallback):
        raw = (value or "").removeprefix("#")
        try:
            return tuple(int(raw[i:i+2], 16)/255 for i in (0,2,4)) if len(raw) == 6 else fallback
        except ValueError:
            return fallback

    def draw(node, ink):
        kind = node.tag.rsplit("}", 1)[-1]
        ink = colour(node.get("stroke"), ink)
        c.setStrokeColorRGB(*ink)
        c.setLineWidth(.45)
        if kind == "g":
            for child in node:
                draw(child, ink)
        elif kind == "rect" and node.get("data-role"):
            xx, yy = point(node.get("x"), node.get("y"))
            wc, hc = [float(node.get(k))*scale for k in ("width","height")]
            c.setDash(2,1) if node.get("stroke-dasharray") else c.setDash()
            c.rect(xx,yy-hc,wc,hc,fill=0)
            c.setDash()
        elif kind == "line":
            c.line(*point(node.get("x1"),node.get("y1")), *point(node.get("x2"),node.get("y2")))
        elif kind == "polyline":
            coords = [point(*pair.split(",")) for pair in node.get("points","").split()]
            for a,b in zip(coords,coords[1:]):
                c.line(*a,*b)
        elif kind == "text":
            xx, yy = point(node.get("x"),node.get("y"))
            c.saveState()
            c.setFillColorRGB(*colour(node.get("fill"), ink))
            c.translate(xx,yy)
            if node.get("transform","").startswith("rotate(-90"):
                c.rotate(90)
            c.setFont("Helvetica", max(5.5, float(node.get("font-size",9))*scale))
            (c.drawCentredString if node.get("text-anchor") == "middle" else c.drawString)(0,0,node.text or "")
            c.restoreState()
    c.saveState()
    try:
        c.setDash()
        for node in root:
            draw(node,(.15,.2,.27))
    finally:
        c.restoreState()
    return True
