"""Workshop-only sizing for the specific owner-confirmed C50 20700 profile set."""
from collections.abc import Mapping
from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache
import json
from pathlib import Path

from WEOS.factory.layout_options import casement_panel_subdivision

SERIES = "50mm_casement_prestige"


@lru_cache(maxsize=1)
def _rules():
    p = Path(__file__).resolve().parents[1] / "products" / SERIES / "rules" / "workshop_20700.json"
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
        raise ValueError("Entered bay dimensions exceed the C50 clear opening.")
    return [v if v is not None else (available - specified) / missing for v in vals]


def is_c50_workshop_line(line):
    from WEOS.factory.quote_item_snapshot import product_id_of

    if not isinstance(line, Mapping):
        return False
    opts = line.get("options") if isinstance(line.get("options"), Mapping) else {}
    return str(line.get("sectionSeries") or opts.get("sectionSeries") or product_id_of(line) or "").lower() == SERIES


def build_c50_workshop_plan(line):
    """Return None for other series, or a versioned plan for the workshop.

    Quote W/H are finished, outside-of-frame sizes. Nothing is deducted for
    installation. Divider spans are clear spans, never unconfirmed saw lengths.
    """
    from WEOS.factory.design_cost import _resolve_casement_layout_from_line, _window_unit_weight
    from WEOS.factory.glass_catalogue import get_glass
    from WEOS.factory.layout_options import normalize_fixed_shutters

    if not is_c50_workshop_line(line):
        return None
    opts = line.get("options") if isinstance(line.get("options"), Mapping) else {}
    cfg = _rules()
    result = {"profileSet": "C50 / 20700", "cuts": [], "panes": [], "checks": [], "state": "hold"}
    cuts, panes, checks = result["cuts"], result["panes"], result["checks"]
    face = _num(cfg["mullion"]["faceMm"])
    edge = _num(cfg["frame"]["faceMm"])
    add = _num(cfg["leaf"]["additionPerEdgeMm"])
    leaf_edge = _num(cfg["leaf"]["faceMm"]) + _num(cfg["leaf"]["collarMm"])
    bead_end = _num(cfg["bead"]["endDeductionMm"])

    def cut(key, label, size, qty, use, joint, *, span=False):
        profile = cfg[key]
        if size <= 0:
            raise ValueError(f"{label}: insufficient room for a cut.")
        length = _out(size)
        name = {"frame": "Outer frame", "leaf": "Door sash", "mullion": "Mullion / transom", "bead": "Glass clip"}[key]
        if key == "bead":
            name += " (" + result["glazingUnit"] + ")"
        cuts.append({"name": f"{profile['section']} {name}", "sectionId": profile["section"], "seriesId": SERIES,
                     "sides": label, "use": use, "qty": qty, "pcs": qty, "unit": "RM",
                     "lengthM": None if span else length / 1000, "clearSpanMm": length if span else None,
                     "ends": joint, "weightKgPerM": round(profile["kgPer12Ft"] / 3.6576, 4)})

    try:
        W, H = _num(line.get("width")), _num(line.get("height"))
        if min(W, H) <= 2 * edge:
            raise ValueError("Finished frame dimensions are too small.")
        system = str(line.get("system") or opts.get("system") or "casement").lower().replace("-", "_")
        if system not in {"casement", "openable", "fixed", "fix", "top_hung", "tophung", "door", "side_hung", "side_swing"}:
            raise ValueError("This operating system is not covered by the C50 20700 workshop rule.")
        layout = _resolve_casement_layout_from_line(line, width_mm=float(W), height_mm=float(H)) or {}
        override_keys = ("frameVariant", "outerFrameType", "frameType", "mullionSize", "doorSize")
        values = [str(obj.get(k)).strip().lower() for obj in (line, opts, layout)
                  for k in override_keys if obj.get(k)]
        if any("grill" in x or "threshold" in x or x == "no_bottom" for x in values):
            raise ValueError("An alternate C50 outer frame or threshold was selected. The 20700 rule does not apply.")
        glass = str(line.get("glass") or line.get("glassName") or opts.get("glass") or "")
        glass_makeup = str(line.get("glassMakeup") or opts.get("glassMakeup") or "")
        if not glass.strip():
            raise ValueError("Select the glass specification before issuing cuts.")
        try:
            catalogue_makeup = str(get_glass(glass).get("makeup") or "")
        except (FileNotFoundError, KeyError, TypeError, ValueError):
            catalogue_makeup = ""
        double = any(x in (glass + " " + glass_makeup + " " + catalogue_makeup).lower()
                     for x in ("dgu", "double", "igu", "insulated"))
        result["glazingUnit"] = "DGU" if double else "SGU"
        clearance = _num(opts.get("glassClearancePerEdgeMm", line.get("glassClearancePerEdgeMm", cfg["glassClearancePerEdgeMm"])))
        if clearance < 0 or clearance > 15:
            raise ValueError("Check glass clearance per edge.")
        bands = layout.get("bands") or ({"panels": layout.get("panels")},)
        if not isinstance(bands, (list, tuple)) or any(not isinstance(b, Mapping) or
                (b.get("panels") and not isinstance(b["panels"], (list, tuple))) for b in bands):
            raise ValueError("The C50 bay layout is invalid.")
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
            cut("mullion", label, span, 1, "mullion", "Clear span only; verify end engagement / notch", span=True)

        def bay(panel, w, h, label):
            role = str(panel.get("role") or default_role).lower().strip().replace("-", "_").replace(" ", "_")
            if not explicit_roles and role != "fix":
                role = default_role
            if role in ("fix", "fixed"):
                pocket_w, pocket_h = w, h
            elif role in ("openable", "casement", "door", "top_hung", "tophung", "top", "side_hung", "side_swing"):
                sash_w = _num(_out(w + 2 * add, "1"))
                sash_h = _num(_out(h + 2 * add, "1"))
                cut("leaf", f"{label} sash vertical", sash_h, 2, "door", "45° / 45°; long points")
                cut("leaf", f"{label} sash horizontal", sash_w, 2, "door", "45° / 45°; long points")
                pocket_w, pocket_h = sash_w - 2 * leaf_edge, sash_h - 2 * leaf_edge
            else:
                raise ValueError(f"{label}: {role} needs a different fabrication rule.")
            gw, gh = pocket_w - 2 * clearance, pocket_h - 2 * clearance
            if min(gw, gh) <= 0 or pocket_w <= 2 * bead_end:
                raise ValueError(f"{label}: insufficient room for glass and 20704 clips.")
            cut("bead", f"{label} clip vertical", pocket_h, 2, "glass_clip", "90° / 90°")
            cut("bead", f"{label} clip horizontal", pocket_w - 2 * bead_end, 2, "glass_clip", "90° / 90°; −41.60 mm")
            panes.append(dict(position=f"{label} ({role})", widthMm=_out(gw, "1"), heightMm=_out(gh, "1"), qty=1))

        for i, (band, h) in enumerate(zip(bands, band_heights), 1):
            if i > 1:
                divider(f"Transom before row {i}", widths)
            panels = band.get("panels") or [{"role": default_role}]
            for j, (raw, w) in enumerate(zip(panels, _sizes(panels, "widthMm", widths, face)), 1):
                p = dict(raw) if isinstance(raw, Mapping) else {"role": raw}
                if flat_index in fixed_indices:
                    p["role"] = "fix"
                flat_index += 1
                label = f"R{i}P{j}"
                if j > 1:
                    divider(f"{label} left mullion", h)
                other = str(p.get("profileSeries") or p.get("fixedSeries") or SERIES).lower()
                if other != SERIES:
                    raise ValueError(f"{label}: mixed profile series needs its own cut rules.")
                split = casement_panel_subdivision(p)
                if split:
                    axis = split["axis"]
                    divider(f"{label} local {'mullion' if axis == 'vertical' else 'transom'}", h if axis == "vertical" else w)
                    cw = (w - face) / 2 if axis == "vertical" else w
                    ch = (h - face) / 2 if axis == "horizontal" else h
                    for k, child in enumerate(split["children"], 1):
                        bay(child, cw, ch, f"{label}.{k}")
                else:
                    bay(p, w, h, label)
        if values or any(p.get("doorSize") or p.get("mullionSize") for band in bands for p in (band.get("panels") or []) if isinstance(p, Mapping)):
            checks.append("Sizes are for the printed 20700/20701/20702/20704 set only, not for a generic Slim/Big substitute. Confirm section IDs against the job.")
        if any(p.get("clearSpanMm") is not None for p in cuts):
            checks.append("20702 rows show clear spans only. Confirm end engagement and machining before sawing mullions/transoms.")
        result.update(state="review" if checks else "sized", glassClearancePerEdgeMm=float(clearance),
                      openingWidthMm=_out(widths), openingHeightMm=_out(heights),
                      glassKgPerWindow=_window_unit_weight([], panes, glass, estimated=False).get("glassKg"))
    except (ArithmeticError, TypeError, ValueError) as exc:
        return {**result, "cuts": [], "panes": [], "checks": [str(exc) or "Check C50 opening and input measurements."]}
    return result
