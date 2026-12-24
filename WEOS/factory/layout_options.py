"""Layout options — partitions (fix panels), mesh, track-count resolution."""

from __future__ import annotations

from math import isfinite
from typing import Any, Mapping, Sequence


def normalize_partitions(raw: Any) -> list[dict[str, Any]]:
    """Return cleaned partition list: [{side, sizeMm, role}]."""
    if not raw:
        return []
    items = raw if isinstance(raw, (list, tuple)) else [raw]
    out: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, Mapping):
            continue
        side = str(item.get("side") or "").strip().lower()
        if side not in ("top", "bottom", "left", "right"):
            continue
        try:
            size = float(item.get("sizeMm") or item.get("size_mm") or item.get("size") or 0)
        except (TypeError, ValueError):
            size = 0.0
        if not isfinite(size) or size <= 0:
            continue
        role = str(item.get("role") or "fix").strip().lower() or "fix"
        part = {"side": side, "sizeMm": round(size, 1), "role": role}
        series = str(item.get("profileSeries") or item.get("sectionSeries") or item.get("fixedSeries") or "").strip()
        if series:
            part["profileSeries"] = series
        connector = item.get("connector")
        if isinstance(connector, Mapping):
            part["connector"] = {k: connector[k] for k in ("sectionId", "id", "faceMm", "depthMm", "ratePerM", "weightKgPerM", "stockLengthMm") if k in connector}
        if item.get("connectorSectionId"):
            part.setdefault("connector", {})["sectionId"] = str(item["connectorSectionId"])
        out.append(part)
    return out


def partition_sizes(partitions: Sequence[Mapping[str, Any]] | None) -> dict[str, float]:
    sizes = {"top": 0.0, "bottom": 0.0, "left": 0.0, "right": 0.0}
    for p in normalize_partitions(partitions):
        sizes[str(p["side"])] = float(sizes.get(str(p["side"]), 0.0)) + float(p["sizeMm"])
    return sizes


def external_fixed_modules(width_mm: float, height_mm: float, partitions: Any) -> dict[str, Any]:
    """Independent modules; coordinates measured from opening bottom-left.

    Top/bottom span the full opening. Sides span the height left between them.
    A selected connector's slim face is taken only from the fixed module.
    """
    W, H = float(width_mm), float(height_mm)
    fixed = [p for p in normalize_partitions(partitions) if p["role"] in {"fix", "fixed"}]
    if len({p["side"] for p in fixed}) < len(fixed):
        raise ValueError("Choose only one external fixed panel per side.")
    sizes = partition_sizes(fixed)
    L, R, B, T = (sizes[k] for k in ("left", "right", "bottom", "top"))
    if not (isfinite(W) and isfinite(H) and W > L + R and H > B + T):
        raise ValueError("External fixed panels leave no room for the main module.")

    def rect(x0, y0, x1, y1):
        return {"x0": x0, "y0": y0, "x1": x1, "y1": y1, "xMm": x0, "yMm": y0,
                "widthMm": round(x1 - x0, 6), "heightMm": round(y1 - y0, 6)}

    boxes = {"top": (0, H-T, W, H), "bottom": (0, 0, W, B),
             "left": (0, B, L, H-T), "right": (W-R, B, W, H-T)}
    out = []
    for p in fixed:
        side = p["side"]
        x0, y0, x1, y1 = boxes[side]
        box = rect(x0, y0, x1, y1)
        connector = p.get("connector") or {}
        if connector.get("faceMm") is not None:
            try:
                face = float(connector["faceMm"])
            except (TypeError, ValueError):
                raise ValueError("Invalid interface connector face.") from None
            if not (isfinite(face) and 0 < face < p["sizeMm"]):
                raise ValueError("Interface connector face must fit within the fixed panel.")
            if side == "top":
                band, box = rect(x0, y0, x1, y0+face), rect(x0, y0+face, x1, y1)
            elif side == "bottom":
                band, box = rect(x0, y1-face, x1, y1), rect(x0, y0, x1, y1-face)
            elif side == "left":
                band, box = rect(x1-face, y0, x1, y1), rect(x0, y0, x1-face, y1)
            else:
                band, box = rect(x0, y0, x0+face, y1), rect(x0+face, y0, x1, y1)
            p = {**p, "connector": {**connector, **band, "lengthMm": max(
                band["widthMm"] if side in ("top", "bottom") else band["heightMm"], 0)}}
        out.append({**p, **box, "nominal": rect(*boxes[side])})
    return {"main": rect(L, B, W-R, H-T), "fixed": out}


def _casement_role(raw: Any) -> str:
    t = str(raw or "").strip().lower().replace("-", "_").replace(" ", "_")
    if t in ("fix", "fixed"):
        return "fix"
    if t in ("top_hung", "tophung", "top"):
        return "top_hung"
    if t in ("door", "doors", "side_hung_door", "casement_door"):
        return "door"
    if t in ("sliding", "slider", "slide"):
        return "sliding"
    return "openable"


def _casement_side(raw: Any, role: str) -> str:
    if role in ("fix", "sliding"):
        return "none"
    if role == "top_hung":
        return "bottom"
    t = str(raw or "").strip().lower()
    return "left" if t == "left" else "right"


def _panel_dict(raw: Any, *, index: int = 0) -> dict[str, Any]:
    if isinstance(raw, Mapping):
        role = _casement_role(raw.get("role"))
        side = _casement_side(raw.get("handleSide") or raw.get("side"), role)
        w_raw = raw.get("widthMm", raw.get("width_mm"))
        try:
            w = float(w_raw) if w_raw is not None and str(w_raw).strip() != "" else None
        except (TypeError, ValueError):
            w = None
        panel = {
            "index": index,
            "role": role,
            "handleSide": side,
            "side": side,
            "widthMm": w if w and w > 0 else None,
            "doorSize": raw.get("doorSize"),
        }
        split = casement_panel_subdivision(raw)
        if split:
            panel["subdivision"] = split
        return panel
    role = _casement_role(raw)
    side = _casement_side(None, role)
    return {"index": index, "role": role, "handleSide": side, "side": side, "widthMm": None}


def casement_panel_subdivision(panel: Any) -> dict[str, Any] | None:
    """One local split per bay, retaining dedicated sliding child setup."""
    split = panel.get("subdivision") if isinstance(panel, Mapping) else None
    if not isinstance(split, Mapping) or split.get("axis") not in ("vertical", "horizontal"):
        return None
    children = split.get("children")
    if not isinstance(children, (list, tuple)) or len(children) != 2:
        return None
    normalized = []
    for raw in children:
        ch = raw if isinstance(raw, Mapping) else {}
        role = _casement_role(ch.get("role"))
        entry = {"role": role if role in ("door", "sliding", "openable", "top_hung") else "fix",
                 "handleSide": "left" if ch.get("handleSide") == "left" else "right"}
        if role == "sliding":
            if ch.get("profileSeries"):
                entry["profileSeries"] = ch["profileSeries"]
            if isinstance(ch.get("sliding"), Mapping):
                entry["sliding"] = dict(ch["sliding"])
        normalized.append(entry)
    try:
        ratio = float(split.get("firstRatio", .5))
    except (ValueError, TypeError):
        raise ValueError("Invalid local casement division fraction") from None
    if not isfinite(ratio) or not 0 < ratio < 1:
        raise ValueError("Local division fraction must be between 0 and 1")
    return {"axis": split["axis"], "children": normalized,
            **({"firstRatio": ratio} if "firstRatio" in split else {})}


def normalize_casement_bands(
    casement_layout: Any = None,
    casement_panels: Any = None,
    handle_overrides: Any = None,
    *,
    glass_count: int = 1,
) -> list[dict[str, Any]]:
    """Return top→bottom bands: ``[{heightMm, panels:[{role,side,widthMm}]}]``.

    Accepts nested ``casementLayout.bands``, flat ``casementPanels`` (optional
    ``bandIndex`` / ``heightMm``), or ``handleOverrides`` keyed by cell index.
    """
    bands_raw: list[Any] = []
    if isinstance(casement_layout, Mapping):
        raw = casement_layout.get("bands") or casement_layout.get("rows") or casement_layout.get("sections")
        if isinstance(raw, (list, tuple)):
            bands_raw = list(raw)

    if bands_raw:
        out: list[dict[str, Any]] = []
        for bi, band in enumerate(bands_raw[:4]):
            if not isinstance(band, Mapping):
                continue
            h_raw = band.get("heightMm", band.get("height_mm", band.get("height")))
            try:
                h = float(h_raw) if h_raw is not None and str(h_raw).strip() != "" else None
            except (TypeError, ValueError):
                h = None
            panels_in = band.get("panels") or band.get("children") or band.get("cells") or []
            if not isinstance(panels_in, (list, tuple)) or not panels_in:
                panels_in = [{"role": "openable"}]
            panels = [_panel_dict(p, index=i) for i, p in enumerate(list(panels_in)[:4])]
            out.append({
                "index": bi,
                "heightMm": h if h and h > 0 else None,
                "panels": panels,
            })
        if out:
            return out

    # Flat panels / overrides — group by bandIndex when present.
    flat: list[Mapping[str, Any]] = []
    if isinstance(casement_panels, (list, tuple)) and casement_panels:
        for i, p in enumerate(casement_panels):
            if isinstance(p, Mapping):
                flat.append(dict(p))
            else:
                flat.append({"role": p})
            flat[-1].setdefault("index", i)
    elif isinstance(handle_overrides, Mapping) and handle_overrides:
        n = max(int(glass_count or 0), 1)
        keys = []
        for k in handle_overrides.keys():
            try:
                keys.append(int(k))
            except (TypeError, ValueError):
                continue
        if keys:
            n = max(n, max(keys) + 1)
        for i in range(n):
            cfg = handle_overrides.get(i)
            if cfg is None:
                cfg = handle_overrides.get(str(i))
            flat.append(cfg if isinstance(cfg, Mapping) else {"role": "openable"})
            flat[-1] = dict(flat[-1])
            flat[-1]["index"] = i

    if not flat:
        n = max(int(glass_count or 1), 1)
        flat = [{"index": i, "role": "openable"} for i in range(n)]

    by_band: dict[int, list[Mapping[str, Any]]] = {}
    band_heights: dict[int, float | None] = {}
    for i, p in enumerate(flat):
        try:
            bi = int(p.get("bandIndex") if p.get("bandIndex") is not None else p.get("band") or 0)
        except (TypeError, ValueError):
            bi = 0
        bi = max(0, min(3, bi))
        by_band.setdefault(bi, []).append(p)
        h_raw = p.get("heightMm", p.get("height_mm"))
        try:
            h = float(h_raw) if h_raw is not None and str(h_raw).strip() != "" else None
        except (TypeError, ValueError):
            h = None
        if h and h > 0:
            band_heights[bi] = h

    if not by_band:
        by_band[0] = flat

    out_bands: list[dict[str, Any]] = []
    for bi in sorted(by_band.keys())[:4]:
        panels = [_panel_dict(p, index=i) for i, p in enumerate(by_band[bi][:4])]
        if not panels:
            panels = [_panel_dict({"role": "openable"}, index=0)]
        out_bands.append({
            "index": len(out_bands),
            "heightMm": band_heights.get(bi),
            "panels": panels,
        })
    return out_bands or [{"index": 0, "heightMm": None, "panels": [_panel_dict({"role": "openable"}, index=0)]}]


def flatten_casement_panels(bands: Sequence[Mapping[str, Any]] | None) -> list[dict[str, Any]]:
    """Flatten nested bands → casementPanels with bandIndex + heightMm."""
    out: list[dict[str, Any]] = []
    gi = 0
    for bi, band in enumerate(bands or []):
        if not isinstance(band, Mapping):
            continue
        h = band.get("heightMm")
        panels = band.get("panels") or []
        if not isinstance(panels, (list, tuple)):
            continue
        for p in panels:
            parent = _panel_dict(p, index=gi)
            split = casement_panel_subdivision(p)
            for j, child in enumerate(split["children"] if split else [p]):
                cell = _panel_dict(child, index=gi)
                cell["bandIndex"] = bi
                if split and parent.get("widthMm"):
                    ratio = split.get("firstRatio", .5)
                    cell["widthMm"] = parent["widthMm"] * ((ratio if j == 0 else 1-ratio) if split["axis"] == "vertical" else 1)
                if h is not None:
                    ratio = split.get("firstRatio", .5) if split else .5
                    cell["heightMm"] = h * ((ratio if j == 0 else 1-ratio) if split and split["axis"] == "horizontal" else 1)
                out.append(cell)
                gi += 1
    return out


def casement_cell_count(bands: Sequence[Mapping[str, Any]] | None) -> int:
    return sum(2 if casement_panel_subdivision(p) else 1
               for b in (bands or []) if isinstance(b, Mapping) for p in (b.get("panels") or []))


def parse_track_count(name: str | None) -> float | None:
    """Infer track count from catalogue section name (2 / 2.5 / 3 / 4)."""
    if not name:
        return None
    import re

    text = str(name).lower().replace("½", ".5")
    m = re.search(r"(\d+(?:\.\d)?)\s*[-\s]*track", text)
    if m:
        try:
            return float(m.group(1))
        except ValueError:
            return None
    if "2.5" in text or "2,5" in text:
        return 2.5
    return None


def tracks_available_for_series(series: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """List unique track options from a catalogue series document."""
    if not series:
        return []
    seen: set[float] = set()
    out: list[dict[str, Any]] = []
    for sec in series.get("sections") or []:
        usage = str(sec.get("usage") or "")
        if usage not in ("track", "track_horizontal", "track_vertical", "frame"):
            continue
        tc = parse_track_count(sec.get("name") or "")
        if tc is None or tc in seen:
            continue
        seen.add(tc)
        out.append(
            {
                "trackCount": tc,
                "sectionId": sec.get("id"),
                "name": sec.get("name"),
                "depthMm": sec.get("sectionDepthMm"),
                "widthMm": sec.get("widthMm"),
            }
        )
    out.sort(key=lambda x: float(x["trackCount"]))
    return out


def resolve_mesh_track(
    *,
    mesh: bool,
    track_count: float | None = None,
    series: Mapping[str, Any] | None = None,
    prefer: float = 3.0,
) -> dict[str, Any]:
    """
    Mesh is only valid on 2.5-track or 3-track (or higher).
    If mesh is requested on a 2-track selection, auto-shift to an available
    2.5 / 3 track in the same series family (prefer 3 when both exist).
    """
    mesh = bool(mesh)
    available = tracks_available_for_series(series)
    avail_counts = [float(t["trackCount"]) for t in available]

    current = float(track_count) if track_count is not None else (
        avail_counts[0] if avail_counts else 2.0
    )

    mesh_ok = {c for c in (2.5, 3.0, 4.0) if True}  # 2.5+
    shifted = False
    reason = None
    chosen = current
    chosen_sec = None

    def pick_from_available(want: Sequence[float]) -> float | None:
        for w in want:
            if w in avail_counts:
                return w
        # any mesh-capable in catalogue
        mesh_caps = sorted(c for c in avail_counts if c >= 2.5)
        return mesh_caps[0] if mesh_caps else None

    if mesh:
        if current < 2.5:
            # Prefer 3, then 2.5, then whatever mesh-capable exists
            order = [prefer, 3.0, 2.5, 4.0]
            # unique preserve order
            seen: list[float] = []
            for x in order:
                if x not in seen:
                    seen.append(x)
            picked = pick_from_available(seen)
            if picked is None:
                # No catalogue entry — still bump geometry to 3-track for mesh
                picked = 3.0
                reason = "mesh_requires_3_track_default"
            else:
                reason = f"mesh_auto_shift_{current:g}_to_{picked:g}"
            chosen = picked
            shifted = chosen != current
        else:
            chosen = current
            reason = "mesh_ok"
        for t in available:
            if float(t["trackCount"]) == float(chosen):
                chosen_sec = t
                break
    else:
        chosen = current
        for t in available:
            if float(t["trackCount"]) == float(chosen):
                chosen_sec = t
                break

    return {
        "mesh": mesh,
        "trackCount": float(chosen),
        "shifted": shifted,
        "reason": reason,
        "previousTrackCount": float(current),
        "availableTracks": available,
        "trackSection": chosen_sec,
        "meshAllowed": float(chosen) >= 2.5,
    }


def _coerce_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        s = str(value).strip()
        if s == "":
            return None
        return int(round(float(s)))
    except (TypeError, ValueError):
        return None


def validate_sliding_fixed_input(raw: Any, glass_count: Any) -> None:
    """Interactive editor guard only. Legacy read/normalization stays unchanged."""
    if raw is None or raw == "" or (isinstance(raw, str) and not raw.strip()):
        return
    try:
        count = int(glass_count)
        if count <= 0 or float(glass_count) != count:
            raise ValueError
    except (ValueError, TypeError, OverflowError):
        raise ValueError("Enter a valid sliding shutter count.") from None
    items = list(raw) if isinstance(raw, (list, tuple)) else str(raw).replace(";", ",").split(",")
    if not all(str(item).strip().isascii() and str(item).strip().isdigit()
               and 1 <= int(str(item).strip()) <= count for item in items):
        raise ValueError(f"Mark fix requires shutter numbers from 1 to {count}.")


def normalize_fixed_shutters(raw: Any, glass_count: int) -> list[int]:
    """Return sorted, de-duplicated 0-based glass-shutter indices to lock as FIX.

    Accepts a list/tuple, a comma-separated string ("1,3"), or a single value.
    Inputs are treated as 1-based positions (left→right) and clamped to range.
    """
    if raw is None or raw == "":
        return []
    items: list[Any]
    if isinstance(raw, (list, tuple)):
        items = list(raw)
    else:
        items = [p for p in str(raw).replace(";", ",").split(",")]
    out: set[int] = set()
    for it in items:
        n = _coerce_int(it)
        if n is None:
            continue
        idx = n - 1  # UI is 1-based
        if 0 <= idx < int(glass_count):
            out.add(idx)
    return sorted(out)


def parse_sliding_opening(raw: Any) -> tuple[str | None, str | None]:
    """Return ``(mode, side)`` from a UI/API opening string.

    ``mode`` is ``center`` / ``telescopic`` / None (auto).
    ``side`` is ``left`` / ``right`` / None (default right for side opening).
    """
    s = str(raw or "").strip().lower().replace(" ", "_").replace("-", "_")
    if not s or s in ("auto", "default", "none"):
        return None, None
    side = None
    if "left" in s:
        side = "left"
    elif "right" in s:
        side = "right"
    if "center" in s or "centre" in s:
        return "center", side
    if s in ("side", "telescopic", "telescope", "side_opening") or "telescopic" in s or s.startswith("side"):
        return "telescopic", side or "right"
    return None, side


def default_sliding_opening(glass_count: int) -> str:
    """Center opening only for 4 sliding glass shutters; everything else is side."""
    return "center" if int(glass_count or 0) == 4 else "telescopic"


def resolve_sliding_opening(
    raw: Any,
    glass_count: int,
    *,
    explicit: bool = False,
) -> tuple[str, str]:
    """Resolve opening mode + side.

    Stale persisted ``center`` on non-4-panel carts (old even-count auto) is
    treated as auto unless ``explicit`` is set by the UI override.
    Side / telescopic is always honoured (it was never the even-count auto).
    """
    mode, side = parse_sliding_opening(raw)
    g = max(int(glass_count or 0), 1)
    if mode == "telescopic":
        chosen = "telescopic"
    elif mode == "center" and (explicit or g == 4):
        chosen = "center"
    else:
        chosen = default_sliding_opening(g)
    if chosen == "center":
        return chosen, side or "right"
    return chosen, side or "right"


def resolve_shutter_config(
    *,
    glass_count: Any = None,
    mesh_count: Any = None,
    mesh: bool = False,
    track_count: float | None = None,
    fixed_shutters: Any = None,
    opening: str | None = None,
    opening_explicit: bool = False,
    opening_side: str | None = None,
    default_glass: int = 2,
) -> dict[str, Any]:
    """Normalize a flexible sliding configuration.

    Rules:
      - ``glass_count`` >= 1 (defaults to product ``shutterCount`` / 2).
      - ``mesh_count`` >= 0. If ``mesh`` is truthy but no count given, defaults to 1.
      - ``opening`` default: center only when glass_count == 4, else side (telescopic).
        Explicit UI/API values win (``opening_explicit`` or a side/telescopic value).
      - Mesh validity vs. track type is handled by ``resolve_mesh_track`` upstream;
        here we only clamp counts and derive the opening mode.
    """
    g = _coerce_int(glass_count)
    if g is None or g < 1:
        g = max(int(default_glass or 2), 1)

    m = _coerce_int(mesh_count)
    if m is None:
        m = 1 if bool(mesh) else 0
    m = max(int(m), 0)
    if bool(mesh) and m == 0:
        m = 1

    mode, side = resolve_sliding_opening(
        opening,
        g,
        explicit=bool(opening_explicit),
    )
    side_in = str(opening_side or "").strip().lower()
    if side_in in ("left", "right"):
        side = side_in

    fixed = normalize_fixed_shutters(fixed_shutters, g)

    return {
        "glassCount": int(g),
        "meshCount": int(m),
        "opening": mode,
        "openingSide": side,
        "fixedShutters": fixed,
        "mesh": bool(mesh) or m > 0,
        "trackCount": float(track_count) if track_count is not None else None,
    }


def line_layout_options(line: Mapping[str, Any] | None) -> dict[str, Any]:
    """Extract partitions / mesh / trackCount / shutter config from a cart line."""
    line = line or {}
    opts = line.get("options") if isinstance(line.get("options"), Mapping) else {}
    layout = line.get("layout") if isinstance(line.get("layout"), Mapping) else {}

    def pick(*keys: str) -> Any:
        for k in keys:
            if line.get(k) is not None:
                return line.get(k)
            if isinstance(opts, Mapping) and opts.get(k) is not None:
                return opts.get(k)
            # PDF re-derive must honour fold/system persisted only on layout summary
            if isinstance(layout, Mapping) and layout.get(k) is not None:
                return layout.get(k)
        return None

    partitions = (
        line.get("partitions")
        or (opts or {}).get("partitions")
        or []
    )
    mesh_count_hint = _coerce_int(pick("meshShutters", "meshCount", "mesh_count")) or 0
    mesh = bool(line.get("mesh") if line.get("mesh") is not None else (opts or {}).get("mesh")) or mesh_count_hint > 0
    # Pleated / rolling mesh is an add-on priced separately — it never becomes a
    # sliding mesh sash and never forces a 2.5 / 3-track frame.
    try:
        from WEOS.factory.mesh_addon import is_addon_mesh

        addon_mesh = is_addon_mesh(line)
    except Exception:
        addon_mesh = False
    if addon_mesh:
        mesh = False
        mesh_count_hint = 0
    track_raw = pick("trackCount")
    try:
        track_count = float(track_raw) if track_raw is not None and str(track_raw).strip() != "" else None
    except (TypeError, ValueError):
        track_count = None

    opening_explicit = bool(pick("openingExplicit", "opening_explicit")) or str(pick("openingSource") or "").lower() == "user"
    shutter_cfg = resolve_shutter_config(
        glass_count=pick("glassShutters", "glassCount", "glass_count"),
        mesh_count=0 if addon_mesh else pick("meshShutters", "meshCount", "mesh_count"),
        mesh=mesh,
        track_count=track_count,
        fixed_shutters=pick("fixShutters", "fixedShutters", "fixed_shutters"),
        opening=pick("opening"),
        opening_explicit=opening_explicit,
        opening_side=pick("openingSide", "opening_side", "slideSide"),
    )
    system_raw = pick("system", "windowSystem")
    # layout.kind uses fold_and_sliding
    if system_raw is None and str((layout or {}).get("kind") or "") == "fold_and_sliding":
        system_raw = "bifold"
    if system_raw is None:
        try:
            from WEOS.factory.line_kind import normalize_product_type

            pt = normalize_product_type(pick("productType") or line.get("productType"))
            if pt == "casements":
                system_raw = "casement"
            elif pt == "fold":
                system_raw = "bifold"
            elif pt == "shower_partition":
                system_raw = "shower"
            elif pt == "bathroom_ventilator":
                system_raw = "ventilator"
        except Exception:
            pass
    system = str(system_raw or "sliding").strip().lower()
    is_bifold = system in ("bifold", "fold", "fold_sliding", "fold_and_sliding")
    is_casement = system in ("casement", "openable", "opening")
    is_grid = system == "grid"
    is_shower = system in ("shower", "shower_partition")
    is_ventilator = system in ("ventilator", "bathroom_ventilator")
    if is_bifold:
        resolved_system = "bifold"
    elif is_casement:
        resolved_system = "casement"
    elif is_grid:
        resolved_system = "grid"
    elif is_ventilator:
        resolved_system = "ventilator"
    elif is_shower:
        resolved_system = "shower"
    else:
        resolved_system = "sliding"

    grid_spec = pick("grid", "partitionGrid")
    if not isinstance(grid_spec, Mapping):
        grid_spec = None

    section_sizes = pick("sectionSizes", "sections")
    if not isinstance(section_sizes, Mapping):
        section_sizes = None

    handle_level_raw = pick("handleLevel", "handle_level")
    try:
        handle_level = float(handle_level_raw) if handle_level_raw is not None and str(handle_level_raw).strip() != "" else None
    except (TypeError, ValueError):
        handle_level = None
    handle_overrides = pick("handleOverrides", "handle_overrides", "handles")
    if not isinstance(handle_overrides, Mapping):
        handle_overrides = None

    casement_layout = pick("casementLayout", "casement_layout")
    if not isinstance(casement_layout, Mapping):
        casement_layout = None
    casement_panels = pick("casementPanels", "panelRoles")
    glass_count_out = shutter_cfg["glassCount"]
    if is_casement:
        try:
            bands = normalize_casement_bands(
                casement_layout,
                casement_panels,
                handle_overrides,
                glass_count=int(glass_count_out or 1),
            )
            cells = casement_cell_count(bands)
            if cells > 0:
                glass_count_out = cells
        except Exception:
            pass

    # Prefer explicit fold counts; also accept layout.fold_left snake_case via pick keys
    fold_left = _coerce_int(pick("foldLeft", "fold_left"))
    fold_right = _coerce_int(pick("foldRight", "fold_right"))

    return {
        "partitions": normalize_partitions(partitions),
        "mesh": shutter_cfg["mesh"] and not is_bifold and not is_casement and not is_shower,
        "trackCount": None if (is_bifold or is_casement or is_shower) else track_count,
        "glassCount": glass_count_out,
        "meshCount": 0 if (is_bifold or is_casement or is_shower) else shutter_cfg["meshCount"],
        "opening": shutter_cfg["opening"],
        "openingSide": shutter_cfg.get("openingSide") or "right",
        "openingExplicit": bool(opening_explicit),
        "fixedShutters": shutter_cfg["fixedShutters"],
        # Raw (1-based / string) fix value — pass THIS to generate_job so it
        # normalises exactly once (avoids double 1-based conversion).
        "fixShuttersRaw": pick("fixShutters", "fixedShutters", "fixed_shutters"),
        "system": resolved_system,
        "foldLeft": fold_left,
        "foldRight": fold_right,
        "sectionSizes": section_sizes,
        "handleFinish": pick("handleFinish", "handle_finish"),
        "handleStyle": pick("handleStyle", "handle_style"),
        "handleLevel": handle_level,
        "handleOverrides": handle_overrides,
        "handleName": pick("handleName", "handle_name"),
        "meshName": pick("meshName", "mesh_name"),
        "meshType": pick("meshType", "mesh_type"),
        "meshPlacement": pick("meshPlacement", "mesh_placement"),
        "meshW": pick("meshW", "meshWidthMm"),
        "meshH": pick("meshH", "meshHeightMm"),
        "meshRate": pick("meshRate", "mesh_rate"),
        "powderCoatName": pick("powderCoatName", "powder_coat_name", "powderCoat", "coatingName"),
        "gridSpec": grid_spec,
        "sectionSeries": line.get("sectionSeries") or (opts or {}).get("sectionSeries"),
        "grid": line.get("grid") or (opts or {}).get("grid") or (opts or {}).get("grille"),
        "panelFill": _panel_fill_from_pick(line, opts),
        "features": (opts or {}).get("features") if isinstance((opts or {}).get("features"), (list, dict)) else line.get("features"),
        "casementPanels": casement_panels,
        "casementLayout": casement_layout,
        "productType": pick("productType") or line.get("productType"),
        "sashOverlapMm": pick("sashOverlapMm", "sash_overlap_mm", "sashOverlap"),
        "mullionGapMm": pick("mullionGapMm", "mullion_gap_mm", "mullionGap"),
        "frameMaterial": pick("frameMaterial", "frame_material", "material"),
        "reinforcement": pick("reinforcement", "reinforcementPresent"),
        "reinforcementMaterial": pick("reinforcementMaterial", "reinforcement_material"),
        "hardwareBrand": pick("hardwareBrand", "hardware_brand"),
        "hardwareType": pick("hardwareType", "hardware_type"),
        "hardwareColour": pick("hardwareColour", "hardware_colour", "hardwareColor"),
        "glassBrand": pick("glassBrand", "glass_brand"),
        "glassColour": pick("glassColour", "glass_colour", "glassColor"),
        "glassMakeup": pick("glassMakeup", "glass_makeup"),
        "topShape": pick("topShape", "top_shape", "headShape"),
        "curveRiseMm": pick("curveRiseMm", "curve_rise_mm", "archRiseMm", "arch_rise_mm"),
    }


def _panel_fill_from_pick(line: Mapping[str, Any], opts: Mapping[str, Any] | None) -> dict[str, Any] | None:
    try:
        from WEOS.factory.panel_fills import normalize_panel_fill, panel_fill_from_line

        merged = dict(line or {})
        if isinstance(opts, Mapping):
            merged.setdefault("options", opts)
            if opts.get("panelFill") and "panelFill" not in merged:
                merged["panelFill"] = opts.get("panelFill")
        fill = panel_fill_from_line(merged)
        if (fill or {}).get("fillType") in (None, "", "glass"):
            return None
        return normalize_panel_fill(fill)
    except Exception:
        return None
