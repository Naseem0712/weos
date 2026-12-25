"""Design-driven product cost — profiles actually used on the canvas.

Casement / sliding costing from ``setup.casement`` / ``setup.sliding`` rates,
layout (bands · panels · partitions), hardware packs, glass, labour ₹/sft and
profit %.

Aluminium (live design) = cut length × kg/m × ₹/kg (or rft/rmt) — scales with W×H.
Powder coating (live design) = cut length × coating ₹/rft × finish multiplier
(plain / texture+20% / wooden+50%), separate from aluminium.

WEOS window rulebook v2:
- Live design Al/Coat follow product-rate cut metres so size edits are visible.
- Quote materials still nest cuts (same-quote offcut reuse; no fixed 1–2 ft
  limit). Purchase/full-bar amounts stay on the nest for materials & stock;
  approved old stock does not reduce quote cost.
- Closing balance / blade-trim loss is valued and allocated within family
  (sliding↔sliding, casement↔casement) by used-profile material cost share.
- Factory plan may consume approved stock; purchase list = extra full bars.
- Stock posts only reusable leftovers (>~3 ft) on approval, idempotently.
"""

from __future__ import annotations

import math
from typing import Any, Mapping, MutableMapping, Sequence

from WEOS.factory.product_setup import (
    CASEMENT_STD_LENGTHS_M,
    apply_setup_bom,
    apply_stay_size_rate,
    derive_casement_wastage_flags,
    list_wheel_options_for_weight,
    normalize_section,
    normalize_setup,
    setup_has_profile_rates,
    shutter_glass_weight_kg,
    suggest_wheel_for_weight,
    wheel_block_from_option,
    with_active_track,
)
from WEOS.factory.remnant_stock import (
    WASTAGE_THRESHOLD_M,
    is_reusable_remnant_m,
    merge_remnants_into_stock,
    remnant_key,
)

# Fabricator wastage band (percent of purchased bar length attributable to scrap).
WASTAGE_PCT_MIN = 0.0
WASTAGE_PCT_MAX = 2.5
# Seed rates when Excel / Series Setup omit kg or coating (never silently ₹0 Al).
# Alias for callers / UI
WASTAGE_MAX_REUSABLE_FT = 3.0


def _mesh_fabric_pack(line: Mapping[str, Any]) -> dict[str, Any]:
    """Mesh fabric for design cost + materials (in-track / rolling / collapsible)."""
    try:
        from WEOS.factory.mesh_addon import mesh_fabric_for_line, mesh_fabric_material_row
    except Exception:
        return {"mesh": None, "meshLines": [], "meshCost": 0.0}
    fabric = mesh_fabric_for_line(line)
    if not fabric:
        return {"mesh": None, "meshLines": [], "meshCost": 0.0}
    row = mesh_fabric_material_row(fabric)
    return {
        "mesh": dict(fabric),
        "meshLines": [row],
        "meshCost": float(fabric.get("amountUnit") or 0.0),
    }


def _f(v: Any, default: float = 0.0) -> float:
    try:
        if v is None or v == "":
            return default
        return float(v)
    except (TypeError, ValueError):
        return default


def _str(v: Any) -> str:
    return str(v or "").strip()


def _role(r: Any) -> str:
    t = _str(r).lower().replace("-", "_").replace(" ", "_")
    if t in ("fix", "fixed"):
        return "fix"
    if t in ("top_hung", "tophung", "top"):
        return "top_hung"
    if t in ("door", "doors", "side_hung_door"):
        return "door"
    if t in ("sliding", "slider", "slide"):
        return "sliding"
    if t in ("openable", "casement", "side_hung", "side_swing"):
        return "openable"
    return "openable"


def _line_opt(line: Mapping[str, Any], *keys: str) -> Any:
    opts = line.get("options") if isinstance(line.get("options"), Mapping) else {}
    for k in keys:
        if line.get(k) not in (None, ""):
            return line.get(k)
        if isinstance(opts, Mapping) and opts.get(k) not in (None, ""):
            return opts.get(k)
    return None


def _apply_sliding_wheel_clarity(
    norm: Mapping[str, Any],
    line: Mapping[str, Any],
    *,
    width_mm: float,
    height_mm: float,
    shutters: float,
    mesh_n: float,
    exact_pane: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Patch sliding hardwarePack wheels from glass weight + user selection."""
    import copy

    setup = copy.deepcopy(dict(norm))
    sl_raw = setup.get("sliding")
    sl = dict(sl_raw) if isinstance(sl_raw, Mapping) else {}
    setup["sliding"] = sl
    pack = dict(sl.get("hardwarePack") or {}) if isinstance(sl.get("hardwarePack"), Mapping) else {}
    sl["hardwarePack"] = pack

    glass_id = _str(_line_opt(line, "glass", "glassId") or "")
    gw = shutter_glass_weight_kg(
        glass_id,
        width_mm=width_mm,
        height_mm=height_mm,
        shutter_count=shutters,
    )
    if exact_pane and gw.get("weightKg", 0) > 0:
        from WEOS.factory.glass_catalogue import get_glass, glass_weight
        spec = get_glass(glass_id)
        pw, ph = exact_pane["glassWidthMm"], exact_pane["glassHeightMm"]
        per_leaf = glass_weight(spec, width_mm=pw, height_mm=ph, qty=1)["weightKg"]
        gw = dict(gw, weightKg=per_leaf, totalGlassKg=per_leaf * shutters,
                  paneWidthMm=pw, paneHeightMm=ph)
    leaf_kg = _f(gw.get("weightKg"))
    wheel_id = _str(_line_opt(line, "wheelId", "selectedWheelId", "glassWheelId") or "")
    mesh_wheel_id = _str(_line_opt(line, "meshWheelId", "selectedMeshWheelId") or "")

    glass_opts = list_wheel_options_for_weight(leaf_kg, for_mesh=False)
    mesh_opts = list_wheel_options_for_weight(0.0, for_mesh=True)
    glass_pick = suggest_wheel_for_weight(leaf_kg, for_mesh=False, selected_id=wheel_id or None)
    mesh_pick = suggest_wheel_for_weight(0.0, for_mesh=True, selected_id=mesh_wheel_id or None)

    # Prefer catalogue pick; fall back to series pack rates when catalogue empty
    if glass_pick:
        pack["wheels"] = wheel_block_from_option(glass_pick, default_name=_str(glass_pick.get("name") or "Wheels"))
    elif isinstance(pack.get("wheels"), Mapping):
        pack["wheels"] = dict(pack["wheels"])
    if mesh_n > 0:
        if mesh_pick:
            pack["meshWheels"] = wheel_block_from_option(mesh_pick, default_name="Mesh wheel")
        elif not isinstance(pack.get("meshWheels"), Mapping):
            # Light default when series pack omitted mesh wheels
            base = pack.get("wheels") if isinstance(pack.get("wheels"), Mapping) else {}
            pack["meshWheels"] = {
                "qtyPerShutter": float(base.get("qtyPerShutter") or 2),
                "rate": min(float(base.get("rate") or 70), 70.0),
                "unit": "PC",
                "brand": _str(base.get("brand")),
                "origin": _str(base.get("origin") or "indian"),
                "name": "Mesh wheel",
                "weightCapacityKg": 40.0,
                "notes": "regular mesh wheel",
            }

    meta = {
        "shutterGlassWeightKg": leaf_kg,
        "totalGlassKg": _f(gw.get("totalGlassKg")),
        "paneWidthMm": gw.get("paneWidthMm"),
        "paneHeightMm": gw.get("paneHeightMm"),
        "glassName": gw.get("glassName"),
        "wheelOptions": glass_opts,
        "meshWheelOptions": mesh_opts,
        "selectedWheel": pack.get("wheels"),
        "selectedMeshWheel": pack.get("meshWheels") if mesh_n > 0 else None,
    }
    return setup, meta


def _apply_casement_hw_clarity(
    norm: Mapping[str, Any],
    line: Mapping[str, Any],
    *,
    side_n: float,
    top_n: float,
) -> dict[str, Any]:
    """Side-swing stay XOR hinge; top hung stay-only with selected size."""
    import copy

    setup = copy.deepcopy(dict(norm))
    cm_raw = setup.get("casement")
    cm = dict(cm_raw) if isinstance(cm_raw, Mapping) else {}
    setup["casement"] = cm
    pack = dict(cm.get("hardwarePack") or {}) if isinstance(cm.get("hardwarePack"), Mapping) else {}
    cm["hardwarePack"] = pack

    raw_open = _str(_line_opt(line, "sideSwingOpenHw", "openHardware", "sideOpenHardware") or pack.get("openHardware") or "hinges").lower()
    if raw_open in ("friction_stay", "friction", "stays", "stay"):
        open_hw = "stay"
    elif raw_open in ("hinge", "hinges"):
        open_hw = "hinges"
    else:
        open_hw = raw_open if raw_open in ("hinges", "stay", "floor_spring") else "hinges"

    # Side-swing path only — top hung never uses hinge
    if side_n > 0 and open_hw not in ("floor_spring",):
        pack["openHardware"] = open_hw
    elif top_n > 0 and side_n <= 0:
        # Only top hung on layout — keep stay mode for series consistency
        pack["openHardware"] = "stay" if open_hw == "stay" else pack.get("openHardware") or "hinges"

    side_inch = _line_opt(line, "sideStayInch", "stayInch", "sideSwingStayInch")
    top_inch = _line_opt(line, "topHungStayInch", "topStayInch")
    hinge_qty = _line_opt(line, "hingeQty", "hingesPerDoor")

    stay = dict(pack.get("stay") or {}) if isinstance(pack.get("stay"), Mapping) else {}
    top_stay = dict(pack.get("topHungStay") or {}) if isinstance(pack.get("topHungStay"), Mapping) else {}
    hinges = dict(pack.get("hinges") or {}) if isinstance(pack.get("hinges"), Mapping) else {}
    lim = dict(pack.get("limitationArm") or {}) if isinstance(pack.get("limitationArm"), Mapping) else {}

    if open_hw == "stay" and side_n > 0:
        stay["enabled"] = True
        hinges["enabled"] = False
        lim["enabled"] = False
        if side_inch not in (None, ""):
            stay = apply_stay_size_rate(stay, _f(side_inch))
    elif open_hw == "hinges" and side_n > 0:
        hinges["enabled"] = True
        lim["enabled"] = True if lim.get("enabled") is not False else False
        stay["enabled"] = False
        if hinge_qty not in (None, ""):
            hinges["qty"] = max(2, min(8, int(_f(hinge_qty, 3))))

    if top_n > 0:
        top_stay["enabled"] = True
        if top_inch not in (None, ""):
            top_stay = apply_stay_size_rate(top_stay, _f(top_inch))
        elif top_stay.get("selectedInch") is None and isinstance(top_stay.get("lengths"), list) and top_stay["lengths"]:
            first = top_stay["lengths"][0]
            if isinstance(first, Mapping):
                top_stay = apply_stay_size_rate(top_stay, _f(first.get("inch"), 10))

    pack["stay"] = stay
    pack["topHungStay"] = top_stay
    pack["hinges"] = hinges
    pack["limitationArm"] = lim
    return setup


def _section_rate_per_m(sec: Mapping[str, Any] | None) -> float:
    """Aluminium ₹ per metre from section rate + weight.

    ``rateUnit``:
    - ``kg`` → rate × weightKgPerM  (Excel / Series Setup default)
    - ``rmt`` / ``m`` → rate as ₹/m
    - ``rft`` / ``ft`` → rate / 0.3048 → ₹/m
    Coating is separate via ``_coating_per_m``.

    """
    if not isinstance(sec, Mapping):
        return 0.0
    s = normalize_section(sec)
    rate = _f(s.get("rate"))
    # Excel / Series Setup default is ₹/kg (must match section_has_profile_rates).
    # A missing unit used to default to rft here, which either under-counted or
    # zeroed Al when weight×kg rates were expected.
    unit = _str(s.get("rateUnit") or "kg").lower()
    if rate <= 0:
        return 0.0
    if unit in ("kg", "per_kg", "kgm", "rs_kg", "inr_kg"):
        kg_m = _section_weight_kg_per_m(s)
        return rate * kg_m if kg_m > 0 else 0.0
    if unit in ("rmt", "rm", "m"):
        return rate
    if unit in ("rft", "ft"):
        return rate / 0.3048  # ₹/ft → ₹/m
    if unit in ("pc", "pcs", "bar", "length"):
        stock_m = _section_std_m(s, fallback=0)
        return rate / stock_m if stock_m > 0 else 0.0
    return 0.0


def _coating_per_m(
    sec: Mapping[str, Any] | None,
    *,
    colour: Any = None,
    coating_multiplier: float | None = None,
) -> float:
    """Section coating ₹/m, with finish-family multiplier (plain / texture / wooden)."""
    if not isinstance(sec, Mapping):
        return 0.0
    s = normalize_section(sec)
    c = _f(s.get("coatingCost"))
    unit = _str(s.get("coatingUnit") or "rft").lower()
    if c <= 0:
        return 0.0
    if unit in ("rmt", "rm", "m"):
        base = c
    elif unit in ("rft", "ft"):
        base = c / 0.3048
    else:
        base = c
    mult = coating_multiplier
    if mult is None:
        try:
            from WEOS.factory.commercial_defaults import coating_multiplier_for_colour
            mult = coating_multiplier_for_colour(colour)
        except Exception:
            mult = 1.0
    try:
        mult_f = float(mult)
    except (TypeError, ValueError):
        mult_f = 1.0
    return base * max(mult_f, 0.0)


def _section_weight_kg_per_m(sec: Mapping[str, Any] | None) -> float:
    if not isinstance(sec, Mapping):
        return 0.0
    s = normalize_section(sec)
    kg_m = _f(s.get("weightKgPerM"))
    if kg_m > 0:
        return kg_m
    # Some catalogues store kg/ft
    unit = _str(s.get("weightUnit") or "m").lower()
    raw = _f(s.get("weight") or s.get("kgPerFt") or s.get("weightKgPerFt"))
    if raw <= 0:
        return 0.0
    if unit in ("ft", "rft"):
        return raw / 0.3048
    return raw


def _coat_mult_for_colour(colour: Any) -> float:
    try:
        from WEOS.factory.commercial_defaults import coating_multiplier_for_colour

        return float(coating_multiplier_for_colour(colour) or 1.0)
    except Exception:
        return 1.0


def _live_al_coat_from_nest(
    nest: Mapping[str, Any] | None,
    profile_lines: Sequence[Any] | None = None,
) -> tuple[float, float, float, float]:
    """Live Al/Coat from net cut metres; purchase kept for materials nest.

    Rulebook product rates: length (m) × kg/m × ₹/kg (or rft/rmt). Using only
    purchased bar buckets made Al/Coat identical across typical W×H edits.
    """
    nest = nest if isinstance(nest, Mapping) else {}
    al_purch = _f(nest.get("aluminiumCost"))
    coat_purch = _f(nest.get("coatingCost"))
    al_used = _f(nest.get("aluminiumUsedCost"))
    coat_used = _f(nest.get("coatingUsedCost"))
    if al_used <= 0:
        al_used = sum(
            _f(pl.get("aluminiumAmount"))
            for pl in (profile_lines or [])
            if isinstance(pl, Mapping)
        )
    if coat_used <= 0:
        coat_used = sum(
            _f(pl.get("coatingAmount"))
            for pl in (profile_lines or [])
            if isinstance(pl, Mapping)
        )
    return al_used, coat_used, al_purch, coat_purch


def _split_seal_hw_amounts(hw_lines: Sequence[Mapping[str, Any]] | None) -> tuple[float, float, float]:
    """Return (epdm, brush, other_hardware) amounts from priced BOM lines."""
    epdm = brush = other = 0.0
    for h in hw_lines or []:
        if not isinstance(h, Mapping):
            continue
        amt = _f(h.get("amount"))
        if amt <= 0:
            # recompute if callers only stored qty×rate
            amt = _f(h.get("qty")) * _f(h.get("unitRate") or h.get("rate"))
        nm = _str(h.get("name") or h.get("catalogueName")).lower()
        src = _str(h.get("source") or h.get("remarks")).lower()
        blob = f"{nm} {src}"
        if "epdm" in blob or "gasket" in blob or "gaicket" in blob:
            epdm += amt
        elif "brush" in blob:
            brush += amt
        else:
            other += amt
    return round(epdm, 2), round(brush, 2), round(other, 2)


def _section_stock_label(sec: Mapping[str, Any] | None, *, fallback_std_m: float | None = None) -> str:
    if not isinstance(sec, Mapping):
        return f"{fallback_std_m:g} m stock" if fallback_std_m else "—"
    s = normalize_section(sec)
    mm = _f(s.get("stdLengthMm"))
    if mm > 0:
        return f"{mm:g} mm stock"
    std = s.get("stdLength")
    unit = _str(s.get("stdLengthUnit") or "rft").lower()
    if isinstance(std, (int, float)) and float(std) > 0:
        return f"{float(std):g} {unit} stock"
    if _str(std):
        return f"{_str(std)} {unit} stock".strip()
    if fallback_std_m and fallback_std_m > 0:
        return f"{fallback_std_m:g} m stock"
    return "—"


def _section_std_m(sec: Mapping[str, Any] | None, *, fallback: float = 3.0) -> float:
    """Best std bar length in metres from section stock fields."""
    if not isinstance(sec, Mapping):
        return max(_f(fallback, 3.0), 0.1)
    s = normalize_section(sec)
    mm = _f(s.get("stdLengthMm"))
    if mm > 0:
        return max(mm / 1000.0, 0.1)
    unit = _str(s.get("stdLengthUnit") or "rft").lower()
    raw = s.get("stdLength")
    # "12, 16" / "12 / 16" → prefer longest listed stock
    if isinstance(raw, str) and raw.strip():
        nums: list[float] = []
        for part in raw.replace("/", ",").replace(";", ",").split(","):
            part = part.strip().lower().replace("ft", "").replace("rft", "").replace("m", "")
            try:
                n = float(part)
            except ValueError:
                continue
            if n > 0:
                nums.append(n)
        if nums:
            n = max(nums)
            if unit in ("rmt", "rm", "m"):
                return max(n, 0.1)
            return max(n * 0.3048, 0.1)  # rft default
    if isinstance(raw, (int, float)) and float(raw) > 0:
        n = float(raw)
        if unit in ("rmt", "rm", "m"):
            return max(n, 0.1)
        return max(n * 0.3048, 0.1)
    return max(_f(fallback, 3.0), 0.1)


def _section_pool_key(
    sec: Mapping[str, Any] | None,
    *,
    series: str = "",
    colour: str = "",
    use: str = "",
) -> str:
    """Remnant / nest pool key = seriesId|sectionId|colour (never cross-series)."""
    s = normalize_section(sec) if isinstance(sec, Mapping) else {}
    series_id = _str(s.get("seriesId") or series) or "series"
    section_id = _str(s.get("sectionId") or s.get("id"))
    if not section_id:
        section_id = _str(s.get("name")) or _str(use) or "section"
    return remnant_key(
        series_id=series_id,
        section_id=section_id,
        colour=colour,
    )


def _section_identity(sec: Mapping[str, Any] | None, *, series: str = "", use: str = "") -> dict[str, str]:
    """seriesId / sectionId / role for materials list + remnant tagging."""
    s = normalize_section(sec) if isinstance(sec, Mapping) else {}
    series_id = _str(s.get("seriesId") or series)
    section_id = _str(s.get("sectionId") or s.get("id"))
    role = _str(s.get("role") or use)
    name = _str(s.get("name")) or _str(use) or "section"
    if not section_id:
        section_id = name
    return {
        "seriesId": series_id,
        "sectionId": section_id,
        "role": role,
        "roleLabel": _str(s.get("roleLabel")) or role.replace("_", " "),
        "name": name,
    }


def _pick_std_m(costing: Mapping[str, Any] | None) -> float:
    c = costing if isinstance(costing, Mapping) else {}
    stds = c.get("stdLengthsM") or CASEMENT_STD_LENGTHS_M
    default = _f(c.get("defaultStdLengthM"), 3.0)
    try:
        nums = [float(x) for x in stds if _f(x) > 0]
    except TypeError:
        nums = list(CASEMENT_STD_LENGTHS_M)
    if default in nums:
        return float(default)
    return float(nums[0]) if nums else 3.0


def pack_std_length_wastage(
    cut_lengths_m: Sequence[float],
    *,
    std_m: float,
    reuse: bool,
    charge_full_when_split: bool = False,
    remnants_in: Sequence[float] | None = None,
    wastage_threshold_m: float = WASTAGE_THRESHOLD_M,
) -> dict[str, Any]:
    """First-fit pack cuts into std bars (+ optional remnant pool).

    Leftover ≤ ~3 ft → **wastage** (charged). Leftover > ~3 ft → **reusable
    remnant** (not charged; returned in ``remnantsOut`` for in-quote / stock).
    When ``reuse`` is False, existing remnants are not consumed, but new >3 ft
    leftovers are still classified as remnants (not scrap).
    """
    std = max(float(std_m or 3.0), 0.1)
    thresh = max(_f(wastage_threshold_m, WASTAGE_THRESHOLD_M), 0.0)
    pieces = sorted((max(float(x), 0.0) for x in cut_lengths_m if _f(x) > 0), reverse=True)
    net = sum(pieces)
    empty = {
        "netMetres": 0.0,
        "purchasedMetres": 0.0,
        "wastageMetres": 0.0,
        "remnantMetres": 0.0,
        "wastagePercent": 0.0,
        "bars": 0,
        "stdLengthM": std,
        "reuse": bool(reuse),
        "wastageThresholdM": round(thresh, 4),
        "wastageThresholdFt": round(thresh / 0.3048, 2),
        "remnantsOut": [],
        "remnantsUsedM": 0.0,
    }
    if not pieces:
        return empty

    # Bins: remaining length after cuts. Seed from reusable stock when reuse on.
    # thresh=0 → any positive leftover is reusable within the quote (rulebook v2).
    bins: list[dict[str, Any]] = []
    remnants_used = 0.0
    if reuse:
        for rem in sorted(
            (_f(x) for x in (remnants_in or []) if _f(x) > thresh + 1e-12),
            reverse=True,
        ):
            bins.append({"source": "remnant", "capacity": rem, "remaining": rem, "new": False})

    def _place(L: float) -> None:
        nonlocal remnants_used
        for b in bins:
            if b["remaining"] + 1e-9 >= L:
                if b["source"] == "remnant" and abs(b["remaining"] - b["capacity"]) < 1e-9:
                    remnants_used += b["capacity"]
                b["remaining"] -= L
                return
        # New std bar
        bins.append({"source": "new", "capacity": std, "remaining": std - L, "new": True})

    if charge_full_when_split and not reuse:
        # One new bar per piece (gallery: top/bottom ≠ vertical).
        for L in pieces:
            bins.append({"source": "new", "capacity": std, "remaining": max(std - L, 0.0), "new": True})
    else:
        for L in pieces:
            if L > std + 1e-9:
                # Oversized: charge full piece as net; no pack
                bins.append({"source": "new", "capacity": L, "remaining": 0.0, "new": True})
            else:
                _place(L)

    new_bars = [b for b in bins if b.get("new")]
    purchased = sum(b["capacity"] for b in new_bars)
    waste = 0.0
    remnant_out: list[float] = []
    for b in bins:
        left = max(_f(b.get("remaining")), 0.0)
        if left <= 1e-9:
            continue
        if is_reusable_remnant_m(left, threshold_m=thresh):
            remnant_out.append(round(left, 4))
        else:
            waste += left

    pct_raw = (waste / purchased * 100.0) if purchased > 0 else 0.0
    pct_ui = min(max(pct_raw, WASTAGE_PCT_MIN), WASTAGE_PCT_MAX) if waste > 0 else 0.0
    if pct_raw > WASTAGE_PCT_MAX:
        pct_ui = round(pct_raw, 3)
    return {
        "netMetres": round(net, 4),
        "purchasedMetres": round(purchased, 4),
        "wastageMetres": round(waste, 4),
        "remnantMetres": round(sum(remnant_out), 4),
        "wastagePercent": round(pct_ui, 3),
        "wastagePercentRaw": round(pct_raw, 3),
        "bars": len(new_bars),
        "stdLengthM": std,
        "reuse": bool(reuse),
        "wastageThresholdM": round(thresh, 4),
        "wastageThresholdFt": round(thresh / 0.3048, 2),
        "remnantsOut": remnant_out,
        "remnantsUsedM": round(remnants_used, 4),
    }


def nest_cuts_by_section(
    cut_specs: Sequence[Mapping[str, Any]],
    *,
    remnant_pool: MutableMapping[str, list[float]] | None = None,
    reuse: bool = True,
    charge_full_when_split: bool = False,
    wastage_threshold_m: float = WASTAGE_THRESHOLD_M,
    default_std_m: float = 3.0,
    coat_full_bars: bool = True,
) -> dict[str, Any]:
    """Nest cuts grouped by section key; share remnant pool across groups/lines.

    Each cut spec: ``{lengthM, key, stdM?, aluminiumPerM, coatingPerM, ...}``.

    Costing follows WEOS window rules:
    - ``aluminiumCost`` / ``coatingCost`` = **purchased** bar metres (balance
      included) for materials list / quote-wide nest.
    - ``aluminiumUsedCost`` / ``coatingUsedCost`` = **net cut** metres × ₹/m
      (live design strip — scales with W×H).
    - Powder coating purchase basis uses full stock length when ``coat_full_bars``
      (default), otherwise cut (net) length only.
    - Monetary wastage is not added again on top of purchased Al (balance already
      sits inside purchase); scrap metres stay in the wastage report.
    """
    pool: MutableMapping[str, list[float]] = remnant_pool if remnant_pool is not None else {}
    by_key: dict[str, list[Mapping[str, Any]]] = {}
    for c in cut_specs or []:
        if not isinstance(c, Mapping):
            continue
        if _f(c.get("lengthM")) <= 0:
            continue
        key = _str(c.get("key") or c.get("sectionKey") or "section")
        by_key.setdefault(key, []).append(c)

    groups: list[dict[str, Any]] = []
    total_waste_m = 0.0
    total_waste_cost = 0.0
    total_al = 0.0
    total_coat = 0.0
    total_al_used = 0.0
    total_coat_used = 0.0
    total_net_m = 0.0
    total_purch_m = 0.0
    total_balance_m = 0.0
    total_balance_cost = 0.0
    remnants_created: list[dict[str, Any]] = []

    for key, specs in by_key.items():
        lengths = [_f(s.get("lengthM")) for s in specs]
        std = _f(specs[0].get("stdM"), default_std_m) if specs else default_std_m
        al_m = _f(specs[0].get("aluminiumPerM"))
        coat_m = _f(specs[0].get("coatingPerM"))
        # Prefer weighted average if rates differ within key
        if len(specs) > 1:
            tw = sum(_f(s.get("lengthM")) for s in specs) or 1.0
            al_m = sum(_f(s.get("aluminiumPerM")) * _f(s.get("lengthM")) for s in specs) / tw
            coat_m = sum(_f(s.get("coatingPerM")) * _f(s.get("lengthM")) for s in specs) / tw
        seed = list(pool.get(key) or []) if reuse else []
        stock_m = max(float(std or default_std_m), 0.1)
        overlength: dict[tuple[str, float], int] = {}
        for spec, length in zip(specs, lengths):
            if length > stock_m + 1e-9:
                identity = (_str(spec.get("lineId")), round(length * 1000, 3))
                overlength[identity] = overlength.get(identity, 0) + 1
        pack = pack_std_length_wastage(
            lengths,
            std_m=stock_m,
            reuse=reuse,
            charge_full_when_split=charge_full_when_split,
            remnants_in=seed,
            wastage_threshold_m=wastage_threshold_m,
        )
        # Consume used remnants from pool; push new remnants back
        if reuse and key in pool:
            used_budget = _f(pack.get("remnantsUsedM"))
            kept: list[float] = []
            for rem in sorted(pool.get(key) or [], reverse=True):
                if used_budget > 1e-9 and rem <= used_budget + 1e-9:
                    used_budget -= rem
                elif used_budget > 1e-9 and rem > used_budget:
                    # partially conceptually consumed — keep remainder if reusable
                    left = rem - used_budget
                    used_budget = 0.0
                    if is_reusable_remnant_m(left, threshold_m=wastage_threshold_m):
                        kept.append(left)
                else:
                    kept.append(rem)
            pool[key] = kept
        for rem in pack.get("remnantsOut") or []:
            pool.setdefault(key, []).append(_f(rem))
            s0 = specs[0] if specs else {}
            remnants_created.append({
                "key": key,
                "lengthM": _f(rem),
                "series": _str(s0.get("seriesId") or s0.get("series")),
                "seriesId": _str(s0.get("seriesId") or s0.get("series")),
                "section": _str(s0.get("sectionName") or s0.get("name") or s0.get("sectionId")),
                "sectionId": _str(s0.get("sectionId") or s0.get("sectionName") or s0.get("name")),
                "role": _str(s0.get("role") or s0.get("use")),
                "colour": _str(s0.get("colour")),
            })
        waste_m = _f(pack.get("wastageMetres"))
        net_m = _f(pack.get("netMetres"))
        purch_m = _f(pack.get("purchasedMetres"))
        remnant_m = _f(pack.get("remnantMetres"))
        balance_m = max(purch_m - net_m, 0.0)  # scrap + reusable offcut in purchase
        # Purchase (materials): balance value included. Used (live): cut × rate.
        al_used = net_m * al_m
        coat_used = net_m * coat_m
        al_cost = purch_m * al_m
        coat_basis_m = purch_m if coat_full_bars else net_m
        coat_cost = coat_basis_m * coat_m
        # Informational scrap value only — not added again on top of purchased Al.
        bal_cost = balance_m * al_m
        waste_cost = waste_m * al_m
        total_waste_m += waste_m
        total_waste_cost += waste_cost
        total_al += al_cost
        total_coat += coat_cost
        total_al_used += al_used
        total_coat_used += coat_used
        total_net_m += net_m
        total_purch_m += purch_m
        total_balance_m += balance_m
        total_balance_cost += bal_cost
        weights = {_f(spec.get("weightKgPerM")) for spec in specs}
        kg_m = next(iter(weights)) if len(weights) == 1 and 0.0 not in weights else None
        groups.append({
            "key": key,
            "usedKg": round(net_m * kg_m, 3) if kg_m is not None else None,
            "purchaseKg": round(purch_m * kg_m, 3) if kg_m is not None else None,
            "pack": pack,
            "overlengthCuts": [
                {"lineId": line_id, "cutLengthMm": mm, "pieces": count}
                for (line_id, mm), count in sorted(overlength.items())
            ],
            "aluminiumCost": round(al_cost, 2),
            "coatingCost": round(coat_cost, 2),
            "aluminiumUsedCost": round(al_used, 2),
            "coatingUsedCost": round(coat_used, 2),
            "wastageCost": round(waste_cost, 2),
            "balanceMetres": round(balance_m, 4),
            "balanceCost": round(bal_cost, 2),
            "coatBasisMetres": round(coat_basis_m, 4),
            "coatFullBars": bool(coat_full_bars),
            "aluminiumPerM": round(al_m, 4),
            "coatingPerM": round(coat_m, 4),
            "bars": int(pack.get("bars") or 0),
            "sectionName": _str(specs[0].get("sectionName") or specs[0].get("name")) if specs else key,
        })

    return {
        "groups": groups,
        "aluminiumCost": round(total_al, 2),
        "coatingCost": round(total_coat, 2),
        "aluminiumUsedCost": round(total_al_used, 2),
        "coatingUsedCost": round(total_coat_used, 2),
        # Monetary wastage already inside purchased Al; keep 0 so callers don't double-count.
        "wastageCost": 0.0,
        "wastageScrapCost": round(total_waste_cost, 2),
        "balanceMetres": round(total_balance_m, 4),
        "balanceCost": round(total_balance_cost, 2),
        "wastageMetres": round(total_waste_m, 4),
        "netMetres": round(total_net_m, 4),
        "purchasedMetres": round(total_purch_m, 4),
        "coatFullBars": bool(coat_full_bars),
        "remnantsCreated": remnants_created,
        "remnantPool": {k: [round(_f(x), 4) for x in v] for k, v in pool.items()},
        "wastage": {
            "netMetres": round(total_net_m, 4),
            "purchasedMetres": round(total_purch_m, 4),
            "wastageMetres": round(total_waste_m, 4),
            "balanceMetres": round(total_balance_m, 4),
            "remnantMetres": round(sum(_f(r.get("lengthM")) for r in remnants_created), 4),
            "wastagePercent": round(
                (total_waste_m / total_purch_m * 100.0) if total_purch_m > 0 else 0.0,
                3,
            ),
            "wastageThresholdM": round(wastage_threshold_m, 4),
            "wastageThresholdFt": round(wastage_threshold_m / 0.3048, 2),
            "reuse": bool(reuse),
            "coatFullBars": bool(coat_full_bars),
            "purchaseIncludesBalance": True,
        },
    }


def _active_casement_sections(
    cm: Mapping[str, Any],
    *,
    series_id: str | None = None,
    glass_kind: str | None = None,
) -> dict[str, Any]:
    of = cm.get("outerFrame") if isinstance(cm.get("outerFrame"), Mapping) else {}
    variants = of.get("variants") if isinstance(of.get("variants"), Mapping) else {}
    active_v = _str(of.get("activeVariant") or cm.get("activeFrameVariant") or "plain")
    frame = variants.get(active_v) or of.get("allSides") or {}
    mull = cm.get("mullions") if isinstance(cm.get("mullions"), Mapping) else {}
    mull_active = _str(mull.get("active") or "slim")
    mull_sec = mull.get(mull_active) or mull.get("slim") or {}
    doors = cm.get("doors") if isinstance(cm.get("doors"), Mapping) else {}
    door_active = _str(doors.get("active") or "slim")
    kind = _str(cm.get("kind") or "normal")
    if kind == "stile":
        door_sec = doors.get("hingeSide") or doors.get("allSides") or {}
    elif kind == "slim_profile":
        door_sec = doors.get("allSides") or doors.get("vertical") or doors.get(door_active) or {}
    else:
        door_sec = doors.get(door_active) or doors.get("slim") or doors.get("allSides") or {}
    clip = _resolve_casement_clip_section(cm, series_id=series_id, glass_kind=glass_kind)
    return {
        "frame": normalize_section(frame if isinstance(frame, Mapping) else {}),
        "mullion": normalize_section(mull_sec if isinstance(mull_sec, Mapping) else {}),
        "door": normalize_section(door_sec if isinstance(door_sec, Mapping) else {}),
        "clip": normalize_section(clip if isinstance(clip, Mapping) else {}),
        "mullionSize": mull_active,
        "doorSize": door_active,
        "includeBottom": True,
        "kind": kind,
    }


def _resolve_casement_layout_from_line(
    line: Mapping[str, Any],
    *,
    width_mm: float,
    height_mm: float,
) -> dict[str, Any] | None:
    """Prefer casementLayout; fall back to casementPanels / handleOverrides.

    Geometry uses handleOverrides + glassCount even when casementLayout is
    missing; costing must follow the same canvas so fix+mullion is counted.
    """
    opts = line.get("options") if isinstance(line.get("options"), Mapping) else {}
    layout = line.get("casementLayout") or opts.get("casementLayout")
    if isinstance(layout, Mapping) and (
        (isinstance(layout.get("bands"), (list, tuple)) and layout.get("bands"))
        or (isinstance(layout.get("panels"), (list, tuple)) and layout.get("panels"))
    ):
        return dict(layout)

    panels_flat = line.get("casementPanels") or opts.get("casementPanels")
    if isinstance(panels_flat, (list, tuple)) and panels_flat:
        by_band: dict[int, list[dict[str, Any]]] = {}
        for i, p in enumerate(panels_flat):
            if not isinstance(p, Mapping):
                p = {"role": p}
            bi = int(_f(p.get("bandIndex"), 0))
            by_band.setdefault(bi, []).append({
                "index": int(_f(p.get("index"), i)),
                "role": _role(p.get("role")),
                "widthMm": p.get("widthMm"),
                "heightMm": p.get("heightMm"),
                "profileSeries": p.get("profileSeries") or p.get("fixedSeries"),
                "doorSize": p.get("doorSize"),
            })
        bands = []
        for bi in sorted(by_band):
            plist = by_band[bi]
            h = next((_f(p.get("heightMm")) for p in plist if _f(p.get("heightMm")) > 0), 0.0)
            bands.append({"heightMm": h or None, "panels": plist})
        return {
            "mullionSize": _str(line.get("mullionSize") or opts.get("mullionSize") or ""),
            "bands": bands,
        }

    overrides = line.get("handleOverrides") or opts.get("handleOverrides") or {}
    if not isinstance(overrides, Mapping):
        overrides = {}
    n_raw = (
        line.get("glassShutters")
        or line.get("glassCount")
        or opts.get("glassShutters")
        or opts.get("glassCount")
    )
    try:
        n = int(_f(n_raw, 0))
    except (TypeError, ValueError):
        n = 0
    keys: list[int] = []
    for k in overrides:
        try:
            keys.append(int(k))
        except (TypeError, ValueError):
            continue
    if keys:
        n = max(n, max(keys) + 1)
    if n <= 0 and not overrides:
        return None
    n = max(n, 1)
    by_band2: dict[int, list[dict[str, Any]]] = {}
    for i in range(n):
        ov = overrides.get(i) or overrides.get(str(i)) or {}
        if not isinstance(ov, Mapping):
            ov = {}
        bi = int(_f(ov.get("bandIndex"), 0))
        by_band2.setdefault(bi, []).append({
            "index": i,
            "role": _role(ov.get("role") or "openable"),
            "widthMm": ov.get("widthMm"),
            "heightMm": ov.get("heightMm"),
        })
    bands2 = []
    for bi in sorted(by_band2):
        plist = by_band2[bi]
        h = next((_f(p.get("heightMm")) for p in plist if _f(p.get("heightMm")) > 0), 0.0)
        bands2.append({"heightMm": h or (height_mm if len(by_band2) == 1 else None), "panels": plist})
    return {
        "mullionSize": _str(line.get("mullionSize") or opts.get("mullionSize") or ""),
        "bands": bands2,
        "widthMm": width_mm,
        "heightMm": height_mm,
    }


def _is_real_clip_section(sec: Mapping[str, Any] | None) -> bool:
    """True glass-clip card — reject shutter/door rows matched via 'Need Clip' text."""
    if not isinstance(sec, Mapping):
        return False
    nl = _str(sec.get("name")).lower()
    role = _str(sec.get("role") or "").lower()
    if role in ("glass_shutter", "door", "outer_track", "outer_frame", "mullion", "interlock"):
        return False
    if "shutter" in nl or "door" in nl or "no need" in nl:
        return False
    if role == "clip":
        return True
    if "clip" in nl:
        return True
    return False


def _clip_section_from_catalogue(series_id: str | None, *, kind: str) -> dict[str, Any]:
    """Load Clip SG / Clip DG from products/sections/<series>.json when setup is empty."""
    sid = _str(series_id)
    if not sid:
        return {}
    try:
        from WEOS.factory.section_catalogue import get_series

        doc = get_series(sid)
    except Exception:
        return {}
    needles = ("clip", "sg") if kind == "sg" else ("clip", "dg")
    alt = ("clip", "dgu") if kind != "sg" else ("clip", "single")
    found = None
    for s in doc.get("sections") or []:
        if not isinstance(s, Mapping) or not _is_real_clip_section(s):
            continue
        nl = _str(s.get("name")).lower()
        if all(n in nl for n in needles) or all(n in nl for n in alt):
            found = s
            break
    if not found:
        return {}
    rate_unit = _str(found.get("rateUnit") or "kg").lower() or "kg"
    rate = found.get("rate")
    return normalize_section({
        "name": found.get("name"),
        "wMm": found.get("widthMm"),
        "hMm": found.get("sectionDepthMm"),
        "wallMm": found.get("wallThicknessMm"),
        "weightKgPerM": found.get("weightKgPerMtr"),
        "rate": rate,
        "rateUnit": rate_unit,
        "coatingCost": found.get("coatingCost"),
        "coatingUnit": found.get("coatingUnit") or "rft",
        "stdLength": found.get("standardLength"),
        "use": found.get("use"),
        "role": found.get("role") or "clip",
        "sectionId": found.get("sectionId") or found.get("id"),
        "seriesId": found.get("seriesId") or sid,
    })


def _resolve_casement_clip_section(
    cm: Mapping[str, Any],
    *,
    series_id: str | None = None,
    glass_kind: str | None = None,
) -> dict[str, Any]:
    """Active glass/mullion clip section (SG or DGU) with catalogue fallback."""
    clips = cm.get("glassClips") if isinstance(cm.get("glassClips"), Mapping) else {}
    glass = cm.get("glass") if isinstance(cm.get("glass"), Mapping) else {}
    active = _str(clips.get("active") or "sg").lower()
    if glass_kind:
        gk = glass_kind.lower()
        if any(x in gk for x in ("dgu", "double", "igu")):
            active = "dgu"
        elif any(x in gk for x in ("sg", "single", "clear", "tuff", "tough", "lam")):
            active = "sg"
    if active in ("dg", "double"):
        active = "dgu"
    if active not in ("sg", "dgu"):
        active = "sg"
    block = clips.get("sg" if active == "sg" else "dgu")
    block = block if isinstance(block, Mapping) else {}
    for cand in (
        block.get("section"),
        glass.get("sgClip" if active == "sg" else "dgClip"),
        glass.get("sgClip") if active == "sg" else glass.get("dgClip"),
    ):
        if isinstance(cand, Mapping) and _is_real_clip_section(cand) and (
            _str(cand.get("name"))
            or _f(cand.get("weightKgPerM")) > 0
            or _f(cand.get("rate")) > 0
        ):
            out = normalize_section(cand)
            out["role"] = out.get("role") or "clip"
            # Older saved C50 setups still carry the retired ₹/kg clip rate.
            # Read the replacement from the series catalogue; keep custom linear rates.
            if series_id == "50mm_casement_prestige" and _str(out.get("rateUnit")).lower() in (
                "", "kg", "per_kg", "kgm", "rs_kg", "inr_kg",
            ):
                rated = _clip_section_from_catalogue(series_id, kind="sg" if active == "sg" else "dg")
                if rated and _section_rate_per_m(rated) > 0:
                    rate_m = _section_rate_per_m(rated)
                    out.update(rate=rate_m, rateUnit="rmt")
            return out
    return _clip_section_from_catalogue(series_id, kind="sg" if active == "sg" else "dg")


def _flatten_layout(
    layout: Mapping[str, Any] | None,
    *,
    width_mm: float,
    height_mm: float,
) -> list[dict[str, Any]]:
    from WEOS.factory.layout_options import casement_panel_subdivision

    bands = (layout or {}).get("bands") if isinstance(layout, Mapping) else None
    out: list[dict[str, Any]] = []
    if isinstance(bands, (list, tuple)) and bands:
        n = len(bands)
        # Equal heights when missing
        known_h = [_f(b.get("heightMm") if isinstance(b, Mapping) else 0) for b in bands]
        miss = [i for i, h in enumerate(known_h) if h <= 0]
        if miss:
            used = sum(h for h in known_h if h > 0)
            rem = max(height_mm - used, 80.0 * len(miss))
            base = rem / len(miss)
            for i in miss:
                known_h[i] = base
        for bi, band in enumerate(bands):
            if not isinstance(band, Mapping):
                continue
            panels = band.get("panels") if isinstance(band.get("panels"), (list, tuple)) else []
            if not panels:
                panels = [{"role": "openable"}]
            pw = [_f(p.get("widthMm") if isinstance(p, Mapping) else 0) for p in panels]
            miss_w = [i for i, w in enumerate(pw) if w <= 0]
            if miss_w:
                used = sum(w for w in pw if w > 0)
                rem = max(width_mm - used, 80.0 * len(miss_w))
                base = rem / len(miss_w)
                for i in miss_w:
                    pw[i] = base
            for i, p in enumerate(panels):
                if not isinstance(p, Mapping):
                    p = {"role": p}
                parent = {
                    "bandIndex": bi,
                    "index": i,
                    "role": _role(p.get("role")),
                    "widthMm": pw[i],
                    "heightMm": known_h[bi],
                    "profileSeries": _str(p.get("profileSeries") or p.get("fixedSeries") or ""),
                    "mullionSize": _str(p.get("mullionSize") or band.get("mullionSize") or ""),
                    "doorSize": _str(p.get("doorSize") or ""),
                }
                split = casement_panel_subdivision(p)
                if not split:
                    out.append(parent)
                    continue
                for j, child in enumerate(split["children"]):
                    cell = dict(parent, role=child["role"])
                    ratio = split.get("firstRatio",.5)
                    cell["widthMm" if split["axis"] == "vertical" else "heightMm"] *= ratio if j == 0 else 1-ratio
                    out.append(cell)
        return out
    # Legacy flat panels
    panels = (layout or {}).get("panels") if isinstance(layout, Mapping) else None
    if isinstance(panels, (list, tuple)) and panels:
        n = len(panels)
        w_each = width_mm / max(n, 1)
        for i, p in enumerate(panels):
            if not isinstance(p, Mapping):
                p = {"role": p}
            out.append({
                "bandIndex": 0,
                "index": i,
                "role": _role(p.get("role")),
                "widthMm": _f(p.get("widthMm"), w_each),
                "heightMm": _f(p.get("heightMm"), height_mm),
                "profileSeries": _str(p.get("profileSeries") or ""),
                "mullionSize": _str(p.get("mullionSize") or ""),
                "doorSize": _str(p.get("doorSize") or ""),
            })
    return out


def derive_casement_profile_cuts(
    setup: Mapping[str, Any] | None,
    *,
    width_mm: float,
    height_mm: float,
    casement_layout: Mapping[str, Any] | None = None,
    mullion_size: str | None = None,
    door_size: str | None = None,
    colour: Any = None,
    coating_multiplier: float | None = None,
    series_id: str | None = None,
    glass_kind: str | None = None,
    leaf_sizes: Sequence[Mapping[str, Any]] = (),
    subdivision_mullions: Sequence[tuple[str, float]] | None = None,
    workshop_plan: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Cut list from what is on the canvas — only profiles actually used."""
    if not isinstance(setup, Mapping):
        return {"lines": [], "cutsM": [], "counts": {}}
    norm = normalize_setup(setup) if setup.get("type") or setup.get("casement") else setup
    cm = norm.get("casement") if isinstance(norm.get("casement"), Mapping) else None
    if not isinstance(cm, Mapping):
        return {"lines": [], "cutsM": [], "counts": {}}

    # Honour per-design slim/big overrides
    cm = dict(cm)
    if mullion_size in ("slim", "big"):
        mull = dict(cm.get("mullions") or {})
        mull["active"] = mullion_size
        cm["mullions"] = mull
    if door_size in ("slim", "big"):
        doors = dict(cm.get("doors") or {})
        doors["active"] = door_size
        cm["doors"] = doors

    sid = _str(series_id) or _str((setup or {}).get("id") or (setup or {}).get("series") or "")
    secs = _active_casement_sections(cm, series_id=sid or None, glass_kind=glass_kind)
    W = max(_f(width_mm), 1.0)
    H = max(_f(height_mm), 1.0)
    panels = _flatten_layout(casement_layout, width_mm=W, height_mm=H)
    if not panels:
        panels = [{"bandIndex": 0, "index": 0, "role": "openable", "widthMm": W, "heightMm": H}]

    if len(leaf_sizes) == len(panels):
        for panel, sizes in zip(panels, leaf_sizes):
            panel["leafWidthMm"] = sizes["widthMm"]
            panel["leafHeightMm"] = sizes["heightMm"]
            panel["clipWidthMm"] = sizes["glazingWidthMm"]
            panel["clipHeightMm"] = sizes["glazingHeightMm"]

    bands: dict[int, list[dict[str, Any]]] = {}
    for p in panels:
        bands.setdefault(int(p["bandIndex"]), []).append(p)
    n_bands = len(bands)
    band_heights = {
        bi: max((_f(p["heightMm"]) for p in plist), default=H / max(n_bands, 1))
        for bi, plist in bands.items()
    }

    lines: list[dict[str, Any]] = []
    cuts_m: list[float] = []
    cut_specs: list[dict[str, Any]] = []
    coat_mult = coating_multiplier
    series_label = sid or _str((setup or {}).get("id") or (setup or {}).get("series") or "")

    def add_profile(
        name: str,
        length_m: float,
        qty: float,
        sec: Mapping[str, Any],
        *,
        use: str,
        remarks: str = "",
    ) -> None:
        if qty <= 0 or length_m <= 0:
            return
        s = normalize_section(sec) if isinstance(sec, Mapping) else {}
        rate_m = _section_rate_per_m(s)
        coat_m = _coating_per_m(s, colour=colour, coating_multiplier=coat_mult)
        total_m = length_m * qty
        n_int = int(max(round(qty), 1))
        for _ in range(n_int):
            cuts_m.append(length_m)
        if abs(qty - round(qty)) > 1e-6:
            cuts_m.append(length_m * (qty - int(qty)))
        al_amt = total_m * rate_m
        coat_amt = total_m * coat_m
        amount = al_amt + coat_amt
        display = _str(s.get("name")) or name
        kg_m = _section_weight_kg_per_m(s)
        pcs = int(round(qty)) if abs(qty - round(qty)) < 1e-6 else round(qty, 4)
        std_m = _section_std_m(s, fallback=3.0)
        ident = _section_identity(s, series=series_label, use=use)
        key = _section_pool_key(s, series=series_label, colour=_str(colour), use=use)
        piece_count = n_int
        if abs(qty - round(qty)) > 1e-6:
            piece_count += 1
        for i in range(piece_count):
            Lm = length_m if i < n_int else length_m * (qty - int(qty))
            if Lm <= 0:
                continue
            cut_specs.append({
                "lengthM": Lm,
                "key": key,
                "stdM": std_m,
                "aluminiumPerM": rate_m,
                "coatingPerM": coat_m,
                "weightKgPerM": round(kg_m, 4) if kg_m else None,
                "sectionName": display,
                "series": series_label,
                "seriesId": ident["seriesId"] or series_label,
                "sectionId": ident["sectionId"],
                "role": ident["role"] or use,
                "colour": _str(colour),
                "use": use,
            })
        lines.append({
            "category": "profile",
            "name": display,
            "use": use,
            "role": ident["role"] or use,
            "roleLabel": ident.get("roleLabel") or use.replace("_", " "),
            "seriesId": ident["seriesId"] or series_label,
            "sectionId": ident["sectionId"],
            "qty": round(qty, 4),
            "pcs": pcs,
            "lengthM": round(length_m, 4),
            "metres": round(total_m, 4),
            "unit": "RM",
            "unitRate": round(rate_m + coat_m, 4),
            "aluminiumPerM": round(rate_m, 4),
            "coatingPerM": round(coat_m, 4),
            "aluminiumAmount": round(al_amt, 2),
            "coatingAmount": round(coat_amt, 2),
            "amount": round(amount, 2),
            "rateUnit": _str(s.get("rateUnit") or "kg"),
            "catalogueName": display,
            "remarks": remarks,
            "sides": _str(remarks) or use.replace("_", " "),
            "stock": _section_stock_label(s, fallback_std_m=std_m),
            "stdLengthM": round(std_m, 4),
            "sectionKey": key,
            "weightKgPerM": round(kg_m, 4) if kg_m else None,
            "weightKg": round(kg_m * total_m, 3) if kg_m else None,
            "colour": _str(colour),
        })

    if workshop_plan:
        roles = [p["position"].rsplit("(", 1)[-1].rstrip(")") for p in workshop_plan["panes"]]
        roles = [_role(role) for role in roles]
        side = sum(role in ("openable", "door") for role in roles)
        top = roles.count("top_hung")
        cuts = workshop_plan["cuts"]
        for c in cuts:
            use = c["use"]
            sec = secs[{"outer_frame": "frame", "mullion": "mullion", "door": "door", "glass_clip": "clip"}[use]]
            sec = {**sec, "name": c["name"], "sectionId": c["sectionId"],
                   "weightKgPerM": c["weightKgPerM"], "weightUnit": "m"}
            add_profile(c["name"], c["lengthM"], c["qty"], sec, use=use, remarks=c["sides"])
        return {
            "lines": lines, "cutsM": cuts_m, "cutSpecs": cut_specs, "panels": panels,
            "doorPerimeterM": sum(c["lengthM"] * c["qty"] for c in cuts if c["use"] == "door"),
            "missingClip": False,
            "counts": {
                "bands": n_bands, "panels": len(roles), "sideSwingDoors": side, "topHungDoors": top,
                "operable": side + top, "fixed": roles.count("fix"),
                "mullionCount": sum(c["qty"] for c in cuts if c["use"] == "mullion"),
                "mullionSize": secs["mullionSize"], "doorSize": secs["doorSize"], "hasClip": True,
            },
            "sections": secs,
        }

    # Outer frame — always used
    frame = secs["frame"]
    add_profile("Outer frame · top", W / 1000.0, 1, frame, use="outer_frame", remarks="top")
    add_profile("Outer frame · left", H / 1000.0, 1, frame, use="outer_frame", remarks="left")
    add_profile("Outer frame · right", H / 1000.0, 1, frame, use="outer_frame", remarks="right")
    if secs["includeBottom"]:
        add_profile("Outer frame · bottom", W / 1000.0, 1, frame, use="outer_frame", remarks="bottom")

    # Mullions only where divides exist (horizontal transoms + verticals per band)
    mull = secs["mullion"]
    if subdivision_mullions is not None:
        for axis, span in subdivision_mullions:
            add_profile(f"Mullion · {axis} ({secs['mullionSize']})", span / 1000.0, 1, mull,
                        use="mullion", remarks="subdivided casement estimate")
    else:
        sorted_bi = sorted(bands.keys())
        for i, bi in enumerate(sorted_bi[:-1]):
            # Horizontal mullion / transom under band bi
            add_profile(
                f"Mullion · H ({secs['mullionSize']})",
                W / 1000.0,
                1,
                mull,
                use="mullion",
                remarks=f"transom under row {bi + 1}",
            )
        for bi, plist in bands.items():
            n = len(plist)
            bh = band_heights.get(bi, H)
            if n >= 2:
                add_profile(
                    f"Mullion · V ({secs['mullionSize']})",
                    bh / 1000.0,
                    float(n - 1),
                    mull,
                    use="mullion",
                    remarks=f"row {bi + 1} verticals ×{n - 1}",
                )

    # Door / openable / top_hung leaves — door sections only (never mullion)
    door = secs["door"]
    kind = secs["kind"]
    operable = [p for p in panels if p["role"] in ("openable", "door", "top_hung")]
    side_n = sum(1 for p in operable if p["role"] in ("openable", "door"))
    top_n = sum(1 for p in operable if p["role"] == "top_hung")
    for p in operable:
        pw = _f(p.get("leafWidthMm", p["widthMm"])) / 1000
        ph = _f(p.get("leafHeightMm", p["heightMm"])) / 1000
        if kind == "stile":
            doors_map = cm.get("doors") if isinstance(cm.get("doors"), Mapping) else {}
            for label, key, length, q in (
                ("Hinge side", "hingeSide", ph, 1),
                ("Lock side", "lockSide", ph, 1),
                ("Top", "top", pw, 1),
                ("Bottom", "bottom", pw, 1),
            ):
                sec = doors_map.get(key) or door
                add_profile(
                    f"Door · {label}",
                    length,
                    q,
                    sec if isinstance(sec, Mapping) else door,
                    use="door",
                    remarks=f"{p['role']} R{p['bandIndex']+1}P{p['index']+1}",
                )
        else:
            # 2 verticals + top + bottom of door section
            add_profile("Door · vertical", ph, 2, door, use="door", remarks=p["role"])
            add_profile("Door · top/bottom", pw, 2, door, use="door", remarks=p["role"])

    # Fixed / sliding-in-casement lites — glass clips (v2 + h2 per lite) from series
    clip = secs.get("clip") if isinstance(secs.get("clip"), Mapping) else {}
    fixed_panels = [p for p in panels if p["role"] in ("fix", "sliding")]
    integral_sg = "no need clip" in _str(door.get("name")).lower() and not any(
        token in _str(glass_kind).lower() for token in ("dgu", "double", "igu")
    )
    clipped_panels = fixed_panels if integral_sg or kind == "stile" else fixed_panels + operable
    for p in clipped_panels:
        if not clip or not (
            _str(clip.get("name"))
            or _f(clip.get("weightKgPerM")) > 0
            or _f(clip.get("rate")) > 0
        ):
            break
        pw = _f(p.get("clipWidthMm", p["widthMm"])) / 1000
        # Fixed-lite vertical beads run the full rebate height. The horizontal
        # clear span already deducts both vertical bead faces; don't deduct again.
        if p["role"] == "fix":
            ph = _f(p.get("leafHeightMm", p["heightMm"])) / 1000
        else:
            ph = _f(p.get("clipHeightMm", p["heightMm"])) / 1000
        add_profile(
            f"Glass clip · vertical",
            ph,
            2,
            clip,
            use="glass_clip",
            remarks=f"{p['role']} R{p['bandIndex']+1}P{p['index']+1}",
        )
        add_profile(
            f"Glass clip · horizontal",
            pw,
            2,
            clip,
            use="glass_clip",
            remarks=f"{p['role']} R{p['bandIndex']+1}P{p['index']+1}",
        )

    fixed_n = len(fixed_panels)
    mullion_pcs = (len(subdivision_mullions) if subdivision_mullions is not None else
                   sum(max(len(plist) - 1, 0) for plist in bands.values()) + max(n_bands - 1, 0))
    return {
        "lines": lines,
        "cutsM": cuts_m,
        "cutSpecs": cut_specs,
        "doorPerimeterM": sum(2 * (p.get("leafWidthMm", p["widthMm"]) + p.get("leafHeightMm", p["heightMm"])) / 1000 for p in operable),
        "panels": panels,
        "missingClip": bool(clipped_panels and not _is_real_clip_section(clip)),
        "counts": {
            "bands": n_bands,
            "panels": len(panels),
            "sideSwingDoors": side_n,
            "topHungDoors": top_n,
            "operable": len(operable),
            "fixed": fixed_n,
            "mullionCount": mullion_pcs,
            "mullionSize": secs["mullionSize"],
            "doorSize": secs["doorSize"],
            "hasClip": bool(
                clip
                and (
                    _str(clip.get("name"))
                    or _f(clip.get("weightKgPerM")) > 0
                    or _f(clip.get("rate")) > 0
                )
            ),
        },
        "sections": secs,
    }


def _glass_order_area_sft(line, *, width_mm, height_mm, product=None, setup=None, layout=None):
    """Order individual panes from the daylight rectangles used by the window drawing."""
    from WEOS.factory.geometry_engine import compute_two_track_layout, supports_three_track_fixed_stack
    from WEOS.factory.glass_sizing import preview_from_profile
    from WEOS.factory.layout_options import line_layout_options
    from WEOS.factory.product_setup import derive_section_sizes

    product = product or {}
    setup = setup or {}
    opts = line_layout_options(line)
    casement = setup.get("type") == "casement" or layout is not None
    count = max(int(opts.get("glassCount") or line.get("glassShutters") or (1 if casement else 2)), 1)
    sizes = derive_section_sizes(setup)
    sizes.update(opts.get("sectionSizes") or {})
    from WEOS.factory.layout_options import casement_panel_subdivision
    local_division = any(casement_panel_subdivision(p)
                         for band in (layout or {}).get("bands", ()) if isinstance(band, Mapping)
                         for p in band.get("panels", ()))
    subdivision_mullions = None
    panes = []
    leaf_sizes = []
    geometry = product.get("geometry")
    if geometry and not casement and supports_three_track_fixed_stack(setup):
        geometry = {**geometry, "threeTrackFixedStack": True}
    if geometry and width_mm > 0 and height_mm > 0:
        system = str(opts.get("system") or "sliding")
        drawing = compute_two_track_layout(
            width_mm, height_mm, geometry,
            system="casement" if casement else system if system in {"sliding", "telescopic", "synchron"} else "sliding",
            partitions=opts.get("partitions"), glass_count=count,
            mesh=bool(opts.get("mesh")), mesh_count=opts.get("meshCount"),
            track_count=opts.get("trackCount"), opening=opts.get("opening"),
            opening_side=opts.get("openingSide"),
            fixed_shutters=opts.get("fixedShutters") if not casement else None,
            section_sizes=sizes, casement_layout=layout,
            sash_overlap_mm=opts.get("sashOverlapMm"),
            mullion_gap_mm=opts.get("mullionGapMm") or sizes.get("mullion"),
        )
        if local_division:
            subdivision_mullions = [("H", r.width) if r.width > r.height else ("V", r.height)
                                    for r in drawing.mullions]
        shutters = [s for s in drawing.shutters if s.role == "glass"]
        leaf_sizes = [{"widthMm": s.outer.width, "heightMm": s.outer.height,
                       "glazingWidthMm": s.glass.width, "glazingHeightMm": s.glass.height,
                       "trackDepth": s.depth}
                      for s in shutters]
        openings = [(s.glass, not casement and i > 0, not casement and i < len(shutters) - 1)
                    for i, s in enumerate(shutters)]
        openings.extend((fp.glass, False, False) for fp in drawing.fix_panels)
        for rect, left, right in openings:
            sized = preview_from_profile(
                product.get("glass"), clear_width_mm=rect.width, clear_height_mm=rect.height,
                interlock_left=left, interlock_right=right,
            )
            panes.append((sized["glassWidthMm"], sized["glassHeightMm"]))
    basis = "pane_after_deductions"
    if product.get("_engineProductId") and product["_engineProductId"] != product.get("id"):
        basis = "linked profile geometry"
    if not panes:
        basis = "nominal — verify series glass deductions"
        panels = _flatten_layout(layout, width_mm=width_mm, height_mm=height_mm) if casement else []
        panes = [(p["widthMm"], p["heightMm"]) for p in panels] or [(width_mm / count, height_mm)] * count
    return {
        "leafSizes": leaf_sizes,
        "localDivision": local_division,
        "subdivisionMullions": subdivision_mullions,
        "panes": [{"widthMm": w, "heightMm": h} for w, h in panes],
        "paneCount": len(panes), "paneWidthMm": panes[0][0], "paneHeightMm": panes[0][1],
        "areaSft": sum(w * h for w, h in panes) / 92903.04,
        "perimeterM": sum(2 * (w + h) for w, h in panes) / 1000,
        "basis": basis,
    }


def _window_mass_hardware_fields(row):
    return {k: row[k] for k in ("id", "hardwareId", "weightKg", "weightKgPerUnit", "weightKgPerM")
            if k in row}


def _hardware_mass(row, catalogue_cache):
    from WEOS.factory.hardware_catalogue import get_hardware

    unit_map = {"NOS":"PC", "PCS":"PC", "FT":"RFT", "RM":"M", "RMT":"M"}
    unit = _str(row.get("unit")).upper()
    unit = unit_map.get(unit, unit)
    qty = _f(row.get("qty"))
    length_factor = {"RFT":.3048,"M":1}.get(unit)
    per_m = _f(row.get("weightKgPerM"))
    per_unit = _f(row.get("weightKgPerUnit") or row.get("weightKg"))
    item_id = _str(row.get("id") or row.get("hardwareId"))
    if not per_m and not per_unit and item_id:
        if item_id not in catalogue_cache:
            try:
                catalogue_cache[item_id] = get_hardware(item_id)
            except FileNotFoundError:
                catalogue_cache[item_id] = {}
        selected = catalogue_cache[item_id]
        stock_unit = _str(selected.get("unit")).upper()
        if unit_map.get(stock_unit, stock_unit) == unit and selected.get("status") != "inactive":
            per_unit = _f(selected.get("weightKg"))
    # Load capacity is deliberately not used as physical hardware mass.
    mass = qty * per_m * length_factor if length_factor and per_m > 0 else qty * per_unit
    return mass if 0 < mass < math.inf else None


def _window_unit_weight(cuts, panes, glass_id, *, estimated, hardware=None, rails=(), mesh=(), unverified=()):
    """Physical cut components; no allowance is included in known payload."""
    from WEOS.factory.glass_catalogue import get_glass, glass_weight

    al_mass, al_missing = [], []
    for c in cuts:
        kg = _f(c.get("lengthM")) * _f(c.get("weightKgPerM"))
        if 0 < kg < math.inf:
            al_mass.append(kg)
        else:
            al_missing.append(_str(c.get("sectionName")) or "Profile")
    al_known = sum(al_mass) if al_mass else None
    al_kg = al_known if not al_missing else None
    pane_kg = []
    try:
        spec = get_glass(_str(glass_id)) if glass_id else None
    except (FileNotFoundError, KeyError, TypeError, ValueError):
        spec = None
    if spec:
        kind = _str(spec.get("makeup")).lower()
        layers = spec.get("layersMm") or []
        needed = 3 if "lam" in kind and "dgu" in kind else 2 if kind in ("dgu", "laminated") else 0
        known = (len(layers) >= needed and all(_f(layer) > 0 for layer in layers[:needed])
                 if needed else _f(spec.get("thicknessMm") or (layers[0] if layers else None)) > 0)
        if known:
            for p in panes:
                try:
                    w, h, repeats = _f(p["widthMm"]), _f(p["heightMm"]), _f(p.get("qty"), 1.0)
                    if not (0 < w < math.inf and 0 < h < math.inf and repeats > 0 and repeats.is_integer()):
                        continue
                    kg = _f(glass_weight(spec, width_mm=w, height_mm=h, qty=repeats)["weightKg"])
                    if 0 < kg < math.inf:
                        pane_kg.append(kg)
                except (KeyError, TypeError, ValueError):
                    continue
    glass_known = sum(pane_kg) if pane_kg else None
    glass_kg = glass_known if len(pane_kg) == len(panes) else None

    hw_mass, hw_missing, extra_mass, extra_missing = [], [], [], []
    catalogue_cache = {}  # local to this window; never shared across workspaces
    if hardware is None:
        hw_missing.append("Fittings and seals (confirmed mass)")
    for row in hardware or ():
        if _f(row.get("qty")) <= 0 or row.get("source") == "track_rail":
            continue
        kg = _hardware_mass(row, catalogue_cache)
        if kg is not None:
            hw_mass.append(kg)
        else:
            hw_missing.append(_str(row.get("name")) or "Fittings and seals")
    for row in rails:
        kg = _f(row.get("lengthM")) * _f(row.get("pcs")) * _f(row.get("weightKgPerM"))
        if 0 < kg < math.inf:
            extra_mass.append(kg)
        else:
            extra_missing.append(_str(row.get("name")) or "Separate track rail")
    for row in mesh:
        sft = _f(row.get("areaSft"))
        kg_per_sft = _f(row.get("weightKgPerSqft"))
        if kg_per_sft <= 0:
            kg_per_sft = _f(row.get("weightKgPerSqm")) * .09290304
        kg = sft * kg_per_sft
        if 0 < kg < math.inf:
            extra_mass.append(kg)
        else:
            extra_missing.append("Mesh fabric")
    missing = list(dict.fromkeys(
        (al_missing or (["Aluminium cut lengths and weights"] if al_known is None else []))
        + (["Glass cut sizes or glass specification"] if glass_kg is None else [])
        + hw_missing + extra_missing + list(unverified)))
    known_values = [v for v in (al_known, glass_known, *hw_mass, *extra_mass) if v is not None]
    known_sum = sum(known_values) if known_values else None
    result = {"aluminiumKg": round(al_kg, 3) if al_kg is not None else None,
              "glassKg": round(glass_kg, 3) if glass_kg is not None else None,
              "hardwareKg": round(sum(hw_mass), 3) if not hw_missing else None,
              "totalKg": round(known_sum, 3) if not missing and known_sum is not None else None,
              "estimatedGeometry": bool(estimated)}
    if extra_mass:
        result["knownAdditionalMaterialKg"] = round(sum(extra_mass),3)
    if missing:
        if glass_known is not None and glass_kg is None:
            result["knownGlassKg"] = round(glass_known, 3)
        result["knownAluminiumKg"] = round(al_known, 3) if al_known is not None else None
        if hw_mass and hw_missing:
            result["knownHardwareKg"] = round(sum(hw_mass),3)
        if hw_missing:
            result["hardwareAllowanceKg"] = 2.0  # Historic planning number, not verified weight.
        result["missingComponents"] = missing
        result["knownSubtotalKg"] = round(known_sum, 3) if known_sum is not None else None
    return result


def _glass_cost(line: Mapping[str, Any], *, width_mm: float, height_mm: float, qty: float, order: Mapping[str, Any]) -> dict[str, Any]:
    area_sft = _f(order.get("areaSft"))
    rate = 0.0
    source_unit = "sqft"
    rate_source = None
    name = _str(line.get("glass") or line.get("glassName") or "Glass")
    breakdown = None
    gid = _str(line.get("glass"))
    thickness_mm = None
    glass_colour = None
    pack_name = None
    kind = None
    g: Mapping[str, Any] | None = None
    try:
        from WEOS.factory.glass_catalogue import (
            cart_glass_options,
            clear_tuff_rate,
            commercial_rate_for_spec,
            get_glass,
        )

        g = get_glass(gid) if gid else None
        if isinstance(g, Mapping):
            name = _str(g.get("name") or g.get("label") or g.get("displayName") or name)
            pack_name = name
            rate = _f(g.get("rate") or g.get("ratePerSft") or g.get("ratePerSqft"))
            source_unit = _str(g.get("rateUnit")).lower() if g.get("rate") else "sqft"
            rate_source = "catalogue"
            thickness_mm = g.get("thicknessMm") or g.get("overallMm")
            glass_colour = _str(g.get("colour") or g.get("color") or "")
            kind = _str(g.get("makeup") or g.get("kind") or g.get("type") or "")
            if isinstance(g.get("rateBreakdown"), Mapping):
                breakdown = dict(g["rateBreakdown"])
            priced = commercial_rate_for_spec(g)
            if priced and str(g.get("makeup") or "").lower() in ("dgu", "laminated"):
                # The saved rate editor marks a vendor's explicit pack price.
                # Normal library seed packs still use engineering defaults.
                if g.get("usesSavedRate") is True:
                    priced = None
            if priced and str(g.get("makeup") or "").lower() in ("dgu", "laminated"):
                rate = _f(priced.get("rate"), rate)
                if priced.get("rate") is not None:
                    source_unit = _str(priced.get("rateUnit")).lower() or "sqft"
                    rate_source = "commercial_formula"
                if isinstance(priced.get("rateBreakdown"), Mapping):
                    breakdown = dict(priced["rateBreakdown"])
            # Never leave catalogue glass at ₹0 — fall back to commercial leaf rates.
            if rate <= 0:
                thk = _f(thickness_mm) or 5.0
                leaf = clear_tuff_rate(thk)
                if leaf:
                    tough = bool(g.get("toughened"))
                    rate = float(leaf) if tough else round(float(leaf) * 0.7, 2)
                    source_unit, rate_source = "sqft", "commercial_fallback"
                    breakdown = {
                        "leafRate": rate,
                        "formula": "fallback clear-tuff leaf" if tough else "fallback annealed (~70% of tuff)",
                    }
        if rate <= 0 and gid:
            for opt in cart_glass_options(merge_library=True):
                if str(opt.get("id") or "") == gid:
                    rate = _f(opt.get("rate") or opt.get("ratePerSft"))
                    source_unit = _str(opt.get("rateUnit")).lower() if opt.get("rate") else "sqft"
                    rate_source = "cart_catalogue"
                    name = _str(opt.get("label") or opt.get("name") or name)
                    pack_name = name
                    thickness_mm = opt.get("thicknessMm") or thickness_mm
                    glass_colour = _str(opt.get("colour") or glass_colour or "")
                    kind = _str(opt.get("makeup") or kind or "")
                    if isinstance(opt.get("rateBreakdown"), Mapping):
                        breakdown = dict(opt["rateBreakdown"])
                    priced = commercial_rate_for_spec(opt)
                    if priced and str(opt.get("makeup") or "").lower() in ("dgu", "laminated"):
                        rate = _f(priced.get("rate"), rate)
                        if priced.get("rate") is not None:
                            source_unit = _str(priced.get("rateUnit")).lower() or "sqft"
                            rate_source = "commercial_formula"
                        if isinstance(priced.get("rateBreakdown"), Mapping):
                            breakdown = dict(priced["rateBreakdown"])
                    if rate <= 0:
                        thk = _f(thickness_mm) or 5.0
                        leaf = clear_tuff_rate(thk)
                        if leaf:
                            tough = bool(opt.get("toughened"))
                            rate = float(leaf) if tough else round(float(leaf) * 0.7, 2)
                            source_unit, rate_source = "sqft", "commercial_fallback"
                    break
    except Exception:
        pass
    # Quote-line override is the existing ₹/sq ft override; catalogue inputs
    # may instead be ₹/m². Keep unitRate in ₹/sq ft for existing callers.
    override = line.get("glassRate") or (line.get("options") or {}).get("glassRate")
    if override is not None and override != "":
        try:
            rate = float(override)
            source_unit, rate_source = "sqft", "line_override"
        except (TypeError, ValueError):
            pass
    source_unit = "sqm" if source_unit == "sqm" else "sqft"
    normalized_rate = rate * 92903.04 / 1_000_000 if source_unit == "sqm" else rate
    q = max(qty, 1.0)
    amt = area_sft * normalized_rate * q
    out = {
        "name": name,
        "packName": pack_name or name,
        "areaSft": round(area_sft * q, 3),
        "widthMm": round(_f(order.get("paneWidthMm"), width_mm), 1),
        "heightMm": round(_f(order.get("paneHeightMm"), height_mm), 1),
        "panes": order["panes"],
        "sizeLabel": " + ".join(f"{p['widthMm']:g}×{p['heightMm']:g} mm" for p in order["panes"]),
        "paneCount": order.get("paneCount"),
        "areaBasis": order.get("basis"),
        "qty": q,
        "thicknessMm": _f(thickness_mm) if thickness_mm is not None else None,
        "colour": glass_colour or None,
        "kind": kind or None,
        "unitRate": normalized_rate,
        "unitRateUnit": "sqft",
        "sourceRate": rate if rate_source else None,
        "sourceRateUnit": source_unit if rate_source else None,
        "rateSource": rate_source,
        "amount": round(amt, 2),
        "catalogueName": name,
        "glassId": gid or None,
    }
    if breakdown:
        out["rateBreakdown"] = breakdown
    return out


def c40_gallery_preset_marker(line):
    """Return (present, validated id) for explicit CX gallery recipes only."""
    import re
    options=line.get("options") if isinstance(line.get("options"),Mapping) else {}
    vals=[x for x in (line.get("nativeWindowPresetId"),options.get("nativeWindowPresetId"))
          if x is not None and x!=""]
    if not vals:
        return False,None
    if any(not isinstance(x,str) or not re.fullmatch(r"CX[0-9]{3}",x) for x in vals) or len(set(vals))!=1:
        return True,None
    marker=vals[0]; number=int(marker[2:])
    # The native gallery excluded five-column preview truncation and one duplicate.
    if not 1<=number<=68 or number in {4,6,9,33,54}:
        return True,None
    return True,marker


def _c40_gallery_hold(marker,reason,*,candidate=None):
    result={"ok":True,"costEngine":"live","system":"casement","reason":"c40_gallery_workshop_hold",
            "blockedFinalCost":True,"costComplete":False,"geometryVerified":False,
            "costIssues":[reason],"total":0.0,"unitTotal":0.0,"suggestedRate":None,
            "nativeWindowPresetId":marker}
    if candidate:
        panes=candidate.get("panes") or []
        result["glass"]={"panes":panes,"paneCount":len(panes),"areaBasis":"HOLD — workshop candidate only"}
    return result


def _c40_gallery_layout_supported(line,layout,cm,series_id,glass_kind,mull_ov,door_ov):
    """Check the actual selected setup, not dimensions inferred from preset name."""
    opts=line.get("options") if isinstance(line.get("options"),Mapping) else {}
    bands=(layout or {}).get("bands")
    if not isinstance(bands,(list,tuple)) or not 1<=len(bands)<=3:
        return False
    if any(not isinstance(b,Mapping) or not isinstance(b.get("panels"),(list,tuple))
           or not 1<=len(b["panels"])<=4 for b in bands):
        return False
    for b in bands:
        for p in b["panels"]:
            if (not isinstance(p,Mapping) or p.get("role") not in {"fix","openable","top_hung"}
                    or p.get("doorSize") not in (None,"","slim")
                    or p.get("mullionSize") not in (None,"","slim")
                    or p.get("profileSeries") not in (None,"",series_id)):
                return False
            split=p.get("subdivision")
            if split:
                if not isinstance(split,Mapping) or split.get("axis") not in {"horizontal","vertical"}:
                    return False
                children=split.get("children")
                if not isinstance(children,(list,tuple)) or len(children)!=2 or any(
                    not isinstance(c,Mapping) or c.get("role") not in {"fix","openable","top_hung"}
                    or c.get("profileSeries") not in (None,"",series_id) for c in children):
                    return False
    for obj in (line,opts,layout or {}):
        if obj.get("frameVariant") not in (None,"","plain") or obj.get("outerFrameType") not in (None,"","plain") or obj.get("frameType") not in (None,"","plain"):
            return False
        if obj.get("topShape") not in (None,"","flat","rectangular","rectangle") or obj.get("curveRiseMm"):
            return False
        if str(obj.get("frameMaterial") or "aluminium").lower() not in {"aluminium","aluminum","al"}:
            return False
        pf=obj.get("panelFill")
        if isinstance(pf,Mapping) and pf.get("fillType") not in (None,"","glass"):
            return False
    if (line.get("partitions") or opts.get("partitions") or mull_ov not in ("","slim")
            or door_ov not in ("","slim")):
        return False
    frame=cm.get("outerFrame") or {}
    if (frame.get("activeVariant") not in (None,"","plain")
        or (cm.get("mullions") or {}).get("active") not in (None,"","slim")
        or (cm.get("doors") or {}).get("active") not in (None,"","slim")):
        return False
    # Owner-approved workshop rule is for specific physical sections. Vendor
    # rates may differ, but a changed section face/depth does not inherit it.
    active=_active_casement_sections(cm,series_id=series_id,glass_kind=glass_kind)
    dimensions={"frame":(38.6,40),"mullion":(53.5,40),"door":(40,50.8)}
    return all(abs(_f(active[k].get("wMm"))-wh[0])<.1 and abs(_f(active[k].get("hMm"))-wh[1])<.1
               for k,wh in dimensions.items())


def compute_casement_design_cost(
    line: Mapping[str, Any],
    *,
    product: Mapping[str, Any] | None = None,
    setup: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Actual casement cost from canvas layout + series setup rates."""
    product = product if isinstance(product, Mapping) else {}
    from WEOS.factory.glass_compatibility import line_glass_issue, incompatible_cost
    compatibility_issue = line_glass_issue(line, product)
    if compatibility_issue:
        return incompatible_cost(compatibility_issue)
    setup_blob = resolve_costing_setup(line, product=product, setup=setup)
    if not isinstance(setup_blob, Mapping):
        return {"ok": False, "costEngine": "stub", "reason": "no_setup", "total": 0.0}

    norm = normalize_setup(setup_blob) if not isinstance(setup_blob.get("casement"), Mapping) else setup_blob
    if not isinstance(norm.get("casement"), Mapping):
        try:
            norm = normalize_setup(setup_blob)
        except Exception:
            return {"ok": False, "costEngine": "stub", "reason": "not_casement", "total": 0.0}
    if _str(norm.get("type")).lower() != "casement" and not isinstance(norm.get("casement"), Mapping):
        return {"ok": False, "costEngine": "stub", "reason": "not_casement", "total": 0.0}

    W = _f(line.get("width"))
    H = _f(line.get("height"))
    qty = max(_f(line.get("qty") or line.get("quantity"), 1.0), 1.0)
    opts = line.get("options") if isinstance(line.get("options"), Mapping) else {}
    colour = _str(line.get("colour") or opts.get("colour") or "white")
    layout = _resolve_casement_layout_from_line(line, width_mm=W, height_mm=H)
    if layout is None and isinstance(product.get("casementLayout"), Mapping):
        layout = product.get("casementLayout")
    mull_ov = _str(
        line.get("mullionSize")
        or opts.get("mullionSize")
        or (layout or {}).get("mullionSize")
        or ""
    )
    door_ov = _str(line.get("doorSize") or opts.get("doorSize") or "")
    series_id = _str(
        product.get("id")
        or line.get("sectionSeries")
        or line.get("productId")
        or line.get("product")
        or ""
    )
    glass_kind = _str(line.get("glass") or line.get("glassName") or opts.get("glass") or "")

    gallery_present,gallery_id=c40_gallery_preset_marker(line)
    gallery_c40=series_id=="40mm_casement_standard" and gallery_present
    gallery_issues=[]
    if gallery_c40:
        if not gallery_id:
            return _c40_gallery_hold(None,"Invalid or unsupported C40 gallery preset ID.")
        # A calculated saved row can carry a pane array, not the original ID.
        glass_kind=next((v for v in (line.get("glass"),opts.get("glass"),line.get("glassName"))
                         if isinstance(v,str) and v.strip()),"")
        if not _c40_gallery_layout_supported(line,layout,norm["casement"],series_id,glass_kind,mull_ov,door_ov):
            return _c40_gallery_hold(gallery_id,"Selected C40 gallery layout or profile variant has no verified rectangular plain/slim workshop rule.")
        if not glass_kind:
            return _c40_gallery_hold(gallery_id,"Select the actual glazing specification.")
    from WEOS.factory.mixed_casement_slider import has_sliding_bay, build_sliding_bay_materials

    mixed = has_sliding_bay(layout)
    mixed_issues = []
    mixed_parts = None
    workshop = None
    if mixed:
        cm = norm["casement"]
        active_frame = (cm.get("outerFrame") or {}).get("activeVariant")
        active_mull = mull_ov or (cm.get("mullions") or {}).get("active")
        active_door = door_ov or (cm.get("doors") or {}).get("active")
        if (active_frame not in (None, "", "plain") or active_mull not in (None, "", "slim") or
                active_door not in (None, "", "slim")):
            return {"ok":True, "costEngine":"live", "blockedFinalCost":True, "reason":"unverified_mixed_host_variant", "total":0.0,
                    "mixedCasementBay":True, "costComplete":False, "geometryVerified":False,
                    "costIssues":["The selected host frame, mullion or sash variant has no verified mixed bay sizing."]}
        from WEOS.factory.c50_workshop import build_casement_workshop_plan
        candidate = build_casement_workshop_plan(
            {**line, "sectionSeries": series_id, "glass": glass_kind, "casementLayout": layout},
            mixed_host=True,
        )
        if not candidate or not candidate.get("slidingBays") or not all(c["lengthM"] for c in candidate["cuts"]):
            return {"ok": True, "costEngine": "live", "blockedFinalCost":True, "reason": "unverified_mixed_host", "total": 0.0,
                    "mixedCasementBay": True, "costComplete": False, "geometryVerified": False,
                    "costIssues": (candidate or {}).get("checks") or [
                        "This casement host has no verified clear-bay fabrication rule; no sliding cuts issued."
                    ]}
        workshop = candidate
        mixed_parts = build_sliding_bay_materials(workshop["slidingBays"], line, colour=colour, glass=glass_kind)
        mixed_issues = list(candidate.get("checks") or ()) + mixed_parts["issues"]
    # Match only the supplied standard C50 profile set. Alternate profile/track
    # sets keep their existing estimator and are not certified by this rule.
    if not mixed and (series_id == "50mm_casement_prestige"
            or (series_id == "40mm_casement_standard" and (gallery_c40 or line.get("_externalFixedModule") or
                 any(isinstance(p.get("subdivision"),Mapping) and "firstRatio" in p["subdivision"] for b in (layout or {}).get("bands",[]) for p in b.get("panels",[]) if isinstance(p,Mapping))))) and mull_ov in ("", "slim") and door_ov in ("", "slim"):
        cm = norm["casement"]
        frame = cm.get("outerFrame") or {}
        cells = [p for b in ((layout or {}).get("bands") or [{"panels": (layout or {}).get("panels")}])
                 if isinstance(b, Mapping) for p in (b.get("panels") or []) if isinstance(p, Mapping)]
        if (frame.get("activeVariant") in (None, "", "plain") and
            (mull_ov or (cm.get("mullions") or {}).get("active")) in (None, "", "slim") and
            (door_ov or (cm.get("doors") or {}).get("active")) in (None, "", "slim") and
            all(p.get("doorSize") in (None, "", "slim") and p.get("mullionSize") in (None, "", "slim")
                for p in cells)):
            from WEOS.factory.c50_workshop import build_casement_workshop_plan

            candidate = build_casement_workshop_plan({**line, "sectionSeries": series_id,
                "glass": glass_kind, "casementLayout": layout})
            if candidate and candidate["panes"] and all(c["lengthM"] for c in candidate["cuts"]):
                workshop = candidate
    if gallery_c40:
        if not workshop or workshop.get("state") not in {"sized","review"}:
            return _c40_gallery_hold(gallery_id,"Native C40 workshop geometry could not verify this modified layout.")
        # C40 DGU bead is explicitly approximate in workshop_20519.json;
        # never reuse an SGU clip rate or invent a DGU purchase rate.
        if workshop.get("glazingUnit")=="DGU":
            return _c40_gallery_hold(gallery_id,"C40 DGU exact clip profile, weight and catalogue rate require confirmation; no DGU price issued.",candidate=workshop)
        expected=_flatten_layout(layout,width_mm=W,height_mm=H)
        if len(workshop.get("panes") or [])!=len(expected):
            return _c40_gallery_hold(gallery_id,"Native C40 workshop pane count differs from the selected gallery layout.")
    if workshop:
        panes = workshop["panes"]
        order = dict(leafSizes=[], subdivisionMullions=None, localDivision=False,
                     panes=panes, paneCount=len(panes), paneWidthMm=panes[0]["widthMm"] if panes else 0,
                     paneHeightMm=panes[0]["heightMm"] if panes else 0,
                     areaSft=sum(p["widthMm"] * p["heightMm"] for p in panes) / 92903.04,
                     perimeterM=sum(2 * (p["widthMm"] + p["heightMm"]) for p in panes) / 1000,
                     basis="verified C50 cut geometry" if series_id == "50mm_casement_prestige" else "verified C40 cut geometry")
        glass_kind = workshop["glazingUnit"]
    else:
        order = _glass_order_area_sft(line, width_mm=W, height_mm=H, product=product, setup=norm, layout=layout)
    cuts = derive_casement_profile_cuts(
        norm,
        width_mm=W,
        height_mm=H,
        casement_layout=layout if isinstance(layout, Mapping) else None,
        mullion_size=mull_ov or None,
        door_size=door_ov or None,
        colour=colour,
        series_id=series_id or None,
        glass_kind=glass_kind or None,
        leaf_sizes=order["leafSizes"],
        subdivision_mullions=order["subdivisionMullions"],
        workshop_plan=workshop,
    )
    counts = cuts.get("counts") or {}
    cm = norm.get("casement") or {}
    costing = cm.get("costing") if isinstance(cm.get("costing"), Mapping) else {}
    flags = derive_casement_wastage_flags(norm)
    reuse = bool(flags.get("projectWastageReuse"))
    if costing.get("projectWastageReuse") is False:
        reuse = False
    std_m = _pick_std_m(costing)
    charge_full = bool(flags.get("chargeFullStdLength"))
    remnant_pool: dict[str, list[float]] = {}
    if isinstance(line.get("_remnantPool"), dict):
        remnant_pool = {str(k): list(v) for k, v in line["_remnantPool"].items() if isinstance(v, list)}

    coat_full = True
    if costing.get("coatFullBars") is False or costing.get("coatCutsOnly") is True:
        coat_full = False
    case_cuts = list(cuts.get("cutSpecs") or [])
    case_profiles = list(cuts.get("lines") or [])
    if mixed_parts:
        case_cuts.extend(mixed_parts["cuts"])
        case_profiles.extend(mixed_parts["profiles"])
    nest = nest_cuts_by_section(
        case_cuts,
        remnant_pool=remnant_pool,
        reuse=reuse,
        charge_full_when_split=charge_full,
        default_std_m=std_m,
        coat_full_bars=coat_full,
    )
    waste = nest.get("wastage") or {}
    al_amt, coat_amt, al_purch, coat_purch = _live_al_coat_from_nest(nest, case_profiles)
    wastage_cost = _f(nest.get("wastageCost"))  # 0 — balance already in purchased Al
    clip_amt = sum(p["aluminiumPerM"] * p["lengthM"] for p in case_cuts if p.get("use") == "glass_clip")
    profile_net = al_amt + coat_amt
    profile_purchased = al_purch + coat_purch  # materials / full-bar nest

    # Hardware from pack — only operable doors (side-swing ≠ top-hung).
    # Fixed-only layouts must not invent a phantom leaf via ``or 1``.
    side_n = float(counts.get("sideSwingDoors") or 0)
    top_n = float(counts.get("topHungDoors") or 0)
    operable = float(counts.get("operable") if counts.get("operable") is not None else (side_n + top_n))
    # Side-swing stay XOR hinge; top hung stay-only + size from Specs
    norm = _apply_casement_hw_clarity(norm, line, side_n=side_n, top_n=top_n)
    bom = apply_setup_bom(
        norm,
        width_mm=W,
        height_mm=H,
        ctx={
            "shutterCount": max(operable, 0.0),
            "leafCount": max(operable, 0.0),
            "doorPerimeterM": cuts["doorPerimeterM"],
            "glazingPerimeterM": order["perimeterM"],
            "sideSwingDoors": side_n,
            "topHungDoors": top_n,
            "mullionCount": float(counts.get("mullionCount") or 0),
            "fixedCount": float(counts.get("fixed") or 0),
            "casementLockType": _line_opt(line, "lockType", "locking", "casementHandleType"),
            "system": "casement",
        },
        shutter_count=max(operable, 0.0),
        system_type="casement",
        qty=1.0,
    )
    hw_lines = []
    hw_amt = 0.0
    for h in bom.get("hardware") or []:
        q = _f(h.get("qty"))
        r = _f(h.get("unitRate") or h.get("rate"))
        amt = q * r
        hw_amt += amt
        brand = ""
        try:
            from WEOS.factory.hardware_brands import resolve_hardware_brand
            brand = resolve_hardware_brand(h, brand=h.get("brand"), origin=h.get("origin"), name=h.get("name"))
        except Exception:
            brand = _str(h.get("brand"))
        hw_lines.append({
            "category": "hardware",
            "name": _str(h.get("name")),
            "catalogueName": _str(h.get("name")),
            "brand": brand,
            "qty": q,
            "unit": _str(h.get("unit") or "PC"),
            "unitRate": r,
            "amount": round(amt, 2),
            "remarks": _str(h.get("remarks")),
            "source": _str(h.get("source")),
            **_window_mass_hardware_fields(h),
        })
    if mixed_parts:
        hw_lines.extend(mixed_parts["hardware"])
        hw_amt += sum(_f(h.get("amount")) for h in mixed_parts["hardware"])
    epdm_amt, brush_amt, hw_other = _split_seal_hw_amounts(hw_lines)

    # Count only the host glazing in the host EPDM calculation. The child
    # glazing and seals have been independently sized by its sliding series.
    if mixed_parts:
        combined_panes = order["panes"] + mixed_parts["panes"]
        order = dict(order, panes=combined_panes, paneCount=len(combined_panes),
                     paneWidthMm=combined_panes[0]["widthMm"] if combined_panes else 0,
                     paneHeightMm=combined_panes[0]["heightMm"] if combined_panes else 0,
                     areaSft=sum(_f(p["widthMm"]) * _f(p["heightMm"]) * _f(p.get("qty"), 1)
                                 for p in combined_panes) / 92903.04,
                     basis="mixed casement and sliding bay dimensions")
    glass = _glass_cost(line, width_mm=W, height_mm=H, qty=1.0, order=order)
    glass_amt = _f(glass.get("amount"))
    mesh_pack = _mesh_fabric_pack(line)
    mesh_amt = _f(mesh_pack.get("meshCost"))

    area_sft = (W * H / 1_000_000.0) * 10.7639
    from WEOS.factory.commercial_defaults import coating_multiplier_for_colour, default_coating_brand, finish_family_for_colour
    from WEOS.factory.window_service_rates import window_service_rates_for_cost

    labour_rate, install_rate = window_service_rates_for_cost(line, costing)
    labour_amt = area_sft * labour_rate
    install_amt = area_sft * install_rate
    # Live total uses cut-metre Al/Coat (size-reactive). Purchase kept for nest report.
    material_sub = profile_net + hw_amt + glass_amt + mesh_amt
    cost_before_profit = material_sub + labour_amt + install_amt
    profit_pct = _f(costing.get("profitPercent"))
    profit_amt = cost_before_profit * (profit_pct / 100.0) if profit_pct else 0.0
    unit_total = cost_before_profit + profit_amt
    total = unit_total * qty

    suggested_rate = None
    sale_unit = "sqft"
    if costing.get("soldPerRft"):
        sale_unit = "rft"
        peri_ft = (2.0 * (W + H) / 304.8) or 1.0
        suggested_rate = round(unit_total / peri_ft, 1) if peri_ft else None
    elif area_sft > 0:
        suggested_rate = round(unit_total / area_sft, 1)

    if mixed and any(not _f(p.get("aluminiumPerM")) for p in case_profiles):
        mixed_issues.append("One or more host or sliding profile rates are missing.")
    if mixed and order["panes"] and not _f(glass.get("unitRate")):
        mixed_issues.append("Glass rate is missing.")
    if gallery_c40:
        gallery_clips=[p for p in case_profiles if p.get("use")=="glass_clip"]
        if cuts.get("missingClip") or any(not _f(p.get("aluminiumPerM")) for p in gallery_clips):
            gallery_issues.append("Exact C40 SGU glass clip catalogue rate is missing; verify before final costing.")
        if any(not _f(p.get("aluminiumPerM")) for p in case_profiles):
            gallery_issues.append("One or more C40 profile rates are missing.")
        if not _f(glass.get("unitRate")):
            gallery_issues.append("Selected glazing catalogue rate is missing.")
        required_hardware=[h for h in hw_lines if h.get("name") in {"Mullion connectors","Casement corner cleat","Casement wings angle"} or str(h.get("name","")).startswith(("Casement handle","Top-hung friction stay"))]
        if any(h["qty"]>0 and h["unitRate"]<=0 for h in required_hardware):
            gallery_issues.append("One or more required C40 casement hardware rates are missing.")
    if order["localDivision"] or mixed_issues or gallery_issues:
        suggested_rate = None  # concept layout only, not a verified factory configuration
    engine = "live" if (profile_net > 0 or hw_amt > 0 or glass_amt > 0 or mesh_amt > 0 or labour_amt > 0 or install_amt > 0) else "stub"
    try:
        coat_mult = coating_multiplier_for_colour(colour)
        finish_family = finish_family_for_colour(colour)
        coat_brand = default_coating_brand()
    except Exception:
        coat_mult = 1.0
        finish_family = "plain"
        coat_brand = ""

    return {
        "ok": True,
        "costEngine": engine,
        **({"costComplete": False, "costIssues": ["Local casement subdivision is an estimate; verify profiles, clearances and hardware before making."],
            "geometryVerified": False} if order["localDivision"] else {}),
        **({"mixedCasementBay": True, "mixedModules": mixed_parts["modules"],
            "costComplete": not mixed_issues, "costIssues": mixed_issues,
            "blockedFinalCost": bool(mixed_issues), "budgetEstimateTotal": round(total,2) if mixed_issues else None,
            "geometryVerified": not mixed_issues, "separateRailCuts": mixed_parts["rail_cuts"]}
           if mixed_parts else {}),
        **({"nativeWindowPresetId":gallery_id,"geometryVerified":True,
            "costComplete":not gallery_issues,"blockedFinalCost":bool(gallery_issues),
            "costIssues":gallery_issues,"budgetEstimateTotal":round(total,2) if gallery_issues else None}
           if gallery_c40 else {}),
        "missingClip": cuts["missingClip"],
        "missingMaterialRates": [p["name"] for p in case_profiles if not _f(p.get("aluminiumPerM"))],
        "system": "casement",
        "windowUnitWeight": _window_unit_weight(
            case_cuts + ([{"sectionName":"Glass clip"}] if cuts["missingClip"] else []),
            order["panes"], _line_opt(line, "glass", "glassId"),
            hardware=hw_lines, mesh=mesh_pack.get("meshLines") or [],
            estimated=(bool(mixed_issues) if mixed else order.get("basis") not in {"verified C50 cut geometry", "verified C40 cut geometry"}) or cuts["missingClip"],
        ),
        "currency": "INR",
        "qty": qty,
        "unitTotal": round(unit_total, 2),
        "total": round(total, 2),
        "perWindowCost": round(cost_before_profit, 2),
        "profitAmount": round(profit_amt * qty, 2),
        "profitPercent": profit_pct,
        "labourAmount": round(labour_amt * qty, 2),
        "labourPerSft": labour_rate,
        "installationAmount": round(install_amt * qty, 2),
        "installationPerSft": install_rate,
        "coatingMultiplier": coat_mult,
        "coatingFinishFamily": finish_family,
        "coatingBrand": coat_brand,
        "colour": colour,
        "materialCost": round(material_sub * qty, 2),
        "aluminiumCost": round(al_amt * qty, 2),
        **({"glassClipCost": round(clip_amt * qty, 2)} if series_id == "50mm_casement_prestige" else {}),
        "coatingCost": round(coat_amt * qty, 2),
        "aluminiumPurchaseCost": round(al_purch * qty, 2),
        "coatingPurchaseCost": round(coat_purch * qty, 2),
        "profileCost": round(profile_net * qty, 2),
        "profileNetCost": round(profile_net * qty, 2),
        "profilePurchaseCost": round(profile_purchased * qty, 2),
        "wastageCost": round(wastage_cost * qty, 2),
        "hardwareCost": round(hw_amt * qty, 2),
        "epdmCost": round(epdm_amt * qty, 2),
        "brushCost": round(brush_amt * qty, 2),
        "glassCost": round(glass_amt * qty, 2),
        "meshCost": round(mesh_amt * qty, 2),
        "wastage": waste,
        "remnants": nest.get("remnantsCreated") or [],
        "remnantPool": nest.get("remnantPool") or {},
        "profiles": case_profiles or cuts.get("lines") or [],
        "hardware": hw_lines,
        "glass": glass,
        "mesh": mesh_pack.get("mesh"),
        "meshLines": mesh_pack.get("meshLines") or [],
        "suggestedSellRate": suggested_rate,
        "costPerUnit": suggested_rate,
        "saleUnit": sale_unit,
        "areaSft": round(area_sft, 3),
        "nestGroups": nest.get("groups") or [],
        "purchasedMetres": nest.get("purchasedMetres"),
        "balanceMetres": nest.get("balanceMetres"),
        "balanceCost": nest.get("balanceCost"),
        "cutSpecs": case_cuts,
        "profileFamily": "casement",
        "counts": counts,
        "sideSwingOpenHw": _str(
            ((norm.get("casement") or {}).get("hardwarePack") or {}).get("openHardware") or "hinges"
        ),
        "sideStayInch": ((norm.get("casement") or {}).get("hardwarePack") or {}).get("stay", {}).get("selectedInch")
        if isinstance(((norm.get("casement") or {}).get("hardwarePack") or {}).get("stay"), Mapping)
        else None,
        "topHungStayInch": (
            ((norm.get("casement") or {}).get("hardwarePack") or {}).get("topHungStay", {}).get("selectedInch")
            if isinstance(((norm.get("casement") or {}).get("hardwarePack") or {}).get("topHungStay"), Mapping)
            else None
        ),
        "breakdown": {
            "aluminium": round(al_amt, 2),
            "coating": round(coat_amt, 2),
            "profiles": round(profile_net, 2),
            "wastage": round(wastage_cost, 2),
            "balance": round(_f(nest.get("balanceCost")), 2),
            "epdm": round(epdm_amt, 2),
            "brush": round(brush_amt, 2),
            "hardware": round(hw_other, 2),
            "glass": round(glass_amt, 2),
            "mesh": round(mesh_amt, 2),
            "labour": round(labour_amt, 2),
            "installation": round(install_amt, 2),
            "profit": round(profit_amt, 2),
        },
    }


def _try_load_setup(product_id: str | None) -> dict[str, Any] | None:
    pid = _str(product_id)
    if not pid:
        return None
    try:
        from WEOS.factory.product_loader import load_product

        doc = load_product(pid, strict=False)
        setup = doc.get("setup") if isinstance(doc.get("setup"), Mapping) else None
        return dict(setup) if isinstance(setup, Mapping) else None
    except Exception:
        return None


def _setup_from_catalogue_profiles(product: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Build a minimal sliding setup from catalogue.profiles when Series Setup is missing."""
    if not isinstance(product, Mapping):
        return None
    cat = product.get("catalogue") if isinstance(product.get("catalogue"), Mapping) else {}
    profiles = list(cat.get("profiles") or [])
    if not profiles:
        return None
    try:
        from WEOS.factory.profile_hardware_import import _build_sliding_setup, _setup_section_from_row
    except Exception:
        _build_sliding_setup = None  # type: ignore
    # Convert catalogue profiles → import section rows (preserve weight/dims; default Al ₹450/kg)
    sections: list[dict[str, Any]] = []
    for p in profiles:
        if not isinstance(p, Mapping):
            continue
        row = {
            "name": p.get("name") or "",
            "usage": p.get("usage") or "",
            "usageLabel": p.get("usageLabel") or "",
            "widthMm": p.get("widthMm"),
            "sectionDepthMm": p.get("sectionDepthMm"),
            "weightKgPerMtr": p.get("weightKgPerMtr") or p.get("weightKgPerM"),
            "wallThicknessMm": p.get("wallThicknessMm"),
            "standardLength": p.get("standardLength"),
            "trackCount": p.get("trackCount"),
            "rate": p.get("rate") or 0,
            "rateUnit": p.get("rateUnit") or "kg",
            "coatingCost": p.get("coatingCost") or 0,
            "coatingUnit": p.get("coatingUnit") or "rft",
            "use": p.get("use") or p.get("usageLabel") or "",
            "pcsVertical": p.get("pcsVertical"),
            "pcsHorizontal": p.get("pcsHorizontal"),
            "allSidesSame": p.get("allSidesSame"),
            "bomHint": p.get("bomHint"),
            "designNote": p.get("designNote"),
            "glassOptions": p.get("glassOptions") or [],
            "centerOpeningOnly": p.get("centerOpeningOnly"),
        }
        sections.append(row)
    if not sections:
        return None
    series = {
        "id": _str(product.get("id") or product.get("sectionSeries") or "catalogue"),
        "title": product.get("displayName") or product.get("id"),
        "family": "sliding",
        "sections": sections,
    }
    if _build_sliding_setup:
        try:
            return _build_sliding_setup(series, [])
        except Exception:
            pass
    # Minimal fallback without import helper
    from WEOS.factory.product_setup import normalize_setup as _ns

    track_options = []
    seen: set[str] = set()
    for sec in sections:
        tc = sec.get("trackCount")
        if tc is None:
            continue
        tid = "2.5" if abs(float(tc) - 2.5) < 0.01 else str(int(float(tc)))
        if tid in seen:
            continue
        seen.add(tid)
        try:
            from WEOS.factory.profile_hardware_import import _setup_section_from_row as _ss

            s = _ss(sec)
        except Exception:
            s = {
                "name": sec.get("name"),
                "weightKgPerM": sec.get("weightKgPerMtr"),
                "rate": sec.get("rate") or 0,
                "rateUnit": "kg",
                "coatingCost": sec.get("coatingCost") or 0,
                "coatingUnit": "rft",
                "wMm": sec.get("widthMm"),
                "hMm": sec.get("sectionDepthMm"),
                "wallMm": sec.get("wallThicknessMm"),
            }
        track_options.append({
            "id": tid,
            "label": f"{tid} track",
            "sides": {"all": s, "vertical": s, "top": s, "bottom": s},
        })
    return _ns({"type": "sliding", "sliding": {"trackOptions": track_options, "activeTrackOption": (track_options[0]["id"] if track_options else "2")}})


def resolve_costing_setup(
    line: Mapping[str, Any] | None,
    *,
    product: Mapping[str, Any] | None = None,
    setup: Mapping[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Resolve the richest sliding/casement setup for live design cost.

    Prefers product.setup with profile rates; else sectionSeries product; else
    linked engine; else catalogue.profiles → ephemeral setup. Syncs cart trackCount.
    """
    product = product if isinstance(product, Mapping) else {}
    line = line if isinstance(line, Mapping) else {}
    opts = line.get("options") if isinstance(line.get("options"), Mapping) else {}
    setup_blob = setup if isinstance(setup, Mapping) else None
    if setup_blob is None and isinstance(product.get("setup"), Mapping):
        setup_blob = dict(product.get("setup") or {})

    candidates: list[dict[str, Any]] = []
    if isinstance(setup_blob, Mapping) and setup_blob:
        candidates.append(dict(setup_blob))

    cat = product.get("catalogue") if isinstance(product.get("catalogue"), Mapping) else {}
    series_id = _str(
        line.get("sectionSeries")
        or opts.get("sectionSeries")
        or product.get("sectionSeries")
        or cat.get("sectionSeries")
    )
    pid = _str(product.get("id") or line.get("product") or line.get("productId"))
    if series_id and series_id != pid:
        alt = _try_load_setup(series_id)
        if alt:
            candidates.append(alt)

    linked = _str(product.get("linkedProductId") or cat.get("productId"))
    if linked and linked != pid:
        alt = _try_load_setup(linked)
        if alt:
            candidates.append(alt)

    chosen: dict[str, Any] | None = None
    for cand in candidates:
        if setup_has_profile_rates(cand):
            chosen = cand
            break
    if chosen is None and candidates:
        # Last resort: first candidate even if empty (labour/install still apply)
        chosen = candidates[0]

    # Only hydrate sliding catalogue profiles for sliding/window series — never
    # overwrite a casement setup with an ephemeral sliding BOM.
    ptype = _str(product.get("productType") or line.get("system") or opts.get("system")).lower()
    wants_casement = "casement" in ptype or "openable" in ptype
    if not wants_casement and isinstance(chosen, Mapping):
        wants_casement = _str(chosen.get("type")).lower() == "casement"
    if (chosen is None or not setup_has_profile_rates(chosen)) and not wants_casement:
        built = _setup_from_catalogue_profiles(product)
        if built and setup_has_profile_rates(built):
            chosen = built

    if not isinstance(chosen, Mapping):
        return None

    track_c = line.get("trackCount") if line.get("trackCount") is not None else opts.get("trackCount")
    try:
        st = _str(chosen.get("type")).lower()
        if st == "casement" or wants_casement:
            return normalize_setup(chosen)
        return with_active_track(chosen, track_count=track_c)
    except Exception:
        return normalize_setup(chosen)


def compute_sliding_design_cost(
    line: Mapping[str, Any],
    *,
    product: Mapping[str, Any] | None = None,
    setup: Mapping[str, Any] | None = None,
    public_quote: bool = False,
) -> dict[str, Any]:
    """Sliding cost from setup track/shutter rates + hardware (best-effort live)."""
    product = product if isinstance(product, Mapping) else {}
    from WEOS.factory.glass_compatibility import line_glass_issue, incompatible_cost
    compatibility_issue = line_glass_issue(line, product)
    if compatibility_issue:
        return incompatible_cost(compatibility_issue)
    setup_blob = resolve_costing_setup(line, product=product, setup=setup)
    if not isinstance(setup_blob, Mapping):
        return {"ok": False, "costEngine": "stub", "reason": "no_setup", "total": 0.0}
    norm = normalize_setup(setup_blob) if not setup_blob.get("sliding") else setup_blob
    if not isinstance(norm.get("sliding"), Mapping) and _str(norm.get("type")).lower() != "sliding":
        # resolve may already return normalized setup
        try:
            norm = normalize_setup(setup_blob)
        except Exception:
            return {"ok": False, "costEngine": "stub", "reason": "not_sliding", "total": 0.0}
    if _str(norm.get("type")).lower() != "sliding" and not isinstance(norm.get("sliding"), Mapping):
        return {"ok": False, "costEngine": "stub", "reason": "not_sliding", "total": 0.0}

    W = _f(line.get("width"))
    H = _f(line.get("height"))
    qty = max(_f(line.get("qty") or line.get("quantity"), 1.0), 1.0)
    opts = line.get("options") if isinstance(line.get("options"), Mapping) else {}
    colour = _str(line.get("colour") or opts.get("colour") or "white")
    shutters = max(_f(line.get("glassShutters") or opts.get("glassCount") or opts.get("glassShutters"), 2), 1)
    from WEOS.factory.glass_compatibility import line_series
    from WEOS.factory.sliding_size_rules import size_issue, dimension_cost_hold, stock_join_advisory
    size_error=size_issue(line_series(line,product),W,H,shutters)
    if size_error:
        return dimension_cost_hold(size_error)
    # Use the same positive count and top-level-vs-saved precedence as
    # the drawing. Explicit zero must not pull an old count from options.
    from WEOS.factory.layout_options import line_layout_options
    mesh_n = _f(line_layout_options(line).get("meshCount"))
    opening = _str(
        line.get("opening")
        or line.get("openingType")
        or opts.get("opening")
        or opts.get("openingType")
        or ""
    )
    track_c = line.get("trackCount") if line.get("trackCount") is not None else opts.get("trackCount")
    # Commercial previews can still use the drawing when the exact BOM is
    # unavailable, but never issue cuts/stock from a nearest track.
    from WEOS.factory.product_setup import select_track_option
    option = select_track_option(norm, track_count=track_c)
    wanted = _f(track_c)
    fitted = _f((option or {}).get("trackCount") or (option or {}).get("id"))
    if wanted > 0 and (not option or not option.get("defined") or fitted != wanted):
        return {"ok": False, "costEngine": "stub", "reason": "track_catalogue_mismatch", "total": 0.0,
                "costIssues": [f"No defined {wanted:g}-track section in the selected series; do not substitute a {fitted:g}-track BOM."
                               if fitted else f"No defined {wanted:g}-track section in the selected series."]}
    verified_cuts = None
    geometry_warning = ""
    series_id = _str(product.get("id") or line.get("product"))
    active_track = _str((norm.get("sliding") or {}).get("activeTrackOption"))
    gulf_workshop = series_id == "35mm_gulf" and not public_quote
    fabrication_issues = []
    glazing = ""
    gulf_reducer = False
    geometry_config = product.get("s35CutGeometry")
    tracks = _f(track_c or active_track)
    # A four-sash side-stacking layout generated by the engine uses four
    # distinct tracks. Do not release a two/three-track material estimate as
    # an exact four-track factory order. Keep the known component budget.
    if (series_id == "40mm_prestige" and not public_quote and int(shutters) == 4
            and opening.strip().lower().replace("-", "_").replace(" ", "_") in {"side", "side_opening", "telescopic", "end"}
            and tracks < 4):
        fabrication_issues.append("Four-shutter side stacking requires a defined 4-track section; select 4 tracks before workshop cutting.")
    from WEOS.factory.mesh_addon import is_intrack_mesh
    gulf_mesh = gulf_workshop and mesh_n in (1, 2) and tracks == 3 and is_intrack_mesh(line)
    standard_gulf = gulf_workshop and (
        (tracks, shutters) in {(2, 2), (3, 2), (3, 3)}
        or (shutters == 4 and tracks in (2, 3)
            and opening.lower().replace("-", "_").replace(" ", "_")
            in {"", "center", "centre", "center_opening", "centre_opening"})
    )
    from WEOS.factory.glass_catalogue import get_glass
    if gulf_workshop or series_id in {"35mm_gulf", "35mm_prestige", "35mm_gulf_slim"}:
        try:
            spec = get_glass(_str(line.get("glass")))
            makeup = _str(spec.get("makeup")).lower()
            glazing = "dgu" if makeup == "dgu" else "laminated" if makeup == "laminated" else "sgu"
            if series_id == "35mm_gulf":
                glazing = {"single": "sgu", "sgu": "sgu", "dgu": "dgu",
                           "laminated": "laminated", "laminated_dgu": "dgu"}.get(makeup, "")
                thickness = _f(spec.get("thicknessMm") or spec.get("overallMm"))
                max_reducer = _f((geometry_config or {}).get("singleGlassReducerMaxThicknessMm"))
                if glazing == "sgu":
                    if thickness > 0 and max_reducer > 0:
                        gulf_reducer = thickness <= max_reducer
                    else:
                        glazing = ""
        except FileNotFoundError:
            pass
    if ((standard_gulf or (tracks == 2 and shutters == 2 and not gulf_workshop
                           and series_id in {"35mm_gulf", "35mm_prestige", "35mm_gulf_slim"}))
        and (not mesh_n or gulf_mesh) and not _line_opt(line, "partitions")):
        from WEOS.factory.s35_cut_geometry import sliding_glass_cuts
        try:
            if not glazing:
                raise ValueError("Select a catalogue glazing pack to verify S35 cut geometry.")
            config = geometry_config
            if gulf_workshop and isinstance(config, Mapping):
                if H >= 1524:
                    raise ValueError("Confirm reinforced interlock dimensions and glass bite for S35 Gulf at 5 ft or taller.")
                if glazing == "sgu" and not gulf_reducer:
                    raise ValueError("Confirm S35 Gulf glass seating depths above 12 mm without a reducer.")
                config = dict(config)
                for key in ("openingMarginWidthMm", "openingMarginHeightMm", "closingGapMm"):
                    override = _line_opt(line, key)
                    if override is not None:
                        config[key] = override
            elif series_id == "35mm_gulf" and public_quote:
                config = None  # Do not apply workshop dimensions to public quoting.
            verified_cuts = sliding_glass_cuts(W, H, config, glazing=glazing, shutter_count=shutters)
            if gulf_workshop and not config.get("railSeatVerified"):
                fabrication_issues.append("Confirm the S35 Gulf bottom rail run length before cutting.")
            if gulf_workshop and shutters == 3:
                fabrication_issues.append("Confirm centre shutter cut and glass pocket with interlocks on both sides.")
        except ValueError as exc:
            geometry_warning = str(exc)
    elif gulf_workshop:
        geometry_warning = "S35 Gulf workshop cuts are not verified for this track, shutter, mesh or fixed-panel layout."
    # Owner-confirmed regular Domal 27 mm, 2 equal glass shutters. This
    # is deliberately not shared with high-end Domal or other series.
    domal_workshop = series_id == "27mm_domal" and not public_quote
    domal_mesh = domal_workshop and tracks == 3 and mesh_n in (1, 2) and is_intrack_mesh(line)
    from WEOS.factory.window_specs import sliding_fixed_indices
    if (domal_workshop and tracks in (2, 3) and shutters == 2
            and (not mesh_n or domal_mesh) and not _line_opt(line, "partitions")
            and not sliding_fixed_indices(line, 2)
            and (norm.get("sliding") or {}).get("shutters", {}).get("mode") == "all_sides_same"
            and (norm.get("sliding") or {}).get("trackMode") == "all_sides_same"):
        from WEOS.factory.domal_cut_geometry import regular_domal_cuts
        try:
            verified_cuts = regular_domal_cuts(W, H)
        except ValueError as exc:
            geometry_warning = str(exc)
    elif domal_workshop:
        geometry_warning = "Regular Domal workshop cuts not verified for this track, shutter or partition layout."
    # Owner-confirmed vertical sizing is independent of shutter count and
    # width/meeting/glass bite verification.  Only new or explicitly updated
    # Gulf lines carry this versioned per-item snapshot.
    gulf_height = None
    raw_height = line.get("gulfHeightSetup") if "gulfHeightSetup" in line else _line_opt(line, "gulfHeightSetup")
    if not public_quote and series_id in {"35mm_gulf", "35mm_prestige"} and raw_height is not None:
        from WEOS.factory.s35_cut_geometry import s35_track_rule
        try:
            if _line_opt(line, "partitions"):
                raise ValueError("Confirm Gulf track and outer height separately for each partitioned module.")
            gulf_height = s35_track_rule(W, H, raw_height, series_id)
            if gulf_height["version"] in (2, 3, 4):
                fabrication_issues.append("Confirm configuration-specific shutter widths, glass bite and rail seat before fabrication.")
        except ValueError as exc:
            fabrication_issues.append(str(exc))
    order = _glass_order_area_sft(line, width_mm=W, height_mm=H, product=product, setup=norm)
    if gulf_height and verified_cuts:
        # Existing verified horizontal geometry is left untouched. The old
        # measured SGU bite is still used; only the leaf height changes.
        verified_cuts = dict(verified_cuts)
        delta = gulf_height["shutterVerticalMm"] - verified_cuts["sashVerticalMm"]
        verified_cuts.update(jambMm=gulf_height["outerHeightMm"],
                             sashVerticalMm=gulf_height["shutterVerticalMm"],
                             innerSashHeightMm=round(verified_cuts["innerSashHeightMm"] + delta, 6),
                             glassHeightMm=int(verified_cuts["glassHeightMm"] + delta + 1e-9))
    elif gulf_height:
        # Keep the legacy linked glass WIDTH deductions. Its height is an
        # indicative budget dimension only; an exact DGU pocket is not known.
        for leaf, pane in zip(order["leafSizes"], order["panes"]):
            delta = gulf_height["shutterVerticalMm"] - leaf["heightMm"]
            leaf["heightMm"] = gulf_height["shutterVerticalMm"]
            leaf["glazingHeightMm"] = max(0, leaf["glazingHeightMm"] + delta)
            pane["heightMm"] = round(max(0, pane["heightMm"] + delta), 2)
        if order["panes"]:
            order.update(paneHeightMm=order["panes"][0]["heightMm"],
                         areaSft=sum(p["widthMm"]*p["heightMm"] for p in order["panes"])/92903.04,
                         perimeterM=sum(2*(p["widthMm"]+p["heightMm"]) for p in order["panes"])/1000,
                         basis="35 mm shutter height confirmed; nominal glass deductions — HOLD")
    # Owner measured the 58 mm-face Gulf DGU sash: glass height is leaf
    # height minus 90 mm. Preserve every width, hardware HOLD and old snapshot.
    if gulf_height and gulf_height["version"] == 4 and glazing == "dgu":
        measured_gh = gulf_height["shutterVerticalMm"] - 90
        if measured_gh > 0:
            if verified_cuts:
                verified_cuts["glassHeightMm"] = measured_gh
            else:
                for leaf, pane in zip(order["leafSizes"], order["panes"]):
                    leaf["glazingHeightMm"] = measured_gh
                    pane["heightMm"] = measured_gh
                if order["panes"]:
                    order.update(paneHeightMm=measured_gh,
                                 areaSft=sum(p["widthMm"]*p["heightMm"] for p in order["panes"])/92903.04,
                                 perimeterM=sum(2*(p["widthMm"]+p["heightMm"]) for p in order["panes"])/1000,
                                 basis="Gulf DGU height: sash minus 90 mm; width remains HOLD")
        else:
            fabrication_issues.append("Confirm Gulf DGU height: 90 mm deduction exceeds available shutter.")
    if verified_cuts:
        gw, gh = verified_cuts["glassWidthMm"], verified_cuts["glassHeightMm"]
        order.update(panes=[{"widthMm": gw, "heightMm": gh} for _ in range(int(shutters))],
                     paneCount=int(shutters), paneWidthMm=gw, paneHeightMm=gh,
                     areaSft=shutters*gw*gh/92903.04, perimeterM=2*shutters*(gw+gh)/1000,
                     basis="verified regular 27mm Domal cut geometry" if domal_workshop else "verified S35 cut geometry")
        if domal_workshop or gulf_height:
            order["leafSizes"] = [
                {**leaf, "widthMm": verified_cuts["sashHorizontalMm"] if domal_workshop else leaf["widthMm"], "heightMm": verified_cuts["sashVerticalMm"],
                 "glazingWidthMm": gw, "glazingHeightMm": gh} for leaf in order["leafSizes"]]
    # Glass weight → suggest/filter wheels; mesh shutters → regular mesh wheels
    norm, wheel_meta = _apply_sliding_wheel_clarity(
        norm,
        line,
        width_mm=W,
        height_mm=H,
        shutters=shutters,
        mesh_n=mesh_n,
        exact_pane=verified_cuts if gulf_workshop or domal_workshop else None,
    )
    glass_kg_total = _f(wheel_meta.get("totalGlassKg"))
    if public_quote and series_id == "35mm_gulf":
        # An unpriced workshop-only UA-3520 must not replace the existing
        # public meeting allowance and disable otherwise valid website estimates.
        norm["sliding"]["meeting"] = {"section": {}}
    from WEOS.factory.window_specs import sliding_fixed_indices

    from WEOS.factory.sliding_wheel_rates import DOMAL_SERIES, is_glass_wheel, quote_wheels, sash_loads, four_wheel_advisory
    is_domal = bool({series_id, _str(line.get("sectionSeries")), _str(product.get("sectionSeries"))} & DOMAL_SERIES)
    glass_count = int(shutters)
    fixed_indices = set(sliding_fixed_indices(line, glass_count))
    moving = [i for i in range(glass_count) if i not in fixed_indices]
    fixed_count = len(fixed_indices)
    lock_choice = _line_opt(line, "lockType", "locking")
    bom = apply_setup_bom(
        norm,
        width_mm=W,
        height_mm=H,
        ctx={
            "glazingPerimeterM": order["perimeterM"],
            "trackRailMaterial": _line_opt(line, "trackRailMaterial", "railMaterial"),
            "sectionSeries": line.get("sectionSeries") or product.get("sectionSeries") or series_id,
            "shutterCount": shutters,
            "glassCount": shutters,
            "meshCount": mesh_n,
            "meshShutters": mesh_n,
            "opening": opening or None,
            "trackCount": track_c,
            "operableSlidingGlassCount": shutters - fixed_count,
            "slidingLockType": lock_choice,
            "domalConcealedLock": is_domal,
            "colour": colour,
            "system": "sliding",
            "leafWeightKg": _f(wheel_meta.get("shutterGlassWeightKg")),
        },
        glass_kg_total=glass_kg_total,
        shutter_count=shutters,
        system_type="sliding",
        public_quote=public_quote,
        qty=1.0,
    )
    sl = norm.get("sliding") or {}
    costing = sl.get("costing") if isinstance(sl.get("costing"), Mapping) else {}

    profile_lines: list[dict[str, Any]] = []
    cut_specs: list[dict[str, Any]] = []
    series_label = _str(
        line.get("sectionSeries")
        or product.get("id")
        or product.get("displayName")
        or "sliding"
    )
    # Angles follow fabrication, not the generic drawing. No deduction,
    # material rate, section selection or historical financial data is changed.
    joint_series = _str(line.get("sectionSeries") or product.get("sectionSeries") or series_id)
    square_glass = not public_quote and joint_series in {"35mm_gulf", "35mm_prestige"}
    mixed_29 = not public_quote and joint_series == "29mm_premium"
    domal_miter = not public_quote and joint_series == "27mm_domal"
    op = opening.strip().lower().replace("-", "_").replace(" ", "_")
    centre_four = int(shutters) == 4 and tracks in (2, 3) and op in {"", "auto", "center", "centre", "center_opening", "centre_opening"}
    rail_angles = (
        [(45, 90), (90, 45)] if int(shutters) == 2 else
        [(45, 90), (90, 90), (90, 45)] if int(shutters) == 3 else
        [(45, 90), (90, 45), (45, 90), (90, 45)] if centre_four else []
    )

    # Track fill lengths
    for tf in (bom.get("trackFill") or {}).get("lines") or []:
        sec = tf.get("section") if isinstance(tf.get("section"), Mapping) else {}
        s = normalize_section(sec) if sec else {}
        length_mm = _f(tf.get("lengthMm"))
        role = _str(tf.get("role"))
        if length_mm <= 0:
            length_mm = H if "vertical" in role or "left" in role or "right" in role else W
            if "all" in role:
                length_mm = (2 * W + 2 * H) / max(_f(tf.get("qty"), 4), 1)
        if verified_cuts:
            length_mm = verified_cuts["jambMm" if role in ("track_vertical", "track_left", "track_right") else "horizontalTrackMm"]
        if gulf_height:
            if role in ("track_vertical", "track_left", "track_right"):
                length_mm = gulf_height["outerHeightMm"]
            elif gulf_height.get("horizontalTrackMm") is not None:
                length_mm = gulf_height["horizontalTrackMm"]
        q = _f(tf.get("qty"), 1)
        Lm = length_mm / 1000.0
        al_m = _section_rate_per_m(s)
        coat_m = _coating_per_m(s, colour=colour)
        al_amt = Lm * q * al_m
        coat_amt = Lm * q * coat_m
        amt = al_amt + coat_amt
        kg_m = _section_weight_kg_per_m(s)
        std_m = _section_std_m(s, fallback=5.85)
        display = _str(s.get("name")) or role or "Track"
        ident = _section_identity(s, series=series_label, use="outer_track")
        key = _section_pool_key(s, series=series_label, colour=colour, use="outer_track")
        pcs = int(round(q)) if abs(q - round(q)) < 1e-6 else round(q, 4)
        for _ in range(max(int(round(q)), 1)):
            cut_specs.append({
                "lengthM": Lm,
                "key": key,
                "stdM": std_m,
                "aluminiumPerM": al_m,
                "coatingPerM": coat_m,
                "weightKgPerM": round(kg_m, 4) if kg_m else None,
                "sectionName": display,
                "series": series_label,
                "seriesId": ident["seriesId"] or series_label,
                "sectionId": ident["sectionId"],
                "role": ident["role"] or "outer_track",
                "colour": colour,
                "use": "track",
                **({"startAngle": 90, "endAngle": 90} if square_glass else
                   {"startAngle": 45, "endAngle": 45} if mixed_29 or domal_miter else {}),
            })
        profile_lines.append({
            "category": "profile",
            "name": display,
            "catalogueName": display,
            "qty": q,
            "pcs": pcs,
            "lengthM": round(Lm, 4),
            "metres": round(Lm * q, 4),
            "unit": "RM",
            "unitRate": round(al_m + coat_m, 4),
            "aluminiumPerM": round(al_m, 4),
            "coatingPerM": round(coat_m, 4),
            "aluminiumAmount": round(al_amt, 2),
            "coatingAmount": round(coat_amt, 2),
            "amount": round(amt, 2),
            "rateUnit": _str(s.get("rateUnit") or "kg"),
            "use": "track",
            "role": ident["role"] or "outer_track",
            "roleLabel": ident.get("roleLabel") or "Outer track",
            "seriesId": ident["seriesId"] or series_label,
            "sectionId": ident["sectionId"],
            "sides": role.replace("_", " ") or "track",
            "wMm": s.get("wMm"),
            "hMm": s.get("hMm"),
            "wallMm": s.get("wallMm"),
            "stock": _section_stock_label(s, fallback_std_m=std_m),
            "stdLengthM": round(std_m, 4),
            "sectionKey": key,
            "weightKgPerM": round(kg_m, 4) if kg_m else None,
            "weightKg": round(kg_m * Lm * q, 3) if kg_m else None,
            "colour": colour,
            "remarks": role,
            **({"ends": "90° / 90°"} if square_glass else
               {"ends": "45° / 45°"} if mixed_29 or domal_miter else {}),
        })

    def _append_bom_profile_lines(raw_lines: Sequence[Any], *, default_use: str) -> None:
        for il in raw_lines or []:
            if not isinstance(il, Mapping):
                continue
            sec = il.get("section") if isinstance(il.get("section"), Mapping) else {}
            s = normalize_section(sec) if sec else {}
            q = _f(il.get("qty"), 1)
            Lm = _f(il.get("lengthM"))
            if Lm <= 0:
                Lm = H / 1000.0
            use_tag = _str(il.get("use") or default_use)
            reducer_identity = "reducer" in " ".join(
                _str(v).lower() for v in (use_tag, s.get("sectionId"), s.get("name"), il.get("name"))
            )
            if reducer_identity and not (series_id == "35mm_gulf" and
                                         use_tag == "glass_reducer" and default_use == "s35_glazing"):
                continue
            if gulf_mesh and use_tag == "mesh_adapter" and not verified_cuts:
                continue
            square = (not public_quote and use_tag in {"interlock_slim", "interlock_mesh_slim"}
                      or (square_glass and (use_tag.startswith(("shutter_", "mesh_shutter_", "interlock_"))
                                           or use_tag in {"meeting", "mesh_adapter", "glass_reducer"}))
                      or (mixed_29 and use_tag.startswith("interlock_")))
            count = max(int(round(q)), 1)
            angle_pairs = [(90, 90)] * count if square else []
            if domal_miter and use_tag.startswith(("shutter_", "mesh_shutter_")):
                angle_pairs = [(45, 45)] * count
            if mixed_29 and use_tag in {"shutter_vertical", "shutter_handle"}:
                angle_pairs = [(45, 45)] * count
            if mixed_29 and use_tag in {"shutter_horizontal", "shutter_top", "shutter_bottom", "shutter_top_bottom"}:
                # Each sash rail has a mitred handle end and square interlock
                # end; a middle sash between two interlocks is square at both.
                # Preserve handedness in workshop rows. No guessed cut heights.
                if rail_angles and count % len(rail_angles) == 0:
                    angle_pairs = rail_angles * (count // len(rail_angles))
            if angle_pairs:
                from collections import Counter
                angle_counts = Counter(angle_pairs)
                joint_label = (f"{angle_pairs[0][0]}° / {angle_pairs[0][1]}°" if len(angle_counts) == 1 else
                    "; ".join(f"{n} × {a}° / {b}°" for (a,b),n in sorted(angle_counts.items())))
            elif mixed_29 and use_tag in {"shutter_horizontal", "shutter_top", "shutter_bottom", "shutter_top_bottom"}:
                joint_label = "45° handle end / 90° interlock end; check per leaf"
            else:
                joint_label = ""
            if verified_cuts:
                if use_tag in {"shutter_horizontal", "shutter_top", "shutter_bottom", "shutter_top_bottom", "mesh_shutter_horizontal"}:
                    Lm = verified_cuts["sashHorizontalMm"] / 1000
                elif use_tag in {"shutter_vertical", "shutter_handle", "mesh_shutter_vertical"} or use_tag.startswith("interlock") or default_use == "interlock":
                    Lm = verified_cuts["sashVerticalMm"] / 1000
                elif gulf_mesh and use_tag == "mesh_adapter":
                    vertical = "vertical" in _str(il.get("remarks")).lower()
                    Lm = verified_cuts["glassHeightMm" if vertical else "innerSashWidthMm"] / 1000
                    il = dict(il, sides="vertical" if vertical else "horizontal")
                elif gulf_workshop and use_tag == "meeting":
                    Lm = verified_cuts["sashVerticalMm"] / 1000
                elif use_tag == "track_rail":
                    Lm = verified_cuts["railMm"] / 1000
            height_confirmed = bool(gulf_height and (
                use_tag in {"shutter_vertical", "shutter_handle", "meeting"}
                or (use_tag.startswith("interlock_") and "mesh" not in use_tag)))
            if height_confirmed:
                Lm = gulf_height["shutterVerticalMm"] / 1000
            al_m = _section_rate_per_m(s)
            coat_m = _coating_per_m(s, colour=colour)
            al_amt_l = Lm * q * al_m
            coat_amt_l = Lm * q * coat_m
            kg_m = _section_weight_kg_per_m(s)
            std_m = _section_std_m(s, fallback=5.85)
            display = _str(il.get("catalogueName") or il.get("name") or s.get("name") or use_tag or default_use)
            ident = _section_identity(s, series=series_label, use=use_tag)
            key = _section_pool_key(s, series=series_label, colour=colour, use=use_tag)
            for piece in range(count):
                angles = angle_pairs[piece] if angle_pairs else None
                cut_specs.append({
                    "lengthM": Lm,
                    "key": key,
                    "stdM": std_m,
                    "aluminiumPerM": al_m,
                    "coatingPerM": coat_m,
                    "weightKgPerM": round(kg_m, 4) if kg_m else None,
                    "sectionName": display,
                    "series": series_label,
                    "seriesId": ident["seriesId"] or series_label,
                    "sectionId": ident["sectionId"],
                    "role": ident["role"] or use_tag,
                    "colour": colour,
                    "use": use_tag,
                    **({"verticalRuleConfirmed": True} if height_confirmed else {}),
                    **({"startAngle": angles[0], "endAngle": angles[1]} if angles else {}),
                })
            profile_lines.append({
                "category": "profile",
                "name": display,
                "catalogueName": display,
                "qty": q,
                "pcs": int(round(q)) if abs(q - round(q)) < 1e-6 else round(q, 4),
                "lengthM": round(Lm, 4),
                "metres": round(Lm * q, 4),
                "unit": "RM",
                "unitRate": round(al_m + coat_m, 4),
                "aluminiumPerM": round(al_m, 4),
                "coatingPerM": round(coat_m, 4),
                "aluminiumAmount": round(al_amt_l, 2),
                "coatingAmount": round(coat_amt_l, 2),
                "amount": round(al_amt_l + coat_amt_l, 2),
                "rateUnit": _str(s.get("rateUnit") or "kg"),
                "use": use_tag,
                **({"verticalRuleConfirmed": True} if height_confirmed else {}),
                "role": ident["role"] or use_tag,
                "roleLabel": ident.get("roleLabel") or use_tag.replace("_", " "),
                "seriesId": ident["seriesId"] or series_label,
                "sectionId": ident["sectionId"],
                "sides": _str(il.get("sides") or use_tag),
                "wMm": s.get("wMm"),
                "hMm": s.get("hMm"),
                "wallMm": s.get("wallMm"),
                **({"ends": joint_label} if joint_label else {}),
                "stock": _section_stock_label(s, fallback_std_m=std_m),
                "stdLengthM": round(std_m, 4),
                "sectionKey": key,
                "weightKgPerM": round(kg_m, 4) if kg_m else None,
                "weightKg": round(kg_m * Lm * q, 3) if kg_m else None,
                "colour": colour,
                "remarks": _str(il.get("remarks")),
                "pcsVertical": s.get("pcsVertical"),
                "pcsHorizontal": s.get("pcsHorizontal"),
            })

    # Shutter frames from Excel V/H / V2 H2 (glass sash only — never mesh section)
    shutter_pack = bom.get("shutterFrames") if isinstance(bom.get("shutterFrames"), Mapping) else {}
    _append_bom_profile_lines(shutter_pack.get("lines") or [], default_use="shutter")

    # Mesh shutter frames from series meshSection
    mesh_shutter_pack = bom.get("meshShutters") if isinstance(bom.get("meshShutters"), Mapping) else {}
    _append_bom_profile_lines(mesh_shutter_pack.get("lines") or [], default_use="mesh_shutter")

    # Interlock rows never infer reducers; only the S35 Gulf glazing rule owns them.
    inter_pack = bom.get("interlocks") if isinstance(bom.get("interlocks"), Mapping) else {}
    _append_bom_profile_lines(inter_pack.get("lines") or [], default_use="interlock")
    if gulf_reducer and verified_cuts:
        reducer_section = (sl.get("shutters") or {}).get("glassReducer") or {}
        if not _str(reducer_section.get("name")):
            fabrication_issues.append("Missing S35 Gulf single-glass reducer in the profile catalogue.")
        else:
            _append_bom_profile_lines([
                {"section": reducer_section, "use": "glass_reducer", "qty": 2 * shutters,
                 "lengthM": verified_cuts[dimension] / 1000, "sides": side,
                 "remarks": f"Install before glazing: {side}, 2 per glass shutter"}
                for side, dimension in (("vertical", "innerSashHeightMm"),
                                        ("horizontal", "innerSashWidthMm"))
            ], default_use="s35_glazing")

    elif (public_quote or gulf_workshop) and gulf_reducer:
        # Unverified glazing uses a conservative gross sash perimeter allowance,
        # never a workshop cut dimension. The selected Gulf SGU is the only
        # configuration that receives this accessory.
        reducer_section = (sl.get("shutters") or {}).get("glassReducer") or {}
        if _str(reducer_section.get("name")):
            _append_bom_profile_lines([
                {"section": reducer_section, "use": "glass_reducer", "qty": 2 * shutters,
                 "lengthM": length, "sides": side, "remarks": "Indicative SGU glazing allowance; not a cut size"}
                for side, length in (("vertical", H / 1000), ("horizontal", W / (1000 * shutters)))
            ], default_use="s35_glazing")
        else:
            fabrication_issues.append("Missing S35 Gulf single-glass reducer in the profile catalogue.")

    # Report the actual number of glazing-reducer cuts (not the count of interlocks).
    if isinstance(inter_pack.get("assignment"), dict):
        inter_pack["assignment"]["glassReducerPcs"] = sum(
            int(row.get("pcs") or 0) for row in profile_lines if row.get("use") == "glass_reducer"
        )

    # 4-glass centre meeting vertical
    meeting_pack = bom.get("meeting") if isinstance(bom.get("meeting"), Mapping) else {}
    _append_bom_profile_lines(meeting_pack.get("lines") or [], default_use="meeting")

    # Structured profiles above are the single source for the interlock and
    # dedicated meeting pieces; old generic member templates can duplicate them.
    for m in bom.get("members") or []:
        role = _str(m.get("role")).lower()
        name = _str(m.get("name")).lower()
        if "reducer" in role or "reducer" in name:
            continue  # Old generic member templates must never add a glazing reducer.
        if not public_quote and (role in {"interlock", "meeting"} or "interlock" in name or "meeting section" in name):
            continue
        metres = _f(m.get("metres"))
        q = _f(m.get("qty") or metres)
        # Members may already convert rft; prefer metres × (kg rate) when weight present
        kg_m = _f(m.get("weightKgPerM"))
        rate_unit = _str(m.get("rateUnit") or "m").lower()
        raw_rate = _f(m.get("unitRate") or m.get("ratePerM") or m.get("rate"))
        if rate_unit == "kg" and kg_m > 0 and metres > 0:
            al_m = raw_rate * kg_m
            bill_m = metres
        elif _str(m.get("unit") or "").upper() == "RFT" and metres > 0:
            al_m = raw_rate / 0.3048
            bill_m = metres
        else:
            al_m = raw_rate
            bill_m = metres if metres > 0 else q
        al_amt = bill_m * al_m
        name = _str(m.get("name"))
        key = remnant_key(series=series_label, section=name or "member", colour=colour)
        if bill_m > 0:
            cut_specs.append({
                "lengthM": bill_m,
                "key": key,
                "stdM": 5.85,
                "aluminiumPerM": al_m,
                "coatingPerM": 0.0,
                "weightKgPerM": kg_m or None,
                "sectionName": name,
                "series": series_label,
                "colour": colour,
                "use": "member",
            })
        profile_lines.append({
            "category": "profile",
            "name": name,
            "catalogueName": name,
            "qty": q,
            "pcs": 1,
            "lengthM": round(bill_m, 4) if bill_m else None,
            "metres": round(bill_m, 4) if bill_m else None,
            "unit": _str(m.get("unit") or "RM"),
            "unitRate": round(al_m, 4),
            "aluminiumPerM": round(al_m, 4),
            "coatingPerM": 0.0,
            "aluminiumAmount": round(al_amt, 2),
            "coatingAmount": 0.0,
            "amount": round(al_amt, 2),
            "weightKgPerM": kg_m or None,
            "colour": colour,
            "sectionKey": key,
        })

    # Fixed partition series surcharge — anonymous fix is not allowed when series set
    parts = line.get("partitions") or (line.get("options") or {}).get("partitions") or []
    for p in parts if isinstance(parts, (list, tuple)) else []:
        if not isinstance(p, Mapping):
            continue
        series = _str(p.get("profileSeries") or p.get("sectionSeries") or p.get("fixedSeries"))
        if series:
            profile_lines.append({
                "category": "profile",
                "name": f"Fix panel · {series}",
                "catalogueName": series,
                "qty": 1,
                "unit": "set",
                "unitRate": 0,
                "amount": 0,
                "remarks": f"{_str(p.get('side'))} {_f(p.get('sizeMm'))} mm — series {series}",
                "use": "fixed_partition",
                "colour": colour,
            })

    from WEOS.factory.glass_catalogue import get_glass, glass_weight
    try:
        gs = get_glass(_str(_line_opt(line, "glass", "glassId")))
    except FileNotFoundError:
        gs = None
    pane_kg = [glass_weight(gs, width_mm=p["widthMm"], height_mm=p["heightMm"], qty=1)["weightKg"]
               for p in order["panes"]] if isinstance(gs, Mapping) else []
    loads, load_assignment_verified = sash_loads(cut_specs, pane_kg[:glass_count], order["leafSizes"], glass_count)
    rollers, wheel_issues = quote_wheels(domal=is_domal, moving=moving, loads=loads)
    fabrication_issues += wheel_issues
    four_wheel_pending = any(r.get("fourWheelMountingPending") for r in rollers)
    # Separate track rail (rules: keep rail apart from outer aluminium track)
    rail_pack = bom.get("trackRail") if isinstance(bom.get("trackRail"), Mapping) else {}
    requires_ss_rail = any(r["requiresSsRail"] for r in rollers)
    rail_unavailable = False
    if requires_ss_rail and rail_pack.get("material") != "ss":
        from WEOS.factory.product_setup import derive_sliding_track_rail_cuts
        rail_pack = derive_sliding_track_rail_cuts(
            norm, width_mm=W, track_count=track_c, colour=colour, rail_material="ss")
    if requires_ss_rail:
        rail_unavailable = not any(
            _f((r.get("section") or {}).get("rate")) > 0 for r in rail_pack.get("lines") or [])
        if rail_unavailable:
            fabrication_issues.append(
                "4×4 SS wheels require a compatible stainless-steel track rail with a valid rate. Configure SS rail before quoting or fabrication.")
    rail_cuts, rail_mass_rows = [], []
    if rail_pack.get("incompatibleMaterial") and not requires_ss_rail:
        fabrication_issues.append("Selected track rail material is not configured for this series. Choose a compatible rail.")
    for rail in rail_pack.get("lines") or []:
        if verified_cuts:
            run = verified_cuts["railMm"] / 1000
            # The verified clear-seat cut is a workshop dimension, whereas
            # the separate rail hardware is billed by track count × opening W.
            if gulf_workshop:
                rail_cuts.append({"name": rail["name"], "pcs": rail["qty"], "lengthMm": run * 1000,
                                  "stockLengthMm": (rail.get("section") or {}).get("stdLengthMm")})
        section = rail.get("section") or {}
        unit = _str(section.get("rateUnit")).lower()
        if unit in ("rft", "ft", "m", "rm", "rmt"):
            metres = _f(rail.get("metres"))
            rail_mass_rows.append({"name":rail["name"], "pcs":rail["qty"],
                "lengthM": verified_cuts["railMm"]/1000 if verified_cuts and "railMm" in verified_cuts else rail["lengthM"],
                "weightKgPerM": section.get("weightKgPerM")})
            bom["hardware"].append({
                "name": rail["name"], "unit": unit.upper(), "unitRate": _f(section.get("rate")),
                "qty": metres / 0.3048 if unit in ("rft", "ft") else metres,
                "remarks": rail.get("remarks"), "source": "track_rail",
            })
        else:
            _append_bom_profile_lines([rail], default_use="track_rail")

    bom["hardware"] = [row for row in bom.get("hardware") or [] if not is_glass_wheel(row)] + rollers
    if gulf_height:
        # Brush remains the existing per-leaf perimeter formula; only its
        # glass-shutter vertical allowance changes. EPDM already uses the
        # recalculated glazing perimeter, mesh remains separately estimated.
        change = 2 * glass_count * (gulf_height["shutterVerticalMm"] - H) / 1000
        for row in bom["hardware"]:
            if "brush" in _str(row.get("name")).lower() and _str(row.get("unit")).upper() in {"RM", "M"}:
                row["qty"] = round(max(0, _f(row.get("qty")) + change), 4)
    wheel_meta["wheelOptions"] = [dict(row, rate=row["unitRate"], fits=True) for row in rollers]
    wheel_meta["selectedWheel"] = wheel_meta["wheelOptions"][0] if len(rollers) == 1 else None

    hw_amt = 0.0
    hw_lines = []
    for h in bom.get("hardware") or []:
        q = _f(h.get("qty"))
        r = _f(h.get("unitRate") or h.get("rate"))
        amt = q * r
        hw_amt += amt
        brand = ""
        try:
            from WEOS.factory.hardware_brands import resolve_hardware_brand
            brand = resolve_hardware_brand(h, brand=h.get("brand"), origin=h.get("origin"), name=h.get("name"))
        except Exception:
            brand = _str(h.get("brand"))
        hw_lines.append({
            "category": "hardware",
            "name": _str(h.get("name")),
            "catalogueName": _str(h.get("name")),
            "brand": brand,
            "qty": q,
            "unit": _str(h.get("unit") or "PC"),
            "unitRate": r,
            "amount": round(amt, 2),
            "source": _str(h.get("source")),
            **_window_mass_hardware_fields(h),
            "remarks": _str(h.get("remarks")),
            **({"physicalPieces": h["physicalPieces"], "weightCapacityKg": h["weightCapacityKg"]}
               if "physicalPieces" in h else {}),
        })
    epdm_amt, brush_amt, hw_other = _split_seal_hw_amounts(hw_lines)

    glass = _glass_cost(line, width_mm=W, height_mm=H, qty=1.0, order=order)
    glass_amt = _f(glass.get("amount"))
    mesh_line = line
    if verified_cuts and domal_mesh:
        # Fabric purchase allowance: owner permits 50 mm extra on each dimension.
        fabric = {"widthMm": verified_cuts["sashHorizontalMm"] + 50,
                  "heightMm": verified_cuts["sashVerticalMm"] + 50}
        mesh_line = dict(line, meshShutters=int(mesh_n),
                         meshFabricCutsMm=[fabric for _ in range(int(mesh_n))])
    if verified_cuts and gulf_mesh:
        extra = geometry_config["meshFabricExtraMm"]
        fabric = {"widthMm": verified_cuts["glassWidthMm"] + extra,
                  "heightMm": verified_cuts["glassHeightMm"] + extra}
        mesh_line = dict(line, meshShutters=int(mesh_n),
                         meshFabricCutsMm=[fabric for _ in range(int(mesh_n))])
    mesh_pack = _mesh_fabric_pack(mesh_line)
    mesh_amt = _f(mesh_pack.get("meshCost"))
    area_sft = (W * H / 1_000_000.0) * 10.7639
    from WEOS.factory.commercial_defaults import coating_multiplier_for_colour, default_coating_brand, finish_family_for_colour
    from WEOS.factory.window_service_rates import window_service_rates_for_cost

    labour_rate, install_rate = window_service_rates_for_cost(line, costing)
    labour_amt = area_sft * labour_rate
    install_amt = area_sft * install_rate
    reuse = bool(costing.get("projectWastageReuse", True))
    remnant_pool: dict[str, list[float]] = {}
    if isinstance(line.get("_remnantPool"), dict):
        remnant_pool = {str(k): list(v) for k, v in line["_remnantPool"].items() if isinstance(v, list)}
    # Recover zero-Al / zero-coat cuts (weight on specs or mirrored from profile lines).

    coat_full = True
    if costing.get("coatFullBars") is False or costing.get("coatCutsOnly") is True:
        coat_full = False
    nest = nest_cuts_by_section(
        cut_specs,
        remnant_pool=remnant_pool,
        reuse=reuse,
        default_std_m=5.85,
        coat_full_bars=coat_full,
    )
    # Live Al/Coat = cut length × ₹/m (scales with W×H). Do NOT bill purchased
    # bar buckets here — those stay flat across typical size edits (e.g. Al
    # stuck at ₹12,109.50 for 1550×1770 / 2050×1170 / 2050×1770).
    al_amt, coat_amt, al_purch, coat_purch = _live_al_coat_from_nest(nest, profile_lines)
    wastage_cost = _f(nest.get("wastageCost"))  # 0 — balance already in purchased Al
    profile_net = al_amt + coat_amt
    profile_amt = profile_net
    waste = nest.get("wastage") or {}

    material_sub = profile_amt + hw_amt + glass_amt + mesh_amt
    cost_before = material_sub + labour_amt + install_amt
    profit_pct = _f(costing.get("profitPercent"))
    profit_amt = cost_before * (profit_pct / 100.0) if profit_pct else 0.0
    unit_total = cost_before + profit_amt
    engine = "live" if (profile_amt > 0 or hw_amt > 0 or mesh_amt > 0 or labour_amt > 0 or install_amt > 0) else "stub"
    suggested = round(unit_total / area_sft, 1) if area_sft > 0 else None
    missing_rates = [p["name"] for p in profile_lines if p.get("lengthM") and not _f(p.get("aluminiumPerM"))]
    missing_kg = [p["name"] for p in profile_lines if p.get("lengthM") and not _f(p.get("weightKgPerM"))]
    missing_hardware = [p["name"] for p in hw_lines if p["qty"] > 0 and p["unitRate"] <= 0]
    long_stock_pending=any(g.get("overlengthCuts") for g in nest.get("groups",[]))
    if long_stock_pending:
        fabrication_issues.append("Long opening: confirm continuous stock or approved track/profile join before fabrication; joined length and support are not verified.")
    issues = fabrication_issues + ([geometry_warning] if geometry_warning else []) + [
        f"Missing profile rate: {name}" for name in dict.fromkeys(missing_rates)
    ] + [f"Missing profile weight: {name}" for name in dict.fromkeys(missing_kg)] + [
        f"Missing hardware rate: {name}" for name in dict.fromkeys(missing_hardware)
    ]
    if not public_quote and meeting_pack.get("missingSection"):
        issues.append("Missing centre meeting profile for this 4-glass configuration.")
    if _f(track_c) and _f(active_track) and _f(track_c) != _f(active_track):
        issues.append(
            f"Requested {_f(track_c):g}-track not configured; "
            f"these quantities are for the {_f(active_track):g}-track fallback only."
        )
    if glass["areaSft"] > 0 and glass["unitRate"] <= 0:
        issues.append("Missing glass rate.")
    if mesh_n and not (mesh_pack.get("mesh") or {}).get("fabricVerified"):
        issues.append("Mesh fabric area estimated; confirm individual fabric cuts.")
    # Commercial pricing and workshop readiness are separate. A measured
    # fabrication check is not a missing purchase rate. Keep every original
    # workshop issue so material/cut exports continue to hold unsafe geometry.
    import re
    workshop_advisory = re.compile(
        r"^(Missing profile weight:|Confirm (?:configuration-specific shutter widths|reinforced interlock dimensions and glass bite|the S35 Gulf bottom rail run length|centre shutter cut and glass pocket)|S35 Gulf workshop cuts are not verified|S35 cut geometry is not configured\.|Regular Domal workshop cuts not verified|Mesh fabric area estimated)",
        re.I,
    )
    pricing_issues = [issue for issue in issues if not workshop_advisory.search(issue) and not four_wheel_advisory(issue) and not stock_join_advisory(issue)]
    # An unverified Gulf mesh adapter or an unpriced fixed bay cannot be
    # called a complete BOM. Keep its known-components price available, but
    # explicitly warn before the customer sale; never claim exact cuts.
    if gulf_mesh and not verified_cuts:
        pricing_issues.append("Gulf mesh adapter quantity pending workshop verification.")
    if parts:
        pricing_issues.append("Fixed bay quantities need separate pricing verification.")
    if pricing_issues or (public_quote and issues):
        suggested = None
    reviewed_series = not public_quote and series_id in {"35mm_gulf", "35mm_prestige", "40mm_prestige"}
    partial_budget = {}
    if reviewed_series and pricing_issues:
        partial_budget = {
            "blockedFinalCost": True,
            "reason": "sliding_setup_incomplete",
            "issueType": "setup",
            "budgetEstimateTotal": round(cost_before * qty, 2),
            "budgetEstimatePerWindow": round(cost_before, 2),
            "budgetBasis": "Known costs only; unpriced or unverified items may not be included.",
        }
    try:
        coat_mult = coating_multiplier_for_colour(colour)
        finish_family = finish_family_for_colour(colour)
        coat_brand = default_coating_brand()
    except Exception:
        coat_mult = 1.0
        finish_family = "plain"
        coat_brand = ""
    return {
        "ok": True,
        "costEngine": engine,
        "missingMaterialRates": missing_rates,
        "missingProfileWeights": missing_kg,
        "costComplete": not issues and (public_quote or not pricing_issues),
        "costIssues": issues,
        "pricingIssues": pricing_issues,
        "commercialEstimateOnly": bool(issues or pricing_issues),

        "geometryVerified": bool(verified_cuts) and not wheel_issues and not long_stock_pending and not (gulf_height and gulf_height.get("version") in (2, 3, 4)),
        "longStockJoinPending":long_stock_pending,
        "fourWheelMountingPending": four_wheel_pending,
        "cutGeometry": verified_cuts,
        **({"gulfHeightSetup": gulf_height} if gulf_height else {}),
        "separateRailCuts": rail_cuts,
        "trackRailMaterial": rail_pack.get("material") if rail_pack.get("lines") else None,
        "trackRailRequiresSs": requires_ss_rail,
        **partial_budget,
        **({"blockedFinalCost": True, "reason": "ss_track_rail_required", "issueType": "configuration",
            "budgetEstimateTotal": partial_budget.get("budgetEstimateTotal", round(unit_total * qty, 2))} if rail_unavailable else {}),
        "trackRailOptions": rail_pack.get("options") or [],
        "glassPaneWeightsKg": pane_kg,
        "rollerLoadVerified": bool(verified_cuts and load_assignment_verified and not wheel_issues),
        "shutterLoadWeightsKg": {f"S{i + 1}": round(kg, 3) for i, kg in loads.items() if i in moving},
        "automaticGlassWheels": True,
        "usedProfileKgPerWindow": None if missing_kg or (not public_quote and meeting_pack.get("missingSection")) else round(sum(_f(c.get("lengthM")) * _f(c.get("weightKgPerM")) for c in cut_specs), 3),
        "system": "sliding",
        "windowUnitWeight": _window_unit_weight(
            cut_specs + ([{"sectionName": "Meeting section"}]
                         if not public_quote and meeting_pack.get("missingSection") else [])
                      + ([{"sectionName": "External fixed bay assembly"}] if parts else [])
                      + ([{"sectionName": "Gulf mesh adapter quantity pending workshop verification"}]
                         if gulf_mesh and not verified_cuts else [])
                      + ([{"sectionName": "S35 Gulf single-glass reducer"}] if any(
                          "Missing S35 Gulf single-glass reducer" in warning for warning in fabrication_issues) else []),
            order["panes"], _line_opt(line, "glass", "glassId"),
            estimated=not verified_cuts or bool(fabrication_issues), hardware=hw_lines,
            rails=rail_mass_rows, mesh=mesh_pack.get("meshLines") or [],
            unverified=(["Separate track rail"] if rail_pack.get("missingSection") else [])
                         + (["Required compatible stainless steel rail"] if rail_unavailable else []),
        ),
        "currency": "INR",
        "qty": qty,
        "unitTotal": round(unit_total, 2),
        "total": round(unit_total * qty, 2),
        "perWindowCost": round(cost_before, 2),
        "profitAmount": round(profit_amt * qty, 2),
        "profitPercent": profit_pct,
        "labourAmount": round(labour_amt * qty, 2),
        "labourPerSft": labour_rate,
        "installationAmount": round(install_amt * qty, 2),
        "installationPerSft": install_rate,
        "coatingMultiplier": coat_mult,
        "coatingFinishFamily": finish_family,
        "coatingBrand": coat_brand,
        "colour": colour,
        "materialCost": round(material_sub * qty, 2),
        "aluminiumCost": round(al_amt * qty, 2),
        "coatingCost": round(coat_amt * qty, 2),
        "aluminiumPurchaseCost": round(al_purch * qty, 2),
        "coatingPurchaseCost": round(coat_purch * qty, 2),
        "profileCost": round(profile_amt * qty, 2),
        "profilePurchaseCost": round((al_purch + coat_purch) * qty, 2),
        "wastageCost": round(wastage_cost * qty, 2),
        "hardwareCost": round(hw_amt * qty, 2),
        "epdmCost": round(epdm_amt * qty, 2),
        "brushCost": round(brush_amt * qty, 2),
        "glassCost": round(glass_amt * qty, 2),
        "meshCost": round(mesh_amt * qty, 2),
        "wastage": waste,
        "remnants": nest.get("remnantsCreated") or [],
        "remnantPool": nest.get("remnantPool") or {},
        "interlocks": inter_pack.get("assignment") or {},
        "profiles": profile_lines,
        "hardware": hw_lines,
        "glass": glass,
        "mesh": mesh_pack.get("mesh"),
        "meshLines": mesh_pack.get("meshLines") or [],
        "shutterGlassWeightKg": wheel_meta.get("shutterGlassWeightKg"),
        "wheelOptions": wheel_meta.get("wheelOptions") or [],
        "meshWheelOptions": wheel_meta.get("meshWheelOptions") or [],
        "selectedWheel": wheel_meta.get("selectedWheel"),
        "selectedMeshWheel": wheel_meta.get("selectedMeshWheel"),
        "suggestedSellRate": suggested,
        "costPerUnit": suggested,  # actual cost ₹ / sale unit (sft) before cart profit %
        "saleUnit": "sqft",
        "areaSft": round(area_sft, 3),
        "nestGroups": nest.get("groups") or [],
        "purchasedMetres": nest.get("purchasedMetres"),
        "balanceMetres": nest.get("balanceMetres"),
        "balanceCost": nest.get("balanceCost"),
        "cutSpecs": cut_specs,
        "profileFamily": "sliding",
        "breakdown": {
            "aluminium": round(al_amt, 2),
            "coating": round(coat_amt, 2),
            "profiles": round(profile_net, 2),
            "wastage": round(wastage_cost, 2),
            "balance": round(_f(nest.get("balanceCost")), 2),
            "epdm": round(epdm_amt, 2),
            "brush": round(brush_amt, 2),
            "hardware": round(hw_other, 2),
            "glass": round(glass_amt, 2),
            "mesh": round(mesh_amt, 2),
            "labour": round(labour_amt, 2),
            "installation": round(install_amt, 2),
            "profit": round(profit_amt, 2),
        },
    }


def _connector_cut_for_fixed(part, colour):
    """Price a configured aluminium rectangular adapter, never a guessed tube."""
    from WEOS.factory.structural_catalogue import get_structural_section
    from WEOS.factory.fixed_glazing_catalogue import fixed_glazing_profile

    connector = part.get("connector") or {}
    sid = _str(connector.get("sectionId") or connector.get("id"))
    # Same nominal dimensions do not make a glazing extrusion a hollow adapter.
    if fixed_glazing_profile(sid):
        return None
    face, depth = _f(connector.get("faceMm")), _f(connector.get("depthMm"))
    length = _f(connector.get("lengthMm")) / 1000
    if not (length > 0 and ((face in (12, 25, 38) and depth in (75, 100)) or (face == 25 and depth == 50))):
        return None
    if sid:
        sec = get_structural_section(sid)
        if not sec or sec.get("materialFamily") != "aluminium" or sec.get("shapeFamily") not in {"hollow_rect", "rectangular_tube"}:
            return None
        if sorted((_f(sec.get("widthMm")), _f(sec.get("heightMm")))) != sorted((face, depth)):
            return None
        kg_m = _f(sec.get("resolvedWeightKgPerM") or sec.get("weightKgPerM"))
        stock_m = _f(sec.get("stockLengthMm")) / 1000
        purchase = _f(sec.get("purchaseRate"))
        unit = _str(sec.get("purchaseRateUnit")).lower()
        rates = {"kg": purchase * kg_m, "rft": purchase / .3048, "m": purchase, "rmt": purchase,
                 "full_length": purchase / stock_m if stock_m > 0 else 0}
        rate = rates.get(unit, 0)
        name = _str(sec.get("name") or sid)
    else:
        # Explicit supplier quote inclusive of finish, never a hard-coded rate,
        # weight or purchase length. Keep separate stock pools when vendors differ.
        kg_m = _f(connector.get("weightKgPerM"))
        stock_m = _f(connector.get("stockLengthMm")) / 1000
        rate = _f(connector.get("ratePerM"))
        name = f"Aluminium rectangular joining tube {face:g} × {depth:g} mm"
        sid = f"vendor_tube_{face:g}x{depth:g}_{kg_m:g}kgm_{stock_m:g}m_{rate:g}r"
    if not all(math.isfinite(v) and v > 0 for v in (rate, kg_m, stock_m)):
        return None
    key = remnant_key(series="External fixed interface", section=sid, colour=colour)
    cut = {"key": key, "series": "External fixed interface", "sectionName": name, "sectionId": sid,
           "use": "fixed_connector", "lengthM": length, "stdM": stock_m, "colour": colour,
           "aluminiumPerM": rate, "coatingPerM": 0, "weightKgPerM": kg_m, "startAngle": 90, "endAngle": 90}
    row = {"name": name, "catalogueName": name, "seriesId": "External fixed interface",
           "sectionId": sid, "sides": "Connector at fixed interface", "use": "fixed_connector",
           "lengthM": length, "metres": length, "qty": 1, "pcs": 1, "unit": "RM", "ends": "90° / 90°",
           "colour": colour, "weightKgPerM": kg_m, "aluminiumPerM": rate, "coatingPerM": 0,
           "aluminiumAmount": round(length * rate, 2), "coatingAmount": 0, "amount": round(length * rate, 2)}
    return cut, row


def _compute_external_fixed_cost(line, product, parts, *, remnant_pool, public_quote):
    """Use one geometry plan, then run the matching real engine on each module."""
    from WEOS.factory.c50_workshop import build_casement_workshop_plan
    from WEOS.factory.layout_options import external_fixed_modules
    from WEOS.factory.product_loader import load_product

    try:
        plan = external_fixed_modules(_f(line.get("width")), _f(line.get("height")), parts)
    except (TypeError, ValueError) as exc:
        return {"ok": False, "costEngine": "stub", "reason": "invalid_external_layout", "total": 0.,
                "costComplete": False, "costIssues": [str(exc)], "geometryVerified": False}
    if not plan["fixed"]:
        return None
    opts = line.get("options") if isinstance(line.get("options"), Mapping) else {}
    qty = max(_f(line.get("qty") or line.get("quantity"), 1), 1)
    main_dims = plan["main"]
    main_line = dict(line, width=main_dims["widthMm"], height=main_dims["heightMm"], qty=1,
                     partitions=[], _externalFixedModule=True, options={**opts, "partitions": []})
    primary = compute_design_cost(main_line, product=product, public_quote=public_quote)
    main_series = _str(line.get("sectionSeries") or opts.get("sectionSeries") or product.get("id"))
    modules = [{"label": "Main module", "series": main_series, "bounds": main_dims, "cost": primary}]
    colour = _str(line.get("colour") or opts.get("colour") or "white")
    issues, connector_cuts, connector_profiles, unknown_joins = [], [], [], []
    for fixed in plan["fixed"]:
        label = f"{fixed['side'].title()} fixed panel"
        series = _str(fixed.get("profileSeries"))
        if not series and primary.get("system") == "casement":
            series = main_series
        if not series:
            issues.append(f"{label}: choose its own fixed profile series.")
            continue
        from WEOS.factory.fixed_glazing_catalogue import fixed_glazing_profile
        glazing = fixed_glazing_profile(series)
        if glazing:
            # Owner-approved identity/capacity is not a verified fabrication rule.
            # Do not borrow dimensions, cuts, weight, cost or corner hardware
            # from the same-size rectangular tube or other casement series.
            explanation = (
                f"{glazing['name']}: HOLD — confirm actual section drawing/glass pocket and deduction, "
                "stock length, weight kg/m, finished supplier rate and fixed-to-sliding interface detail. "
                "Separate profile connector hardware is not required for this glazing profile."
            )
            glass_id = _line_opt(line, "glass", "glassId")
            try:
                from WEOS.factory.glass_catalogue import get_glass
                pane = get_glass(str(glass_id)) if glass_id else {}
            except (FileNotFoundError, KeyError, TypeError, ValueError):
                pane = {}
            thickness = _f(pane.get("thicknessMm") or pane.get("thickness"))
            checks = [explanation]
            if thickness > glazing["maxGlassThicknessMm"]:
                checks.append(f"Selected {thickness:g} mm glass exceeds the verified maximum 12 mm for this glazing profile.")
            elif not thickness:
                checks.append("Confirm selected glass thickness (maximum 12 mm).")
            if str(pane.get("makeup") or "single").lower() != "single":
                checks.append("Confirm actual glazing pocket and glass makeup; only maximum thickness is established.")
            modules.append({"label":label,"series":series,"bounds":fixed,
                            "cost":{"ok":False,"costComplete":False,"geometryVerified":False,
                                    "reason":"fixed_glazing_catalogue_hold","costIssues":checks}})
            unknown_joins.append({"sectionName": f"{label}: glazing interface pending"})
            continue
        try:
            fixed_product = load_product(series, strict=False)
        except (ValueError, FileNotFoundError, KeyError):
            fixed_product = {}
        setup = fixed_product.get("setup")
        if not isinstance(setup, Mapping) or _str(setup.get("type")).lower() != "casement":
            issues.append(f"{label}: {series} does not have a verified casement/fixed assembly. Configure its fixed-frame rules.")
            continue
        fixed_line = {"product": series, "productId": series, "sectionSeries": series,
                      "width": fixed["widthMm"], "height": fixed["heightMm"], "qty": 1, "system": "casement",
                      "casementLayout": {"bands": [{"panels": [{"role": "fix"}]}]}, "_externalFixedModule": True,
                      "glass": line.get("glass") or opts.get("glass"), "colour": colour}
        for key in ("windowServiceRates", "supplyOnly", "quoteBaseInstallRate"):
            if key in line or key in opts:
                fixed_line[key] = line.get(key, opts.get(key))
        fixed_cost = compute_design_cost(fixed_line, product=fixed_product, public_quote=public_quote)
        verified = build_casement_workshop_plan(fixed_line)
        if verified and verified.get("state") not in ("sized", "review") and not verified.get("panes"):
            fixed_cost = {"ok": False, "costEngine": "stub", "reason": "fixed_geometry_unverified",
                          "costIssues": ["Fixed-panel geometry is not valid for this profile."], "total": 0.}
        elif verified and verified.get("state") == "sized":
            fixed_cost["geometryVerified"] = True
        modules.append({"label": label, "series": series, "bounds": fixed, "cost": fixed_cost})
        connector_needed = primary.get("system") == "sliding" or series != main_series or bool(fixed.get("connector"))
        if connector_needed:
            join = _connector_cut_for_fixed(fixed, colour)
            if join:
                a, b = join
                connector_cuts.append(dict(a, module=label, profileFamily=fixed_cost.get("profileFamily") or "casement"))
                connector_profiles.append(dict(b, module=label, sides=f"{label} · connector"))
            else:
                issues.append(f"{label}: confirm the rectangular joining tube size and catalogue rate before ordering or cutting.")
                unknown_joins.append({"sectionName": f"{label} joining tube"})
    cost = dict(primary)
    panes, profiles, hardware, cuts, mesh_lines, rail_cuts = [], [], [], [], [], []
    breakdown = {}
    totals = {k: 0. for k in ("aluminiumCost", "glassClipCost", "coatingCost", "hardwareCost", "glassCost",
                               "meshCost", "epdmCost", "brushCost", "labourAmount", "installationAmount", "perWindowCost")}
    area_glass = 0.
    for module in modules:
        d, label, series = module["cost"], module["label"], module["series"]
        issues.extend(f"{label}: {x}" for x in d.get("costIssues") or [])
        if not d.get("ok") or d.get("missingClip") or d.get("missingMaterialRates"):
            issues.append(f"{label}: verify profile, glass and material setup before cutting.")
        if label == "Main module" and d.get("system") == "casement" and not d.get("geometryVerified"):
            certified = build_casement_workshop_plan(main_line)
            if certified and certified.get("state") == "sized":
                d["geometryVerified"] = True
        for key in totals:
            totals[key] += _f(d.get(key))
        for key, value in (d.get("breakdown") or {}).items():
            breakdown[key] = breakdown.get(key, 0.) + _f(value)
        for i, pane in enumerate((d.get("glass") or {}).get("panes") or [], 1):
            panes.append({**pane, "module": label, "seriesId": series,
                          "position": f"{label} · {pane.get('position') or 'Pane '+str(i)}"})
        area_glass += _f((d.get("glass") or {}).get("areaSft"))
        profiles.extend({**r, "seriesId": series, "module": label,
                         "sides": f"{label} · {r.get('sides') or r.get('remarks') or r.get('use') or 'profile'}"}
                        for r in d.get("profiles") or [])
        hardware.extend({**r, "module": label, "remarks": f"{label} · {r.get('remarks') or r.get('source') or ''}"}
                        for r in d.get("hardware") or [])
        cuts.extend({**r, "module": label, "profileFamily": d.get("profileFamily") or "casement"}
                    for r in d.get("cutSpecs") or [])
        mesh_lines.extend(d.get("meshLines") or [])
        rail_cuts.extend({**r, "module": label} for r in d.get("separateRailCuts") or [])

    cuts.extend(connector_cuts)
    profiles.extend(connector_profiles)
    extra = sum(_f(c["lengthM"]) * _f(c["aluminiumPerM"]) for c in connector_cuts)
    totals["aluminiumCost"] += extra
    totals["perWindowCost"] += extra
    breakdown["aluminium"] = _f(breakdown.get("aluminium")) + extra
    breakdown["profiles"] = _f(breakdown.get("profiles")) + extra
    nest = nest_cuts_by_section(cuts, remnant_pool=remnant_pool, reuse=True, default_std_m=5.85)
    glass = {**(primary.get("glass") or {}), "panes": panes, "paneCount": len(panes),
             "areaSft": round(area_glass, 3), "amount": round(totals["glassCost"], 2),
             "areaBasis": "Separate workshop modules",
             "widthMm": panes[0]["widthMm"] if panes else None,
             "heightMm": panes[0]["heightMm"] if panes else None,
             "sizeLabel": " + ".join(f"{p['widthMm']:g}×{p['heightMm']:g} mm" for p in panes)}
    area = _f(line.get("width")) * _f(line.get("height")) / 1_000_000 * 10.7639
    geometry = len(modules) == 1 + len(plan["fixed"]) and all(m["cost"].get("geometryVerified") is True for m in modules)
    if not geometry:
        issues.append("Verify the cut geometry for each module before fabrication.")
    ok = all(bool(m["cost"].get("ok")) for m in modules) and len(modules) == 1 + len(plan["fixed"])
    ready = bool(ok and geometry and not issues)
    profit_pct = _f(primary.get("profitPercent"))
    unit_profit = totals["perWindowCost"] * profit_pct / 100
    unit_total = totals["perWindowCost"] + unit_profit
    rate = round(unit_total / area, 1) if ready and area else None
    breakdown["profit"] = unit_profit
    breakdown["balance"] = _f(nest.get("balanceCost"))
    module_details = [{**{k: m[k] for k in ("label", "series", "bounds")},
                       "geometryVerified": bool(m["cost"].get("geometryVerified")),
                       "cost": m["cost"].get("perWindowCost")} for m in modules]
    cost.update({k: round(v * qty, 2) for k, v in totals.items() if k != "perWindowCost"})
    cost.update(ok=ok, qty=qty, areaSft=round(area, 3), saleUnit="sqft", costComplete=ready,
                costIssues=list(dict.fromkeys(issues)), geometryVerified=bool(geometry and not unknown_joins),
                perWindowCost=round(totals["perWindowCost"], 2),
                unitTotal=round(unit_total, 2), total=round(unit_total * qty, 2),
                profitAmount=round(unit_profit * qty, 2), suggestedSellRate=rate, costPerUnit=rate,
                profiles=profiles, hardware=hardware, cutSpecs=cuts, glass=glass,
                windowUnitWeight=_window_unit_weight(cuts + unknown_joins, panes,
                                                    _line_opt(line, "glass", "glassId"),
                                                    estimated=not ready, hardware=hardware, mesh=mesh_lines,
                                                    unverified=["Verify separate hardware and rails for each fixed module"]),
                separateRailCuts=rail_cuts, meshLines=mesh_lines,
                profileCost=round((totals["aluminiumCost"] + totals["coatingCost"]) * qty, 2),
                materialCost=round(sum(totals[k] for k in ("aluminiumCost", "coatingCost", "glassCost",
                                                           "meshCost", "hardwareCost")) * qty, 2),
                breakdown={k: round(v, 2) for k, v in breakdown.items()},
                externalFixedModules=module_details,
                nestGroups=nest.get("groups") or [], purchasedMetres=nest.get("purchasedMetres"),
                balanceMetres=nest.get("balanceMetres"), balanceCost=nest.get("balanceCost"),
                wastage=nest.get("wastage") or {}, remnants=nest.get("remnantsCreated") or [],
                remnantPool=nest.get("remnantPool") or {})
    if any(m["cost"].get("reason") == "fixed_glazing_catalogue_hold" for m in modules):
        # Match the native blocked-cost contract: the evaluation itself ran,
        # so the editor retains the explicit HOLD details. Only the known
        # main-module amount is an indicative budget, never a final cost/rate.
        cost.update(ok=True, costComplete=False, blockedFinalCost=True,
                    reason="fixed_glazing_catalogue_hold", issueType="configuration",
                    budgetEstimateTotal=round(totals["perWindowCost"] * qty, 2),
                    budgetBasis="Known modules only; fixed glazing and interface not priced.",
                    total=0.0, unitTotal=0.0, perWindowCost=None, profitAmount=None,
                    suggestedSellRate=None, costPerUnit=None)
    return cost

def compute_design_cost(
    line: Mapping[str, Any],
    *,
    product: Mapping[str, Any] | None = None,
    remnant_pool: MutableMapping[str, list[float]] | None = None,
    public_quote: bool = False,
) -> dict[str, Any]:
    """Route to casement / sliding design cost; stub otherwise."""
    product = product if isinstance(product, Mapping) else {}
    if not product and _str(line.get("product") or line.get("productId")):
        try:
            from WEOS.factory.product_loader import load_product
            from WEOS.factory.quote_item_snapshot import product_id_of

            product = load_product(product_id_of(line), strict=False)
        except Exception:
            product = {}
    from WEOS.factory.line_kind import specialty_materials_world

    specialty = specialty_materials_world(line, product=product)
    if specialty:
        return {"ok": False, "costEngine": "stub", "reason": "specialty-materials",
                "materialWorld": specialty, "total": 0.0}
    from WEOS.factory.glass_compatibility import line_glass_issue, incompatible_cost, checked_cost
    compatibility_issue = line_glass_issue(line, product)
    if compatibility_issue:
        return incompatible_cost(compatibility_issue)
    opts = line.get("options") or {}
    parts = line.get("partitions") or opts.get("partitions")
    if parts:
        from WEOS.factory.layout_options import line_layout_options

        system = _str(line_layout_options(line).get("system") or product.get("setupType")).lower()
        if system in {"sliding", "casement", "openable", "fix", "fixed"}:
            mixed = _compute_external_fixed_cost(line, product, parts, remnant_pool=remnant_pool,
                                                 public_quote=public_quote)
            if mixed is not None:
                return checked_cost(line, product, mixed)
    if "minimul" in {product.get("id"), line.get("product"), line.get("productId"),
                     line.get("sectionSeries"), opts.get("sectionSeries")}:
        from WEOS.factory.minimul import compute_minimul_cost
        from WEOS.factory.product_loader import load_product

        series = product if product.get("id") == "minimul" else load_product("minimul")
        return checked_cost(line, series, compute_minimul_cost(line, series))
    # Prefer Excel series product when cart product is an engine + sectionSeries
    payload = dict(line) if isinstance(line, Mapping) else {}
    series_id = _str(
        payload.get("sectionSeries")
        or (payload.get("options") or {}).get("sectionSeries")
        or product.get("sectionSeries")
    )
    if series_id and series_id != _str(product.get("id")):
        try:
            from WEOS.factory.product_loader import load_product

            series_prod = load_product(series_id, strict=False)
            if isinstance(series_prod.get("setup"), Mapping) and setup_has_profile_rates(series_prod["setup"]):
                product = series_prod
        except Exception:
            pass
    setup = resolve_costing_setup(payload, product=product)
    if remnant_pool is not None:
        payload["_remnantPool"] = remnant_pool
    system = _str(
        payload.get("system")
        or (payload.get("options") or {}).get("system")
        or (setup or {}).get("type")
        or product.get("productType")
        or ""
    ).lower()
    if "casement" in system or "openable" in system or (setup and _str(setup.get("type")) == "casement"):
        return checked_cost(payload, product, compute_casement_design_cost(payload, product=product, setup=setup))
    if "sliding" in system or (setup and _str(setup.get("type")) == "sliding"):
        return checked_cost(payload, product, compute_sliding_design_cost(payload, product=product, setup=setup, public_quote=public_quote))
    if payload.get("casementLayout") or (payload.get("options") or {}).get("casementLayout"):
        return checked_cost(payload, product, compute_casement_design_cost(payload, product=product, setup=setup))
    return {"ok": False, "costEngine": "stub", "reason": "unsupported", "total": 0.0}


def _line_profile_family(line: Mapping[str, Any], cost: Mapping[str, Any] | None = None) -> str:
    """sliding | casement — wastage pools stay within family (rulebook v2 §4)."""
    fam = _str((cost or {}).get("profileFamily") or (cost or {}).get("system")).lower()
    if "casement" in fam or "openable" in fam:
        return "casement"
    if "sliding" in fam:
        return "sliding"
    system = _str(
        line.get("system")
        or (line.get("options") or {}).get("system")
        or ""
    ).lower()
    if "casement" in system or "openable" in system:
        return "casement"
    if "sliding" in system:
        return "sliding"
    if line.get("casementLayout") or (line.get("options") or {}).get("casementLayout"):
        return "casement"
    return fam or "sliding"


def _expand_cut_specs_for_qty(
    specs: Sequence[Mapping[str, Any]],
    *,
    qty: float,
    line_id: Any,
    family: str,
) -> list[dict[str, Any]]:
    """Replicate one-window cut list by line qty; tag window + family."""
    q = max(int(round(_f(qty, 1.0))), 1)
    out: list[dict[str, Any]] = []
    for spec in specs or []:
        if not isinstance(spec, Mapping) or _f(spec.get("lengthM")) <= 0:
            continue
        for copy_i in range(q):
            row = dict(spec)
            row["lineId"] = line_id
            row["profileFamily"] = _str(spec.get("profileFamily")) or family
            row["qtyCopy"] = copy_i
            out.append(row)
    return out


def _used_profile_costs(specs: Sequence[Mapping[str, Any]]) -> dict[str, float]:
    """Net used profile material + coating from cut lengths (before nesting)."""
    used_al = 0.0
    used_coat = 0.0
    used_m = 0.0
    for s in specs or []:
        if not isinstance(s, Mapping):
            continue
        Lm = _f(s.get("lengthM"))
        if Lm <= 0:
            continue
        used_al += Lm * _f(s.get("aluminiumPerM"))
        used_coat += Lm * _f(s.get("coatingPerM"))
        used_m += Lm
    return {
        "usedAluminium": round(used_al, 4),
        "usedCoating": round(used_coat, 4),
        "usedMetres": round(used_m, 4),
    }


def allocate_family_wastage(
    line_used: Sequence[Mapping[str, Any]],
    family_wastage: Mapping[str, Mapping[str, float]],
) -> dict[str, dict[str, float]]:
    """Distribute family closing wastage ₹ by used-profile material cost share.

    window share = family_wastage × window_used / family_used_total.
    Rounding remainder lands on the last applicable line. Zero family used cost
    with leftover allocation stays ``unallocated``.
    """
    by_line: dict[str, dict[str, float]] = {}
    unallocated: dict[str, float] = {"aluminium": 0.0, "coating": 0.0}
    families = sorted({_str(r.get("family") or "sliding") for r in line_used})
    for fam in families:
        members = [r for r in line_used if _str(r.get("family") or "sliding") == fam]
        waste = family_wastage.get(fam) if isinstance(family_wastage.get(fam), Mapping) else {}
        waste_al = _f((waste or {}).get("aluminium"))
        waste_coat = _f((waste or {}).get("coating"))
        total_used = sum(_f(m.get("usedAluminium")) for m in members)
        if (waste_al > 1e-9 or waste_coat > 1e-9) and total_used <= 1e-9:
            unallocated["aluminium"] += waste_al
            unallocated["coating"] += waste_coat
            for m in members:
                lid = _str(m.get("lineId"))
                by_line[lid] = {"aluminium": 0.0, "coating": 0.0, "unallocated": True}
            continue
        assigned_al = 0.0
        assigned_coat = 0.0
        for i, m in enumerate(members):
            lid = _str(m.get("lineId"))
            share = (_f(m.get("usedAluminium")) / total_used) if total_used > 0 else 0.0
            if i == len(members) - 1:
                al_share = round(waste_al - assigned_al, 2)
                coat_share = round(waste_coat - assigned_coat, 2)
            else:
                al_share = round(waste_al * share, 2)
                coat_share = round(waste_coat * share, 2)
                assigned_al += al_share
                assigned_coat += coat_share
            by_line[lid] = {
                "aluminium": al_share,
                "coating": coat_share,
                "share": round(share, 6),
                "unallocated": False,
            }
    return {
        "byLine": by_line,
        "unallocated": {k: round(v, 2) for k, v in unallocated.items()},
    }


def _purchase_list_from_nest(nest: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Full bars to buy from a commercial/factory nest (rulebook v2 §2)."""
    rows: list[dict[str, Any]] = []
    for g in nest.get("groups") or []:
        if not isinstance(g, Mapping):
            continue
        pack = g.get("pack") if isinstance(g.get("pack"), Mapping) else {}
        bars = int(pack.get("bars") or g.get("bars") or 0)
        if bars <= 0:
            continue
        std_m = _f(pack.get("stdLengthM"))
        rows.append({
            "key": _str(g.get("key")),
            "sectionName": _str(g.get("sectionName") or g.get("key")),
            "bars": bars,  # Commercial estimate only when a group has overlength cuts.
            "overlengthCuts": g.get("overlengthCuts") or [],
            "stdLengthM": round(std_m, 4),
            "stdLengthFt": round(std_m / 0.3048, 2) if std_m else None,
            "usedKg": g.get("usedKg"),
            "purchaseKg": g.get("purchaseKg"),
            "purchasedMetres": round(_f(pack.get("purchasedMetres")), 4),
            "aluminiumCost": round(_f(g.get("aluminiumCost")), 2),
            "coatingCost": round(_f(g.get("coatingCost")), 2),
            "balanceMetres": round(_f(g.get("balanceMetres")), 4),
            "balanceCost": round(_f(g.get("balanceCost")), 2),
            "coatFullBars": bool(g.get("coatFullBars")),
        })
    return rows


def compute_quote_design_costs(
    lines: Sequence[Mapping[str, Any]],
    *,
    persist_remnants: bool = False,
    use_approved_stock: bool = False,
    source_quote: str | None = None,
    source_version: int | str | None = None,
) -> dict[str, Any]:
    """Quote-wide commercial nest + family wastage allocation (rulebook v2).

    1. Cost each window alone for BOM / glass / HW (cut list source).
    2. Nest all cuts per family with same-quote offcut reuse (threshold 0 —
       any leftover that fits is reused; final balance is closing wastage).
    3. Quote cost ignores approved old stock unless ``use_approved_stock``
       (factory cutting plan). Purchase list = new full bars after nesting.
    4. Allocate closing balance ₹ within each family by used-profile share.
    """
    results: list[dict[str, Any]] = []
    line_meta: list[dict[str, Any]] = []
    cuts_by_family: dict[str, list[dict[str, Any]]] = {"sliding": [], "casement": []}
    coat_full = True

    for raw in lines or []:
        if not isinstance(raw, Mapping) or raw.get("cancelled"):
            continue
        # Per-line nest is only a cut-list / BOM source; quote Al is rewritten below.
        cost = compute_design_cost(raw)
        line_id = raw.get("lineId") or raw.get("id") or f"L{len(line_meta)+1}"
        family = _line_profile_family(raw, cost if isinstance(cost, Mapping) else None)
        qty = max(_f(raw.get("qty") or raw.get("quantity"), 1.0), 1.0)
        specs = _expand_cut_specs_for_qty(
            (cost.get("cutSpecs") if isinstance(cost, Mapping) else None) or [],
            qty=qty,
            line_id=line_id,
            family=family,
        )
        used = _used_profile_costs(specs)
        if isinstance(cost, Mapping) and cost.get("ok"):
            # Prefer cut-only coating flag from nest if present
            if (cost.get("wastage") or {}).get("coatFullBars") is False:
                coat_full = False
        family_usage = {}
        for spec in specs:
            cut_family = spec["profileFamily"]
            cuts_by_family.setdefault(cut_family, []).append(spec)
            family_usage[cut_family] = family_usage.get(cut_family, 0.) + _f(spec["lengthM"]) * _f(spec.get("aluminiumPerM"))
        if not family_usage:
            family_usage[family] = 0.
        line_meta.append({
            "lineId": line_id,
            "family": family,
            "familyUsage": family_usage,
            "qty": qty,
            "raw": raw,
            "cost": cost,
            "usedAluminium": used["usedAluminium"],
            "usedCoating": used["usedCoating"],
            "usedMetres": used["usedMetres"],
            "cutCount": len(specs),
        })

    family_nests: dict[str, dict[str, Any]] = {}
    family_wastage: dict[str, dict[str, float]] = {}
    purchase_list: list[dict[str, Any]] = []
    all_remnants: list[dict[str, Any]] = []
    remnant_pool_out: dict[str, list[float]] = {}

    for fam, fam_cuts in cuts_by_family.items():
        if not fam_cuts:
            continue
        # Quote costing: never seed approved stock. Factory plan may.
        seed_pool: dict[str, list[float]] = {}
        if use_approved_stock:
            try:
                from WEOS.factory.remnant_stock import leftovers_for_nesting

                for spec in fam_cuts:
                    key = _str(spec.get("key"))
                    if not key or key in seed_pool:
                        continue
                    leftovers = leftovers_for_nesting(
                        series=spec.get("series"),
                        section=spec.get("sectionName"),
                        colour=spec.get("colour"),
                    )
                    seed_pool[key] = [
                        _f(x.get("lengthMm")) / 1000.0
                        for x in leftovers
                        if _f(x.get("lengthMm")) > 0
                    ]
            except Exception:
                seed_pool = {}
        nest = nest_cuts_by_section(
            fam_cuts,
            remnant_pool=seed_pool,
            reuse=True,
            # v2 §1: in-quote reuse has no fixed leftover floor
            wastage_threshold_m=0.0,
            default_std_m=5.85 if fam == "sliding" else 3.0,
            coat_full_bars=coat_full,
        )
        family_nests[fam] = nest
        bal_al = _f(nest.get("balanceCost"))
        # Full-bar coating: include coating on balance once; cut-only → 0.
        bal_coat = 0.0
        if coat_full:
            for g in nest.get("groups") or []:
                if not isinstance(g, Mapping):
                    continue
                bal_coat += _f(g.get("balanceMetres")) * _f(g.get("coatingPerM"))
        family_wastage[fam] = {
            "aluminium": round(bal_al, 2),
            "coating": round(bal_coat, 2),
            "balanceMetres": round(_f(nest.get("balanceMetres")), 4),
        }
        for row in _purchase_list_from_nest(nest):
            row["profileFamily"] = fam
            purchase_list.append(row)
        for r in nest.get("remnantsCreated") or []:
            if isinstance(r, Mapping):
                piece = dict(r)
                piece["profileFamily"] = fam
                all_remnants.append(piece)
        for k, v in (nest.get("remnantPool") or {}).items():
            if isinstance(v, list):
                remnant_pool_out.setdefault(str(k), []).extend(_f(x) for x in v)

    alloc = allocate_family_wastage(
        [
            {
                "lineId": (_str(m["lineId"]) + "|" + fam),
                "family": fam,
                "usedAluminium": used,
            }
            for m in line_meta for fam, used in m["familyUsage"].items()
        ],
        family_wastage,
    )
    by_line_waste = alloc.get("byLine") if isinstance(alloc.get("byLine"), Mapping) else {}

    totals = {
        "aluminium": 0.0,
        "coating": 0.0,
        "glass": 0.0,
        "hardware": 0.0,
        "labour": 0.0,
        "installation": 0.0,
        "wastage": 0.0,
        "total": 0.0,
        "usedAluminium": 0.0,
        "allocatedWastage": 0.0,
    }

    for m in line_meta:
        cost = dict(m["cost"]) if isinstance(m["cost"], Mapping) else {"ok": False}
        lid = _str(m["lineId"])
        fractions = {fam: by_line_waste.get(lid + "|" + fam) or {} for fam in m["familyUsage"]}
        waste_al = sum(_f(v.get("aluminium")) for v in fractions.values())
        waste_coat = sum(_f(v.get("coating")) for v in fractions.values())
        share = next(iter(fractions.values())) if len(fractions) == 1 else {
            "aluminium": round(waste_al, 2), "coating": round(waste_coat, 2), "families": fractions}
        used_al = _f(m["usedAluminium"])
        used_coat = _f(m["usedCoating"])
        # Commercial Al/coat = used + allocated closing balance (purchase breakup).
        new_al = used_al + waste_al
        new_coat = used_coat + waste_coat
        # Rebuild unit economics from replaced profile costs.
        qty = max(_f(m["qty"]), 1.0)
        hw = _f(cost.get("hardwareCost"))
        glass = _f(cost.get("glassCost"))
        mesh = _f(cost.get("meshCost"))
        labour = _f(cost.get("labourAmount"))
        install = _f(cost.get("installationAmount"))
        profit_pct = _f(cost.get("profitPercent"))
        # design_cost stores qty-multiplied component costs — normalize to unit then reapply.
        unit_al = new_al / qty
        unit_coat = new_coat / qty
        unit_hw = hw / qty
        unit_glass = glass / qty
        unit_mesh = mesh / qty
        unit_labour = labour / qty
        unit_install = install / qty
        material_sub = unit_al + unit_coat + unit_hw + unit_glass + unit_mesh
        cost_before = material_sub + unit_labour + unit_install
        profit_amt = cost_before * (profit_pct / 100.0) if profit_pct else 0.0
        unit_total = cost_before + profit_amt
        area_sft = _f(cost.get("areaSft"))
        sale_unit = _str(cost.get("saleUnit") or "sqft")
        if sale_unit == "rft":
            suggested = cost.get("suggestedSellRate")
        else:
            suggested = round(unit_total / area_sft, 1) if area_sft > 0 else cost.get("suggestedSellRate")

        br = dict(cost.get("breakdown") or {}) if isinstance(cost.get("breakdown"), Mapping) else {}
        br["aluminium"] = round(unit_al, 2)
        br["coating"] = round(unit_coat, 2)
        br["profiles"] = round(unit_al + unit_coat, 2)
        br["wastage"] = round(waste_al / qty, 2)
        br["balance"] = round(waste_al / qty, 2)
        br["allocatedWastage"] = round((waste_al + waste_coat) / qty, 2)
        br["usedAluminium"] = round(used_al / qty, 2)
        br["profit"] = round(profit_amt, 2)

        cost["aluminiumCost"] = round(new_al, 2)
        cost["coatingCost"] = round(new_coat, 2)
        cost["profileCost"] = round(new_al + new_coat, 2)
        cost["wastageCost"] = round(waste_al, 2)
        cost["allocatedWastageAluminium"] = round(waste_al, 2)
        cost["allocatedWastageCoating"] = round(waste_coat, 2)
        cost["usedAluminiumCost"] = round(used_al, 2)
        cost["usedCoatingCost"] = round(used_coat, 2)
        cost["materialCost"] = round(material_sub * qty, 2)
        cost["unitTotal"] = round(unit_total, 2)
        cost["total"] = round(unit_total * qty, 2)
        cost["perWindowCost"] = round(cost_before, 2)
        cost["usedCutCostPerWindow"] = round((used_al + used_coat + hw + glass + mesh + labour + install) / qty, 2)
        cost["stockBasisCostPerWindow"] = round(cost_before, 2)
        cost["stockBalanceCost"] = round(waste_al + waste_coat, 2)
        if cost.get("costComplete") is False:
            suggested = None
        cost["profitAmount"] = round(profit_amt * qty, 2)
        cost["suggestedSellRate"] = suggested
        cost["costPerUnit"] = suggested
        cost["breakdown"] = br
        cost["quoteNestFamily"] = m["family"]
        cost["wastageShare"] = share
        nests = [family_nests[fam] for fam in m["familyUsage"] if fam in family_nests]
        cost["balanceMetres"] = round(sum(_f(n.get("balanceMetres")) for n in nests), 4) if nests else None
        cost["balanceCost"] = round(waste_al, 2)
        cost["purchasedMetres"] = round(sum(_f(n.get("purchasedMetres")) for n in nests), 4) if nests else None
        cost["nestGroups"] = [g for n in nests for g in n.get("groups") or []]
        if len(nests) == 1:
            cost["wastage"] = nests[0].get("wastage") or cost.get("wastage")
        cost["remnants"] = [
            r for r in all_remnants
            if isinstance(r, Mapping) and _str(r.get("profileFamily")) in m["familyUsage"]
        ]
        cost["remnantPool"] = {k: v for n in nests for k, v in (n.get("remnantPool") or {}).items()}

        results.append({"lineId": m["lineId"], "cost": cost, "family": m["family"]})
        if cost.get("ok"):
            totals["aluminium"] += _f(cost.get("aluminiumCost"))
            totals["coating"] += _f(cost.get("coatingCost"))
            totals["glass"] += _f(cost.get("glassCost"))
            totals["hardware"] += _f(cost.get("hardwareCost"))
            totals["labour"] += _f(cost.get("labourAmount"))
            totals["installation"] += _f(cost.get("installationAmount"))
            totals["wastage"] += waste_al
            totals["usedAluminium"] += used_al
            totals["allocatedWastage"] += waste_al + waste_coat
            totals["total"] += _f(cost.get("total"))

    # Stock: only >~3 ft pieces; quote costing never posts theoretical unused of unused bars.
    stock_remnants = [
        r for r in all_remnants
        if isinstance(r, Mapping) and is_reusable_remnant_m(_f(r.get("lengthM")))
    ]
    for r in stock_remnants:
        if source_quote:
            r["sourceQuote"] = _str(source_quote)
        if source_version is not None:
            r["sourceVersion"] = source_version
        r["source"] = _str(r.get("source") or "quote_approval")

    persisted = None
    if persist_remnants and stock_remnants:
        try:
            persisted = merge_remnants_into_stock(
                stock_remnants,
                source_quote=source_quote,
                source_version=source_version,
            )
        except TypeError:
            # Older signature without idempotency kwargs
            try:
                persisted = merge_remnants_into_stock(stock_remnants)
            except Exception as exc:
                persisted = {"ok": False, "error": str(exc)}
        except Exception as exc:
            persisted = {"ok": False, "error": str(exc)}

    purch_m = sum(_f(n.get("purchasedMetres")) for n in family_nests.values())
    purch_al = sum(_f(n.get("aluminiumCost")) for n in family_nests.values())
    purch_coat = sum(_f(n.get("coatingCost")) for n in family_nests.values())

    return {
        "ok": True,
        "rulebook": "v2",
        "lines": results,
        "totals": {k: round(v, 2) for k, v in totals.items()},
        "familyNests": {k: {
            "purchasedMetres": v.get("purchasedMetres"),
            "balanceMetres": v.get("balanceMetres"),
            "balanceCost": v.get("balanceCost"),
            "aluminiumCost": v.get("aluminiumCost"),
            "coatingCost": v.get("coatingCost"),
            "wastage": v.get("wastage"),
            "groups": v.get("groups"),
        } for k, v in family_nests.items()},
        "familyWastage": family_wastage,
        "wastageAllocation": alloc,
        "purchaseList": purchase_list,
        "purchaseSummary": {
            "purchasedMetres": round(purch_m, 4),
            "aluminiumCost": round(purch_al, 2),
            "coatingCost": round(purch_coat, 2),
            "bars": sum(int(r.get("bars") or 0) for r in purchase_list),
        },
        "remnantPool": {k: [round(_f(x), 4) for x in v] for k, v in remnant_pool_out.items()},
        "remnants": stock_remnants,
        "closingRemnants": all_remnants,
        "persistedStock": persisted,
        "useApprovedStock": bool(use_approved_stock),
        "coatFullBars": bool(coat_full),
        "wastageThresholdFt": 0.0,  # in-quote commercial reuse floor
        "stockWastageThresholdFt": WASTAGE_MAX_REUSABLE_FT,
        "notes": (
            "Rulebook v2: quote-wide nest per family, same-quote offcut reuse, "
            "new-material quote cost (old stock ignored"
            + (" unless factory use_approved_stock)." if use_approved_stock else ").")
            + " Closing balance allocated by used-profile share within family."
            + (" Stock remnants >3 ft merged into inventory.json." if persist_remnants else "")
        ),
    }
