"""Workshop calculations for resolved design geometry. Units are millimetres."""
from __future__ import annotations

import csv
import hashlib
import json
import math
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO, StringIO

from WEOS.factory.structural_catalogue import get_structural_section


def dimension(value, *, positive=False):
    value = float(value)
    if not math.isfinite(value) or value < 0 or (positive and value == 0):
        raise ValueError("Expected a finite positive dimension." if positive else "Expected a finite non-negative dimension.")
    return value


def marking(value, step="1"):
    if step == "exact":
        return value
    if step not in {"1", "0.5", "0.1"}:
        raise ValueError("Invalid marking precision.")
    unit = Decimal(step)
    exact = Decimal(str(value)).quantize(Decimal("0.0000000001"))
    return float((exact / unit).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * unit)


def pattern_positions(span, widths, gaps, *, count=None, mode="equal", margins=(0, 0),
                      locked_gaps=None, fixed_positions=None):
    """Solve a sequence along one axis. Return exact starts, widths and clear gaps."""
    span = dimension(span, positive=True)
    widths = [dimension(w, positive=True) for w in widths]
    gaps = [dimension(g) for g in gaps]
    left, right = map(dimension, margins)
    available = span - left - right
    if not widths or not gaps or available <= 0 or mode not in {"equal", "proportional", "fixed"}:
        raise ValueError("Invalid pattern configuration.")
    locked = {int(i): dimension(g) for i, g in (locked_gaps or {}).items()}
    fixed = {int(i): dimension(x) for i, x in (fixed_positions or {}).items()}
    if count is None:
        if locked or fixed:
            raise ValueError("Set a member count when locking gaps or positions.")
        used = occupied = widths[0]
        count = 1
        while count < 10000:
            pitch = widths[count % len(widths)] + gaps[(count - 1) % len(gaps)]
            threshold = pitch if mode == "fixed" else pitch / 2
            if used + threshold > available:
                break
            next_width = widths[count % len(widths)]
            if occupied + next_width > available:
                break
            used += pitch
            occupied += next_width
            count += 1
    if type(count) is not int or not 1 <= count <= 10000 or any(i < 0 or i >= count - 1 for i in locked):
        raise ValueError("Invalid member count or locked gap index.")
    faces = [widths[i % len(widths)] for i in range(count)]
    if any(i < 0 or i >= count for i in fixed):
        raise ValueError("Member position index is outside the pattern.")
    actual_gaps = [locked.get(i, gaps[i % len(gaps)]) for i in range(count - 1)]
    if 0 in fixed and abs(fixed[0] - left) > 1e-8:
        raise ValueError("First locked member conflicts with the leading margin.")
    anchors = {**fixed, 0: left}
    if mode != "fixed" and count > 1:
        boundary = span - right - faces[-1]
        if count - 1 in fixed and abs(fixed[count - 1] - boundary) > 1e-8:
            raise ValueError("Last locked member conflicts with the trailing margin.")
        anchors[count - 1] = boundary
    ordered = sorted(anchors.items())
    for (start, x0), (end, x1) in zip(ordered, ordered[1:]):
        unlocked = [i for i in range(start, end) if i not in locked]
        space = x1 - x0 - math.fsum(faces[start:end]) - math.fsum(
            actual_gaps[i] for i in range(start, end) if i in locked
        )
        if mode == "fixed" or not unlocked:
            if abs(space - math.fsum(actual_gaps[i] for i in unlocked)) > 1e-8:
                raise ValueError("Locked positions and gaps cannot fit.")
        else:
            weights = [gaps[i % len(gaps)] if mode == "proportional" else 1 for i in unlocked]
            weight_sum = math.fsum(weights)
            if space < -1e-8 or (weight_sum == 0 and space > 1e-8):
                raise ValueError("The profile pattern cannot fit the available space.")
            for i, weight in zip(unlocked, weights):
                actual_gaps[i] = max(space, 0) * weight / weight_sum if weight_sum else 0
    starts = [left]
    for face, gap in zip(faces, actual_gaps):
        starts.append(math.fsum((starts[-1], face, gap)))
    if starts[-1] + faces[-1] > span - right + 1e-8:
        raise ValueError("The profile pattern overlaps a boundary.")
    return [{"start": anchors.get(i, x), "width": faces[i], "gap": actual_gaps[i] if i < count - 1 else None}
            for i, x in enumerate(starts)]


def straight_cut(start, end, *, insertion=(0, 0), deduction=(0, 0),
                 face=0, angles=(90, 90)):
    """Measure a straight axis between boundaries. Angles are measured from the member axis."""
    length = dimension(math.dist(start, end), positive=True)
    length += sum(dimension(x) for x in insertion) - sum(dimension(x) for x in deduction)
    face = dimension(face)
    shortfall = 0
    for angle in angles:
        if not 0 < angle <= 90:
            raise ValueError("Cut angle must be between 0 and 90 degrees.")
        if angle != 90:
            shortfall += face / math.tan(math.radians(angle))
    return {"longPointMm": dimension(length, positive=True), "shortPointMm": dimension(length - shortfall)}


def plan_stock(pieces, lengths, *, kerf=3, trim=0, piece_trim=0, minimum_reuse=914.4, offcuts=()):
    """Best-fit decreasing, prioritizing compatible offcuts supplied by the caller."""
    lengths = sorted({dimension(n, positive=True) for n in lengths})
    kerf, trim, piece_trim, minimum_reuse = map(dimension, (kerf, trim, piece_trim, minimum_reuse))
    bins = []
    known = set()
    for item in offcuts:
        if not item["id"] or item["id"] in known:
            raise ValueError("Duplicate or missing offcut ID.")
        known.add(item["id"])
        length = dimension(item["lengthMm"], positive=True)
        if length >= minimum_reuse and length > trim:
            bins.append({"stockId": item["id"], "source": "offcut", "lengthMm": length,
                         "remainingMm": length - trim, "cuts": [], "stockFingerprint": item.get("fingerprint")})
    unplaced = []
    ordered = sorted(
        [(dimension(piece[0], positive=True), piece[1], int(piece[2]) if len(piece) > 2 else 1)
         for piece in pieces], reverse=True,
    )
    pending = []
    def place(bar, length, label, passes):
        bar["cuts"].append({"member": label, "lengthMm": length, "sawPasses": passes})
        bar["remainingMm"] = max(0, bar["remainingMm"] - length - kerf * passes - piece_trim)

    for length, label, passes in ordered:
        need = length + kerf * passes + piece_trim
        compatible = [bar for bar in bins if bar["remainingMm"] >= need - 1e-8]
        if compatible:
            place(min(compatible, key=lambda b: b["remainingMm"]), length, label, passes)
        else:
            pending.append((length, label, passes))

    purchased = []
    remaining_demand = math.fsum(n + kerf * passes + piece_trim for n, _, passes in pending)
    for length, label, passes in pending:
        need = length + kerf * passes + piece_trim
        demand = remaining_demand + trim
        remaining_demand -= need
        fits = [bar for bar in purchased if bar["remainingMm"] >= need - 1e-8]
        if fits:
            bar = min(fits, key=lambda b: b["remainingMm"])
        else:
            if not lengths or lengths[-1] < need + trim - 1e-8:
                unplaced.append({"member": label, "lengthMm": length})
                continue
            stock = next((n for n in lengths if n >= max(demand, need + trim)), lengths[-1])
            bar = {"source": "stock", "lengthMm": stock, "remainingMm": stock - trim, "cuts": []}
            purchased.append(bar)
        place(bar, length, label, passes)
    bins.extend(purchased)
    bars = [bar for bar in bins if bar["cuts"]]
    for i, bar in enumerate(bars, 1):
        bar["barNumber"] = i
        bar["kerfMm"] = sum(cut["sawPasses"] for cut in bar["cuts"]) * kerf
        bar["trimMm"] = trim + len(bar["cuts"]) * piece_trim
        bar["reusableMm"] = bar["remainingMm"] if bar["remainingMm"] >= minimum_reuse else 0
        bar["scrapMm"] = bar["remainingMm"] - bar["reusableMm"]
    gross = sum(bar["lengthMm"] for bar in bars)
    net = sum(cut["lengthMm"] for bar in bars for cut in bar["cuts"])
    return {
        "bars": bars, "unplaced": unplaced, "grossMm": gross, "netMm": net,
        "purchasedMm": sum(bar["lengthMm"] for bar in bars if bar["source"] == "stock"),
        "utilizationPct": 100 * net / gross if gross else 0,
        **{key: sum(bar[key] for bar in bars) for key in ("kerfMm", "trimMm", "reusableMm", "scrapMm")},
    }


def gate_profiles(sections):
    """Snapshot the resolved profile records used by the gate canvas and quote."""
    keys = ("sectionId", "code", "material", "grade", "series", "shape", "widthMm", "heightMm",
            "depthMm", "thicknessMm", "wallThicknessMm", "faceWidthMm", "orientationDeg",
            "stockLengthsMm", "stockLengthMm", "stockLengthFt", "finish", "colour",
            "weightKgPerM", "purchaseRate", "purchaseRateUnit")
    return {sid: {key: sec[key] for key in keys if key in sec} for sid, sec in sections.items()}


def _gate_compartments(quote):
    for i, leaf in enumerate(quote.get("leaves") or (), 1):
        yield (f"Leaf {i}", leaf["x0Mm"], leaf.get("y0Mm", 0), leaf["outerWidthMm"],
               leaf["outerHeightMm"], leaf.get("frameFaceMm", quote["leafFaceMm"]), leaf.get("fill") or {})
    for i, bay in enumerate(quote.get("fixedBays") or (), 1):
        yield (f"Bay {i}", bay["x0Mm"], 0, bay["widthMm"], quote["heightMm"],
               quote["frameFaceMm"], bay.get("fill") or {})


def gate_geometry(quote):
    """Read the exact blade rectangles consumed by the design renderer."""
    compartments = []
    for name, x, y, w, h, face, fill in _gate_compartments(quote):
        layout = fill.get("layout") or {}
        rows = []
        for index, blade in enumerate(layout.get("blades") or (), 1):
            horizontal = (blade.get("orientation") or blade.get("axis")) == "horizontal"
            a, b = (blade["y0"], blade["y1"]) if horizontal else (blade["x0"], blade["x1"])
            rows.append({
                "member": f"{name}/{blade.get('index') or blade.get('memberIndex') or index}", "compartment": name,
                "profile": blade.get("sectionId") or quote.get("louverSectionId"),
                "direction": "horizontal" if horizontal else "vertical",
                "bounds": [blade["x0"] + x + face, blade["y0"] + y + face,
                           blade["x1"] + x + face, blade["y1"] + y + face],
                "axisOrigin": (y if horizontal else x) + face,
                "localStart": a, "localEnd": b, "faceMm": b - a,
            })
        if layout.get("mode") != "custom_members":
            for member, following in zip(rows, rows[1:]):
                member["gapMm"] = following["localStart"] - member["localEnd"]
        compartments.append({"id": name, "frame": [x, y, w, h], "faceMm": face,
                             "clearMm": [w - 2 * face, h - 2 * face], "members": rows,
                             "hasUnmarkedFill": bool(fill and not rows),
                             "mitre": quote.get("mitreLeafFrames" if name.startswith("Leaf ") else "mitreOuter", True)})
    return compartments


def _profile_identity(profile, finish, colour):
    fields = ("sectionId", "material", "grade", "series", "shape", "widthMm", "heightMm",
              "depthMm", "thicknessMm", "stockLengthsMm", "stockLengthMm", "stockLengthFt",
              "weightKgPerM", "purchaseRate", "purchaseRateUnit")
    return json.dumps([*(profile.get(key) for key in fields), str(finish or "").strip().casefold(),
                       str(colour or "").strip().casefold()], sort_keys=True)


def _stock_lengths(profile):
    if profile.get("stockLengthsMm"):
        return profile["stockLengthsMm"]
    if profile.get("stockLengthMm"):
        return [profile["stockLengthMm"]]
    return [float(profile["stockLengthFt"]) * 304.8] if profile.get("stockLengthFt") else []


def _standalone_louver(line):
    from WEOS.factory.panel_fills import compute_louver_layout
    from WEOS.factory.structural_catalogue import resolve_kg_per_m

    options = line.get("options") or {}
    fill = line.get("panelFill") or options.get("panelFill")
    if not fill or line.get("productType") not in {"louvers", "louver"} and line.get("product") != "louvers_stub":
        return None
    width = dimension(line["width"], positive=True)
    height = dimension(line["height"], positive=True)
    layout = compute_louver_layout(x0=0, y0=0, x1=width, y1=height, fill=fill)
    sections = {}
    cuts = []
    warnings = []
    for blade in layout["blades"]:
        sid = blade.get("sectionId")
        if sid and sid not in sections:
            sections[sid] = get_structural_section(sid)
        profile = sections.get(sid)
        if profile is None and "Assign each louver a structural profile before production." not in warnings:
            warnings.append("Assign each louver a structural profile before production.")
        cuts.append({"designId": f"louver-{blade['index']}", "bayId": "bay-1", "sectionId": sid,
                     "memberRole": "louver_blade", "cutLengthMm": blade["lengthMm"],
                     "pieces": 1, "endCut": "square", "joint": "between",
                     "weightKgPerM": resolve_kg_per_m(profile or {}).get("weightKgPerM")})
    return {"widthMm": width, "heightMm": height, "frameFaceMm": 0,
            "fixedBays": [{"x0Mm": 0, "widthMm": width, "fill": {"layout": layout}}],
            "cutList": cuts, "incomplete": warnings,
            "fabricationProfiles": gate_profiles({sid: p for sid, p in sections.items() if p})}


def build_report(doc):
    """Read saved design snapshots; never substitute changed catalogue geometry."""
    from WEOS.factory.line_addons import is_line_cancelled

    report = {"quotation": doc.get("quotationId"), "project": doc.get("name"), "designs": [],
              "stock": [], "warnings": [], "approved": False}
    stock_groups = defaultdict(list)
    for i, line in enumerate(doc.get("lines") or [], 1):
        if is_line_cancelled(line):
            continue
        options = line.get("options") or {}
        quote = line.get("gate") or options.get("gateQuote") or _standalone_louver(line)
        tag = f"Item {i}"
        if not isinstance(quote, dict) or not quote.get("cutList"):
            report["warnings"].append(f"{tag}: this product does not have a supported fabrication geometry snapshot.")
            continue
        if (abs(float(line.get("width") or quote["widthMm"]) - quote["widthMm"]) > 0.11
                or abs(float(line.get("height") or quote["heightMm"]) - quote["heightMm"]) > 0.11):
            report["warnings"].append(f"{tag}: design dimensions changed. Recalculate and update the design before fabrication.")
            continue
        raw_qty = float(line.get("qty") or 1)
        if not raw_qty.is_integer() or not 1 <= raw_qty <= 10000:
            report["warnings"].append(f"{tag}: fabrication quantity must be a positive whole number up to 10,000.")
            continue
        qty = int(raw_qty)
        compartments = gate_geometry(quote)
        if any(row.get("gapMm", 0) < -1e-8 or row["localStart"] < -1e-8
               or row["localEnd"] > frame["clearMm"][0 if row["direction"] == "vertical" else 1] + 0.11
               for frame in compartments for row in frame["members"]):
            report["warnings"].append(f"{tag}: member positions overlap or exceed the compartment.")
        if any(frame["hasUnmarkedFill"] for frame in compartments):
            report["warnings"].append(f"{tag}: some fill types supply a cutting list without drawable member coordinates.")
        report["warnings"].extend(f"{tag}: {warning}" for warning in quote.get("incomplete") or [])
        if any(cut.get("memberRole") == "grill_diagonal" for cut in quote["cutList"]):
            report["warnings"].append(f"{tag}: diagonal grill joint angles require workshop verification.")
        snapshots = quote.get("fabricationProfiles") or {}
        if not snapshots:
            report["warnings"].append(f"{tag}: legacy design. Profile details use today's catalogue until the design is saved again.")
        settings = quote.get("nests") or {}
        cuts = []
        for index, cut in enumerate(quote["cutList"], 1):
            if not cut.get("pieces"):
                continue
            sid = cut.get("sectionId") or ""
            profile = snapshots.get(sid) or get_structural_section(sid) or {"sectionId": sid}
            finish = cut.get("finish") or (quote.get("coating") or {}).get("finish")
            colour = line.get("colour")
            end = cut.get("endCut")
            angle = 45 if end == "mitre" else 90 if end in {"square", "butt"} else None
            row = {"member": f"{tag}/C{index}", "designMember": cut.get("designId"),
                   "role": cut.get("memberRole"), "compartment": cut.get("leafId") or cut.get("bayId"),
                   "profile": profile, "lengthMm": cut["cutLengthMm"], "qty": cut["pieces"] * qty,
                   "startAngle": cut.get("startAngle", angle), "endAngle": cut.get("endAngle", angle), "joint": cut.get("joint"),
                   "finish": finish, "colour": colour,
                   "kgPerM": cut.get("weightKgPerM")}
            cuts.append(row)
            if not sid or row["lengthMm"] <= 0:
                report["warnings"].append(f"{row['member']}: missing profile or invalid cut length.")
                continue
            nest = settings.get(sid) or {}
            kerf, trim = nest.get("kerfMm", 3), nest.get("trimMm", 0)
            stock_groups[(_profile_identity(profile, finish, colour), kerf, trim)].append(row)
        report["designs"].append({"id": tag, "productId": line.get("productId") or line.get("product"),
                                  "widthMm": quote["widthMm"], "heightMm": quote["heightMm"],
                                  "visualWidthMm": quote.get("visualWidthMm"),
                                  "qty": qty, "compartments": compartments, "cuts": cuts, "gateFrameQuote": {k: quote[k] for k in ("chokhatEnabled", "chokhatMitre", "chokhatHeadSpans", "frameFaceMm", "widthMm", "heightMm") if k in quote} if quote.get("chokhatEnabled") else None})

    return finalize_report(report, stock_groups)


def finalize_report(report, stock_groups, warehouse=()):
    from WEOS.factory.fabrication_stock import compatible_offcuts

    available = list(warehouse)
    claimed = set()
    for (_, kerf, trim), rows in stock_groups.items():
        profile = rows[0]["profile"]
        if sum(row["qty"] for row in rows) > 10000:
            report["warnings"].append(f"{profile.get('sectionId')}: split the production order to plan more than 10,000 cuts.")
            continue
        pieces = [(row["lengthMm"], row["member"], row.get("sawPasses", 1)) for row in rows for _ in range(row["qty"])]
        try:
            offcuts = [piece for piece in compatible_offcuts(available, profile, rows[0]["finish"], rows[0]["colour"])
                       if piece["id"] not in claimed]
            plan = plan_stock(pieces, _stock_lengths(profile), kerf=kerf, piece_trim=trim, offcuts=offcuts)
            claimed.update(bar["stockId"] for bar in plan["bars"] if bar["source"] == "offcut")
        except (TypeError, ValueError) as exc:
            report["warnings"].append(f"{profile.get('sectionId')}: stock data is invalid ({exc}).")
            continue
        if plan["unplaced"]:
            report["warnings"].append(f"{profile.get('sectionId')}: {len(plan['unplaced'])} cut(s) cannot fit the configured supplier stock.")
        kg = rows[0]["kgPerM"]
        plan["grossKg"] = plan["grossMm"] * kg / 1000 if kg else None
        plan["netKg"] = plan["netMm"] * kg / 1000 if kg else None
        rate = profile.get("purchaseRate")
        unit = profile.get("purchaseRateUnit")
        factor = {"m": 1 / 1000, "rft": 1 / 304.8, "kg": kg / 1000 if kg else None}.get(unit)
        if unit == "full_length" and len(_stock_lengths(profile)) == 1:
            factor = 1 / float(_stock_lengths(profile)[0])
        plan["materialCost"] = plan["purchasedMm"] * factor * rate if factor is not None and rate is not None else None
        plan["wastageCost"] = ((plan["kerfMm"] + plan["trimMm"] + plan["scrapMm"]) * factor * rate
                                if factor is not None and rate is not None else None)
        report["stock"].append({**plan, "profile": profile, "finish": rows[0]["finish"], "colour": rows[0]["colour"]})
    report["revision"] = hashlib.sha256(json.dumps(report, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:24]
    return report


def marking_rows(report, *, reference="inner", step="1"):
    if reference not in {"inner", "outer"}:
        raise ValueError("Invalid marking reference.")
    marking(0, step)
    for design in report["designs"]:
        for compartment in design["compartments"]:
            for row in compartment["members"]:
                offset = row["axisOrigin"] if reference == "outer" else 0
                start, end = row["localStart"] + offset, row["localEnd"] + offset
                yield {**row, "member": f"{design['id']}/{row['member']}",
                       "start": marking(start, step), "end": marking(end, step),
                       "centre": marking((start + end) / 2, step),
                       "tolerance": abs((marking(end, step) - marking(start, step)) - row["faceMm"])}


def _fmt(val):
    return f"{val:.8f}".rstrip("0").rstrip(".") if isinstance(val, float) else str(val if val is not None else "")


def tables(report, reference, step):
    yield "Marking (mm)", ("Member", "Profile", "Direction", "Start", "End", "Centre", "Gap", "Width error"), (
        (r["member"], r["profile"], r["direction"], r["start"], r["end"], r["centre"], r.get("gapMm"), r["tolerance"])
        for r in marking_rows(report, reference=reference, step=step)
    )
    yield "Cutting list (mm)", ("Member", "Role", "Section", "Dimensions", "Long", "Short", "Qty", "Angles", "Joint"), (
        (r["member"], r["role"], r["profile"].get("code") or r["profile"].get("sectionId"),
         " × ".join(_fmt(r["profile"].get(key)) for key in ("widthMm", "heightMm", "thicknessMm")),
         r["lengthMm"], r.get("shortPointMm"), r["qty"], f"{_fmt(r['startAngle'])} / {_fmt(r['endAngle'])}", r["joint"])
        for design in report["designs"] for r in design["cuts"]
    )
    yield "Diagonal end stations (mm)", ("Member", "Start face stations", "End face stations"), (
        (r["member"], *(" / ".join(f"{_fmt(normal)}:{_fmt(axis)}" for normal, axis in end)
                        for end in r["endStationsMm"]))
        for design in report["designs"] for r in design["cuts"] if r.get("endStationsMm")
    )
    yield "Bar plan (mm)", ("Profile", "Finish / colour", "Bar / offcut ID", "Stock", "Cuts", "Kerf", "Trim", "Reusable", "Scrap"), (
        (p["profile"].get("code") or p["profile"].get("sectionId"), " / ".join(filter(None, (p["finish"], p["colour"]))), b.get("stockId") or b["barNumber"], b["lengthMm"],
         " / ".join(f"{r['member']} {_fmt(r['lengthMm'])}" for r in b["cuts"]),
         b["kerfMm"], b["trimMm"], b["reusableMm"], b["scrapMm"])
        for p in report["stock"] for b in p["bars"]
    )
    yield "Material summary", ("Profile", "Bars", "Purchased mm", "Net mm", "Gross kg", "Net kg", "Util. %", "Cost", "Waste cost"), (
        (p["profile"].get("sectionId"), len(p["bars"]), p["purchasedMm"], p["netMm"], p["grossKg"],
         p["netKg"], p["utilizationPct"], p["materialCost"], p["wastageCost"]) for p in report["stock"]
    )


def report_csv(report, reference, step):
    out = StringIO()
    writer = csv.writer(out)
    def row(values):
        cells = [_fmt(value) for value in values]
        writer.writerow(["'" + value if value.startswith(("=", "+", "-", "@", "\t", "\r")) else value for value in cells])
    row(("Fabrication", report["quotation"], report["project"], report["revision"], report["state"]))
    row(("Reference", reference, "Vertical left to right; horizontal top to bottom"))
    for warning in report["warnings"]:
        row(("Warning", warning))
    for title, headers, rows in tables(report, reference, step):
        row((title,))
        row(headers)
        for values in rows:
            row(values)
    return out.getvalue()


def marking_svg(design, reference, *, print_sheet=False):
    from html import escape
    from WEOS.factory.gate_engine import draw_chokhat

    width, height = design["widthMm"], design["heightMm"]
    visual_width = design.get("visualWidthMm") or width
    scale = min(710 / max(visual_width, 1), 300 / max(height, 1))
    if print_sheet:
        # Trim the marking sheet's unused right margin for portrait printing.
        drawing_w, drawing_h = 50 + visual_width*scale, 58 + height*scale
        parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{drawing_w:.2f}" height="{drawing_h:.2f}" '
                 f'viewBox="0 24 {drawing_w:.2f} {drawing_h:.2f}" font-family="Arial, sans-serif">']
    else:
        parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="760" height="355" viewBox="0 0 760 355" font-family="Arial, sans-serif">']
        parts.append(f'<text x="25" y="18" font-size="13">{escape(design.get("name") or design["id"])} · {width:g} × {height:g} mm · Qty {design["qty"]}</text>')
    parts.append(f'<rect x="25" y="40" width="{visual_width*scale}" height="{height*scale}" fill="none" stroke="#374151"/>')
    sx, sy = lambda n: 25 + n*scale, lambda n: 40 + n*scale
    draw_chokhat(parts, sx, sy, design.get("gateFrameQuote") or {})
    for outer in design.get("frames") or ():
        ox, oy, ow, oh = outer["frame"]
        parts.append(f'<rect x="{25+ox*scale}" y="{40+oy*scale}" width="{ow*scale}" height="{oh*scale}" fill="none" stroke="#334155" stroke-width="1.2"/>')
        face = outer["faceMm"]
        if face:
            parts.append(f'<rect x="{25+(ox+face)*scale}" y="{40+(oy+face)*scale}" width="{(ow-2*face)*scale}" height="{(oh-2*face)*scale}" fill="none" stroke="#475569" data-coated-outline="1"/>')
    for frame in design["compartments"]:
        x, y, w, h = frame["frame"]
        face = frame["faceMm"]
        clear_w, clear_h = frame["clearMm"]
        for x0, y0, rect_w, rect_h in [(x, y, w, h), (x + face, y + face, clear_w, clear_h)]:
            if rect_w > 0 and rect_h > 0:
                parts.append(f'<rect x="{25+x0*scale}" y="{40+y0*scale}" width="{rect_w*scale}" height="{rect_h*scale}" fill="none" stroke="#475569" data-coated-outline="1"/>')
        if frame.get("mitre") and face > 0 and clear_w > 0 and clear_h > 0:
            for dx, dy in ((0,0),(w,0),(0,h),(w,h)):
                ix = x + dx + (face if dx == 0 else -face)
                iy = y + dy + (face if dy == 0 else -face)
                parts.append(f'<line x1="{sx(x+dx):.2f}" y1="{sy(y+dy):.2f}" x2="{sx(ix):.2f}" y2="{sy(iy):.2f}" '
                             'stroke="#334155" stroke-width=".9" data-mitre-line="1"/>')
        if reference == "inner":
            zx, zy = 25 + (x + face) * scale, 40 + (y + face) * scale
            parts.append(f'<circle cx="{zx}" cy="{zy}" r="3" fill="#0a5a48"/><text x="{zx+4}" y="{zy-3}" font-size="9">0 {escape(frame["id"])}</text>')
        for row in frame["members"]:
            x0, y0, x1, y1 = row["bounds"]
            if row.get("outline"):
                points = " ".join(f"{25+px*scale},{40+py*scale}" for px, py in row["outline"])
                parts.append(f'<polygon points="{points}" fill="#d9e8e3" stroke="#0a5a48" stroke-width=".55" data-coated-infill="1"/>')
            elif row.get("segment"):
                ax, ay, bx, by = row["segment"]
                parts.append(f'<line x1="{25+ax*scale}" y1="{40+ay*scale}" x2="{25+bx*scale}" y2="{40+by*scale}" stroke="#0a5a48" stroke-width="1"/>')
            else:
                parts.append(f'<rect x="{25+x0*scale}" y="{40+y0*scale}" width="{(x1-x0)*scale}" height="{(y1-y0)*scale}" fill="#d9e8e3" stroke="#0a5a48" stroke-width=".35" data-coated-infill="1"/>')
            if len(frame["members"]) <= (12 if print_sheet else 24):
                name = escape(row["member"].rsplit("/", 1)[-1])
                tx, ty = 25 + (x0+x1)*scale/2, 40 + (y0+y1)*scale/2
                parts.append(f'<text x="{tx}" y="{ty}" font-size="8" text-anchor="middle">{name}</text>')
    if reference == "outer":
        parts.append('<circle cx="25" cy="40" r="3" fill="#0a5a48"/><text x="30" y="36" font-size="9">0 outer</text>')
    parts.append('</svg>')
    from WEOS.factory.powder_finishes import colour_structure
    quote = design.get("gateFrameQuote") or {}
    return colour_structure("".join(parts), (quote.get("coating") or {}).get("finish"), "marking")


def measured_pdf(report, reference, step):
    """One measured product per A3 sheet, followed by a shared stock annex."""
    from html import escape

    from pypdf import PdfWriter
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A3, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import KeepInFrame, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from svglib.svglib import svg2rlg

    stream = BytesIO()
    page = landscape(A3)
    width, height = page[0] - 58, page[1] - 60
    text_style = ParagraphStyle("Workshop body", fontSize=8, leading=10)
    heading = ParagraphStyle("Workshop heading", fontSize=15, leading=18)
    def text(value, style=text_style):
        return Paragraph(escape(_fmt(value)), style)
    def grid(headers, rows, available):
        data = [[text(cell) for cell in row] for row in (headers, *rows)]
        table = Table(data, colWidths=[available / len(headers)] * len(headers))
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#d9e8e3")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ("LINEBELOW", (0, 0), (-1, -1), .25, colors.lightgrey),
        ]))
        return table

    story = []
    for design in report["designs"]:
        if story:
            story.append(PageBreak())
        drawing = svg2rlg(BytesIO(marking_svg(design, reference).encode()))
        drawing.scale(.72, .72)
        drawing.width *= .72
        drawing.height *= .72
        product_report = {**report, "designs": [design], "stock": []}
        marks = list(marking_rows(product_report, reference=reference, step=step))
        rows = list(tables(product_report, reference, step))
        cut_headers, cut_rows = rows[1][1], list(rows[1][2])
        materials = {}
        for cut in design["cuts"]:
            pid = cut["profile"]["sectionId"]
            old = materials.setdefault(pid, [cut["profile"].get("code") or pid, 0, 0])
            old[1] += cut["qty"]
            old[2] += cut["lengthMm"] * cut["qty"]
        left = [drawing, text("Materials and finished lengths", heading),
                grid(("Profile", "Pieces", "Total mm"), list(materials.values()), width / 2 - 18)]
        for frame in design["compartments"]:
            left.append(text(f"{frame['id']} clear: {_fmt(frame['clearMm'][0])} × {_fmt(frame['clearMm'][1])} mm"))
        right = [text("Cutting list (mm)", heading), grid(cut_headers, cut_rows, width / 2 - 18)]
        diagonal_rows = list(rows[2][2])
        if diagonal_rows:
            right += [text("Diagonal ends (mm) · across face:along blank", heading),
                      grid(rows[2][1], diagonal_rows, width / 2 - 18)]
        columns = Table([[left, right]], colWidths=[width / 2] * 2)
        columns.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
        mark_rows = [(row["member"], row["direction"], row["start"], row["end"], row["centre"], row["gapMm"])
                     for row in marks]
        contents = [text(f"{design['id']} · {design['name']} · Qty {design['qty']}", heading),
                    text(f"{report['quotation']} · {report['revision']} · {report['state']} · {reference} zero · {step} mm"),
                    *[text(w) for w in report["warnings"]], Spacer(1, 8), columns,
                    text("Markings (mm)", heading),
                    grid(("Member", "Direction", "Start", "End", "Centre", "Gap"), mark_rows, width)]
        if len(mark_rows) + len(cut_rows) > 60:
            contents.insert(2, text("Dense design: use the CSV for a full-size marking and cutting table."))
        story.append(KeepInFrame(width, height, contents, mode="shrink"))
    SimpleDocTemplate(stream, pagesize=page, leftMargin=24, rightMargin=24, topMargin=24, bottomMargin=24).build(story)
    writer = PdfWriter()
    writer.append(BytesIO(stream.getvalue()))
    if report["stock"]:
        annex = {**report, "designs": [], "project": f"{report['project']} · shared stock plan", "measured": False}
        writer.append(BytesIO(report_pdf(annex, reference, step)))
    combined = BytesIO()
    writer.write(combined)
    return combined.getvalue()


def report_pdf(report, reference, step):
    if report.get("measured") and report["designs"]:
        return measured_pdf(report, reference, step)

    from html import escape

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from svglib.svglib import svg2rlg

    stream = BytesIO()
    styles = getSampleStyleSheet()
    styles["BodyText"].fontSize = 8
    styles["BodyText"].leading = 10
    def paragraph(value):
        return Paragraph(escape(_fmt(value)), styles["BodyText"])
    story = [
        Paragraph("CutList fabrication report", styles["Title"]),
        paragraph(f"{report['quotation']} · {report['project']} · {report['revision']} · {report['state']}"),
        paragraph(f"Reference: {reference}. Vertical left to right. Horizontal top to bottom. All lengths in mm."),
    ]
    story.extend(paragraph(warning) for warning in report["warnings"])
    for design in report["designs"]:
        story.append(paragraph(f"{design['id']} · {design['productId']} · Qty {design['qty']}"))
        drawing = svg2rlg(BytesIO(marking_svg(design, reference).encode()))
        story.extend((drawing, Spacer(1, 6)))
        for frame in design["compartments"]:
            story.append(paragraph(f"{frame['id']}: clear {_fmt(frame['clearMm'][0])} × {_fmt(frame['clearMm'][1])} mm"))
    for title, headers, rows in tables(report, reference, step):
        rows = list(rows)
        if not rows:
            continue
        story.append(Paragraph(title, styles["Heading2"]))
        data = [[paragraph(v) for v in values] for values in (headers, *rows)]
        width = (740 / len(headers))
        widths = [width] * len(headers)
        if title.startswith("Bar plan"):
            widths[4] += 80
            widths[0] -= 30
            widths[1] -= 20
            widths[2] -= 30
        table = Table(data, colWidths=widths, repeatRows=1, splitInRow=1)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#d9e8e3")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LINEBELOW", (0, 0), (-1, -1), .3, colors.lightgrey),
        ]))
        story.append(table)
    SimpleDocTemplate(stream, pagesize=landscape(A4), leftMargin=30, rightMargin=30,
                      topMargin=24, bottomMargin=24).build(story)
    return stream.getvalue()
