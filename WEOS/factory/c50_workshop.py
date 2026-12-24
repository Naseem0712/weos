"""Workshop-only sizing for owner-supplied C40/C50 profile sets."""
from collections.abc import Mapping
from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache
import json
from pathlib import Path

from WEOS.factory.layout_options import casement_panel_subdivision

SERIES = "50mm_casement_prestige"
C40_SERIES = "40mm_casement_standard"
RULE_FILES = {SERIES: "workshop_20700.json", C40_SERIES: "workshop_20519.json"}


@lru_cache(maxsize=2)
def _rules(series):
    p = Path(__file__).resolve().parents[1] / "products" / series / "rules" / RULE_FILES[series]
    return json.loads(p.read_text())


def _num(value):
    n = Decimal(str(value))
    if not n.is_finite():
        raise ValueError("Non-finite dimension.")
    return n


def _out(value, places="0.01"):
    return float(value.quantize(Decimal(places), rounding=ROUND_HALF_UP))


def _sizes(entries, field, clear, face):
    available = clear - face * (len(entries) - 1)
    alternate = {"widthMm": "width_mm", "heightMm": "height_mm"}[field]
    explicit = [e.get(field, e.get(alternate)) if isinstance(e, Mapping) else None for e in entries]
    vals = [_num(v) if v not in (None, "", 0, "0") else None for v in explicit]
    if available <= 0 or any(v is not None and v <= 0 for v in vals):
        raise ValueError("Opening is too small for the selected divisions.")
    specified = sum((v for v in vals if v is not None), Decimal(0))
    missing = vals.count(None)
    if not missing:
        # Canvas stores nominal panel widths/heights, which may include the
        # previous schematic frame. Keep split proportions in the true opening.
        return [v * available / specified for v in vals]
    if specified >= available:
        raise ValueError("Entered bay dimensions exceed the actual clear opening.")
    return [v if v is not None else (available - specified) / missing for v in vals]


def workshop_series(line):
    from WEOS.factory.quote_item_snapshot import product_id_of

    if not isinstance(line, Mapping):
        return None
    opts = line.get("options") if isinstance(line.get("options"), Mapping) else {}
    series = str(line.get("sectionSeries") or opts.get("sectionSeries") or product_id_of(line) or "").lower()
    return series if series in RULE_FILES else None


def build_c50_workshop_plan(line):
    """Retain the old C50-only entry point for callers outside shared reports."""
    return build_casement_workshop_plan(line) if workshop_series(line) == SERIES else None


def build_casement_workshop_plan(line, *, mixed_host=False):
    """Return None for other series, or a versioned plan for the workshop.

    Quote W/H are finished, outside-of-frame sizes. Nothing is deducted for
    installation. A divider's computed clear span is its finished saw length.
    """
    from WEOS.factory.design_cost import _resolve_casement_layout_from_line, _window_unit_weight
    from WEOS.factory.glass_catalogue import get_glass
    from WEOS.factory.layout_options import normalize_fixed_shutters

    series = workshop_series(line)
    if not series:
        return None
    opts = line.get("options") if isinstance(line.get("options"), Mapping) else {}
    cfg = _rules(series)
    model = cfg.get("label") or "C50"
    profiles = " / ".join(cfg[k]["section"] for k in ("frame", "leaf", "mullion", "bead"))
    result = {"profileSet": f"{model}: {profiles}", "seriesId": series, "cuts": [], "panes": [], "checks": [], "state": "hold"}
    sliding_bays = []
    cuts, panes, checks = result["cuts"], result["panes"], result["checks"]
    face = _num(cfg["mullion"]["faceMm"])
    edge = _num(cfg["frame"]["faceMm"])
    def cut(key, label, size, qty, use, joint, *, span=False):
        profile = cfg[key]
        if size <= 0:
            raise ValueError(f"{label}: insufficient room for a cut.")
        length = _out(size)
        name = {"frame": "Outer frame", "leaf": "Door sash", "mullion": "Mullion / transom", "bead": "Glass clip"}[key]
        if key == "bead":
            name += " (" + result["glazingUnit"] + ")"
        cuts.append({"name": profile.get("label") or f"{profile['section']} {name}", "sectionId": profile["section"], "seriesId": series,
                     "sides": label, "use": use, "qty": qty, "pcs": qty, "unit": "RM",
                     "lengthM": None if span else length / 1000, "clearSpanMm": length if span else None,
                     "ends": joint, "weightKgPerM": round(profile["kgPer12Ft"] / 3.6576, 4)})

    try:
        W, H = _num(line.get("width")), _num(line.get("height"))
        if min(W, H) <= 2 * edge:
            raise ValueError("Finished frame dimensions are too small.")
        system = str(line.get("system") or opts.get("system") or "casement").lower().replace("-", "_")
        if system not in {"casement", "openable", "fixed", "fix", "top_hung", "tophung", "door", "side_hung", "side_swing"}:
            raise ValueError(f"This operating system is not covered by the {model} workshop rule.")
        layout = _resolve_casement_layout_from_line(line, width_mm=float(W), height_mm=float(H)) or {}
        override_keys = ("frameVariant", "outerFrameType", "frameType", "mullionSize", "doorSize")
        values = [str(obj.get(k)).strip().lower() for obj in (line, opts, layout)
                  for k in override_keys if obj.get(k)]
        if any("grill" in x or "threshold" in x or x == "no_bottom" for x in values):
            raise ValueError(f"An alternate {model} outer frame or threshold was selected. The supplied profile set does not apply.")
        # Raw quote lines have a catalogue ID in "glass", but calculated
        # project rows use that field for the pane schedule. Their original
        # selection lives in options.glass; never stringify a pane list.
        glass = next((value.strip() for value in
                      (line.get("glass"), opts.get("glass"), line.get("glassName"))
                      if isinstance(value, str) and value.strip()), "")
        glass_makeup = str(line.get("glassMakeup") or opts.get("glassMakeup") or "")
        if not glass.strip():
            raise ValueError("Select the glass specification before issuing cuts.")
        try:
            catalogue_makeup = str(get_glass(glass).get("makeup") or "")
        except (OSError, KeyError, TypeError, ValueError):
            catalogue_makeup = ""
        double = any(x in (glass + " " + glass_makeup + " " + catalogue_makeup).lower()
                     for x in ("dgu", "double", "igu", "insulated"))
        result["glazingUnit"] = "DGU" if double else "SGU"
        if double and cfg.get("dguLeaf"):
            cfg = {**cfg, "leaf": cfg["dguLeaf"], "bead": cfg["dguBead"]}
            profiles = " / ".join(cfg[k].get("label") or cfg[k]["section"] for k in ("frame", "leaf", "mullion", "bead"))
            result["profileSet"] = f"{model}: {profiles}"
        add = _num(cfg["leaf"]["additionPerEdgeMm"])
        leaf_edge = _num(cfg["leaf"]["faceMm"]) + _num(cfg["leaf"]["collarMm"])
        bead_raw = cfg["bead"].get("endDeductionMm")
        bead_end = _num(bead_raw) if bead_raw is not None else None
        clearance = _num(opts.get("glassClearancePerEdgeMm", line.get("glassClearancePerEdgeMm", cfg["glassClearancePerEdgeMm"])))
        if clearance < 0 or clearance > 15:
            raise ValueError("Check glass clearance per edge.")
        bands = layout.get("bands") or ({"panels": layout.get("panels")},)
        if not isinstance(bands, (list, tuple)) or any(not isinstance(b, Mapping) or
                (b.get("panels") and not isinstance(b["panels"], (list, tuple))) for b in bands):
            raise ValueError(f"The {model} bay layout is invalid.")
        default_role = {"fix": "fix", "fixed": "fix", "tophung": "top_hung", "top_hung": "top_hung", "door": "door"}.get(system, "openable")
        # Legacy number-only layouts create generic openable bays. Explicit
        # band or handle roles still take priority.
        explicit_roles = any(line.get(k) or opts.get(k) for k in ("casementLayout", "casementPanels", "handleOverrides"))
        legacy_fixed = line.get("fixShutters") or opts.get("fixShutters")
        flat_count = sum(len(b.get("panels") or [None]) for b in bands)
        fixed_indices = set(normalize_fixed_shutters(legacy_fixed, flat_count)) if not explicit_roles else set()
        flat_index = 0
        widths, heights = W - 2 * edge, H - 2 * edge
        band_heights = _sizes(bands, "heightMm", heights, face)
        cut("frame", "Outer vertical", H, 2, "outer_frame", "45° / 45°; long points")
        cut("frame", "Outer horizontal", W, 2, "outer_frame", "45° / 45°; long points")

        def divider(label, span):
            # The parent bay has already removed the outer/mullion face at
            # each boundary. No second face or engagement deduction applies.
            cut("mullion", label, span, 1, "mullion", "Butt joint; cut to inner span")

        def bay(panel, w, h, label):
            role = str(panel.get("role") or default_role).lower().strip().replace("-", "_").replace(" ", "_")
            if not explicit_roles and role != "fix":
                role = default_role
            clipless = False
            if role in ("fix", "fixed"):
                pocket_w, pocket_h = w, h
            elif role in ("openable", "casement", "door", "top_hung", "tophung", "top", "side_hung", "side_swing"):
                clipless = cfg["leaf"].get("cliplessSgu") and not double
                sash_w = _num(_out(w + 2 * add, "1"))
                sash_h = _num(_out(h + 2 * add, "1"))
                cut("leaf", f"{label} sash vertical", sash_h, 2, "door", "45° / 45°; long points")
                cut("leaf", f"{label} sash horizontal", sash_w, 2, "door", "45° / 45°; long points")
                pocket_w, pocket_h = sash_w - 2 * leaf_edge, sash_h - 2 * leaf_edge
            else:
                raise ValueError(f"{label}: {role} needs a different fabrication rule.")
            bite = _num(cfg["leaf"]["glassBiteMm"]) if clipless else Decimal(0)
            gw, gh = pocket_w + 2 * bite - 2 * clearance, pocket_h + 2 * bite - 2 * clearance
            if min(pocket_w, pocket_h, gw, gh) <= 0 or (not clipless and bead_end is not None and pocket_w <= 2 * bead_end):
                raise ValueError(f"{label}: insufficient room for glass or clips.")
            if not clipless:
                cut("bead", f"{label} clip vertical", pocket_h, 2, "glass_clip", "90° / 90°")
                if bead_end is None:
                    cut("bead", f"{label} clip horizontal", pocket_w, 2, "glass_clip", "Pocket span only; verify clip end deduction", span=True)
                    msg = f"{cfg['bead']['section']} horizontal clip lengths are on hold pending confirmation of the cut-face deduction."
                    if msg not in checks:
                        checks.append(msg)
                else:
                    cut("bead", f"{label} clip horizontal", pocket_w - 2 * bead_end, 2, "glass_clip",
                        f"90° / 90°; −{2 * bead_end:.2f} mm")
            panes.append(dict(position=f"{label} ({role})", widthMm=_out(gw, "1"), heightMm=_out(gh, "1"), qty=1))

        def sized_bay(panel, x, y, w, h, label):
            role = str(panel.get("role") or "").lower().strip()
            if min(w, h) <= 0:
                raise ValueError(f"{label}: insufficient room after the mullion deduction.")
            if mixed_host and role in ("sliding", "slider", "slide"):
                sliding_bays.append({**panel, "position": label, "xMm": _out(x), "yMm": _out(y),
                                     "widthMm": _out(w), "heightMm": _out(h)})
            else:
                other = str(panel.get("profileSeries") or panel.get("fixedSeries") or series).lower()
                if other != series:
                    raise ValueError(f"{label}: mixed profile series needs its own cut rules.")
                bay(panel, w, h, label)

        top = H - edge
        for i, (band, h) in enumerate(zip(bands, band_heights), 1):
            y = top - h
            top = y - face
            left = edge
            if i > 1:
                divider(f"Transom before row {i}", widths)
            panels = band.get("panels") or [{"role": default_role}]
            for j, (raw, w) in enumerate(zip(panels, _sizes(panels, "widthMm", widths, face)), 1):
                p = dict(raw) if isinstance(raw, Mapping) else {"role": raw}
                if flat_index in fixed_indices:
                    p["role"] = "fix"
                flat_index += 1
                label = f"R{i}P{j}"
                x = left
                left += w + face
                if j > 1:
                    divider(f"{label} left mullion", h)
                split = casement_panel_subdivision(p)
                if split:
                    axis = split["axis"]
                    divider(f"{label} local {'mullion' if axis == 'vertical' else 'transom'}", h if axis == "vertical" else w)
                    ratio = _num(split.get("firstRatio", .5))
                    first_w, first_h = ((w-face)*ratio if axis=="vertical" else w), ((h-face)*ratio if axis=="horizontal" else h)
                    second_w = w-face-first_w if axis=="vertical" else w
                    second_h = h-face-first_h if axis=="horizontal" else h
                    for k, child in enumerate(split["children"], 1):
                        cw, ch = (first_w, first_h) if k==1 else (second_w,second_h)
                        cx = x + (first_w + face if axis == "vertical" and k == 2 else 0)
                        cy = y + (second_h + face if axis == "horizontal" and k == 1 else 0)
                        sized_bay(child, cx, cy, cw, ch, f"{label}.{k}")
                else:
                    sized_bay(p, x, y, w, h, label)
        if values or any(p.get("doorSize") or p.get("mullionSize") for band in bands for p in (band.get("panels") or []) if isinstance(p, Mapping)):
            checks.append(f"Sizes are for the printed {model} profile set only, not for a generic Slim/Big substitute. Confirm section IDs against the job.")
        if sliding_bays:
            result["slidingBays"] = sliding_bays
        result.update(state="review" if checks else "sized", glassClearancePerEdgeMm=float(clearance),
                      openingWidthMm=_out(widths), openingHeightMm=_out(heights),
                      glassKgPerWindow=_window_unit_weight([], panes, glass, estimated=False).get("glassKg"))
    except (ArithmeticError, TypeError, ValueError) as exc:
        return {**result, "cuts": [], "panes": [], "checks": [str(exc) or "Check C50 opening and input measurements."]}
    return result


# The owner confirmed both actual stock lengths for these exact workshop sets.
# 12 ft is not interchangeable with a 3m bar or a generic 5850mm profile.
WORKSHOP_STOCK_FT = (12, 16)
WORKSHOP_KERF_MM = Decimal("3")


def _stock_preference(line):
    opts = line.get("options") if isinstance(line.get("options"), Mapping) else {}
    raw = line.get("workshopStockLengthFt", opts.get("workshopStockLengthFt"))
    if raw in (None, "", "auto", "mixed"):
        return WORKSHOP_STOCK_FT
    try:
        length = _num(raw)
        if length in WORKSHOP_STOCK_FT:
            return (int(length),)
    except Exception:
        pass
    return ()


def _fit_workshop_bars(cuts, allowed):
    """Deterministic best-fit-decreasing candidates; pick least purchased length.

    The physical plan reserves a 3mm saw kerf per cut and never splits a member.
    Compare shortest-first, longest-first (shrink to confirmed short stock when
    possible), and a limited look-ahead mixed strategy. This is a practical
    nesting estimate, not a claim of globally optimal bin packing.
    """
    sizes = tuple(Decimal(ft) * Decimal("304.8") for ft in allowed)
    def permitted(p):
        return tuple(s for s in sizes if s / Decimal("304.8") in p.get("allowedStockFt", allowed))
    # Constrained selections first; automatic cuts can share compatible stock
    # with explicit 12/16 selections without producing duplicate purchase rows.
    pieces = sorted(cuts, key=lambda x: (len(permitted(x)), -x["lengthMm"], x["lineId"]))
    if not sizes or any(not permitted(p) or p["lengthMm"] + WORKSHOP_KERF_MM > permitted(p)[-1] for p in pieces):
        return None

    def candidate(mode):
        bars = []
        for idx, p in enumerate(pieces):
            need = p["lengthMm"] + WORKSHOP_KERF_MM
            choices = [(b["remainingMm"] - need, n) for n, b in enumerate(bars)
                       if b["remainingMm"] >= need and b["stockMm"] in permitted(p)]
            if choices:
                b = bars[min(choices)[1]]
            else:
                valid = [s for s in permitted(p) if s >= need]
                size = valid[0] if mode == "short" else valid[-1]
                if mode == "lookahead" and len(valid) > 1:
                    # Use the longer bar if a remaining cut would fit only in it.
                    size = valid[-1] if any(valid[-1] in permitted(z) and
                                               valid[0] < need + z["lengthMm"] + WORKSHOP_KERF_MM <= valid[-1]
                                               for z in pieces[idx+1:idx+25]) else valid[0]
                b = {"stockMm": size, "remainingMm": size, "cuts": []}
                bars.append(b)
            b["cuts"].append(p)
            b["remainingMm"] -= need
        # No phantom long bar when the exact assigned cuts fit short stock.
        for b in bars:
            consumed = b["stockMm"] - b["remainingMm"]
            size = next(s for s in sizes if s >= consumed and all(s in permitted(p) for p in b["cuts"]))
            b["stockMm"], b["remainingMm"] = size, size - consumed
        return bars

    return min((candidate(k) for k in ("short","long","lookahead")),
               key=lambda bars: (sum(b["stockMm"] for b in bars), len(bars)))


def plan_casement_workshop_stock(rows, lines):
    """Exact workshop stock only, grouped by section SKU and compatible finish.

    Geometry review stock counts are explicitly tentative; never release a bar
    from a group sharing reviewed or held geometry. The commercial quote nest
    is independent and must not be replaced or repriced here.
    """
    from collections import defaultdict
    groups = defaultdict(list)
    output = []
    for row, line in zip(rows, lines):
        plan = row.get("c50CutPlan")
        if not plan:
            continue
        row["stockPlanPending"] = True
        allowed = _stock_preference(line)
        if not allowed:
            row["procurementIssues"].append("Choose workshop stock length 12 ft, 16 ft, or mixed.")
            continue
        if not plan.get("cuts"):
            row["procurementIssues"].append("Exact workshop stock pending verified cuts.")
            continue
        try:
            qty = _num(row.get("qty") or 1)
            if qty <= 0 or qty != qty.to_integral_value():
                raise ValueError("Workshop stock requires whole opening quantities.")
            pending = plan.get("state") != "sized" or row.get("geometryVerified") is not True
            staged = []
            for c in plan["cuts"]:
                if not c.get("sectionId") or not c.get("lengthM") or not c.get("weightKgPerM"):
                    raise ValueError("Workshop section, cutting length or weight is not verified.")
                length = _num(c["lengthM"]) * 1000
                count = _num(c.get("pcs") or c.get("qty")) * qty
                if length <= 0 or count <= 0 or count != count.to_integral_value():
                    raise ValueError("Workshop cut dimensions or quantity are invalid.")
                key = (plan["seriesId"], str(c["sectionId"]),
                       str(row.get("colourId") or ""), str(row.get("finishFamily") or ""),
                       str(row.get("coatingBrand") or ""))
                name = str(c.get("name") or c["sectionId"]).replace(" (SGU)", "").replace(" (DGU)", "")
                staged.append((key, dict(lengthMm=length, weightKgPerM=_num(c["weightKgPerM"]), name=name,
                                         lineId=str(row.get("lineId") or row.get("serial") or ""),
                                         label=c.get("sides"), row=row, tentative=pending,
                                         allowedStockFt=allowed), int(count)))
            for key, cut, count in staged:
                groups[key].extend([cut] * count)
            row["stockPlanPending"] = pending
        except (ValueError, TypeError, ArithmeticError) as exc:
            row["procurementIssues"].append(str(exc))
    for key, cuts in groups.items():
        series, sku, colour, finish, brand = key
        name = cuts[0]["name"]
        allowed = tuple(sorted({s for cut in cuts for s in cut["allowedStockFt"]}))
        involved = {id(p["row"]): p["row"] for p in cuts}
        bars = _fit_workshop_bars(cuts, allowed)
        if bars is None:
            for row in involved.values():
                row["stockPlanPending"] = True
                bad = next(c for c in cuts if c["lengthMm"] + WORKSHOP_KERF_MM >
                           Decimal(max(c["allowedStockFt"])) * Decimal("304.8"))
                row["procurementIssues"].append(f"{sku}: {bad['lengthMm']:g} mm member plus kerf does not fit selected {max(bad['allowedStockFt'])} ft stock.")
            continue
        held = any(c["tentative"] for c in cuts)
        if held:
            for row in involved.values():
                row["stockPlanPending"] = True
        by_size = defaultdict(list)
        for b in bars:
            by_size[b["stockMm"]].append(b)
        for size, batch in sorted(by_size.items()):
            n = len(batch)
            net = sum(c["lengthMm"] for b in batch for c in b["cuts"])
            used_kg = sum(c["lengthMm"] / 1000 * c["weightKgPerM"] for b in batch for c in b["cuts"])
            purchase_kg = size / 1000 * n * cuts[0]["weightKgPerM"]
            remaining = sum(b["remainingMm"] for b in batch)
            output.append(dict(key=f"{series}|{sku}|{colour}", seriesId=series, sectionId=sku,
                               sectionName=name, profileFamily="casement", colour=colour,
                               finishFamily=finish, coatingBrand=brand, source="exact-workshop",
                               stdLengthM=float(size / 1000), stdLengthFt=float(size / Decimal("304.8")),
                               allowedStockFt=list(allowed), bars=None if held else n,
                               proposedBars=n if held else None, buyBlocked=held,
                               usedKg=_out(used_kg), purchaseKg=None if held else _out(purchase_kg),
                               proposedPurchaseKg=_out(purchase_kg) if held else None,
                               purchasedMetres=None if held else float(size*n/1000),
                               proposedPurchasedMetres=float(size*n/1000) if held else None,
                               balanceMetres=None if held else float(remaining/1000),
                               proposedBalanceMetres=float(remaining/1000) if held else None,
                               netCutMetres=float(net/1000), kerfMm=float(WORKSHOP_KERF_MM),
                               barCuts=[dict(cuts=[dict(lengthMm=float(p["lengthMm"]),lineId=p["lineId"],
                                                       label=p["label"]) for p in b["cuts"]],
                                             remainingMm=float(b["remainingMm"])) for b in batch]))
    return output
