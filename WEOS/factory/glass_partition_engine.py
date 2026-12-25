"""16×45 glass-partition fabrication and commercial schedule.

Use the catalogue defaults only when a saved quote has no override. Each quote
line snapshots its effective setup so a future price change doesn't rewrite it.
"""
from __future__ import annotations

from functools import lru_cache
import json
from copy import deepcopy
import math
import os
from pathlib import Path
from xml.sax.saxutils import escape

MM_PER_FT = 304.8
SQMM_PER_SQFT = MM_PER_FT ** 2


@lru_cache(maxsize=1)
def partition_catalogue():
    data = json.loads((Path(__file__).resolve().parents[1] / "seed_data/glass_partition.json").read_text())
    # Supplier rates are server-only configuration, never published with the
    # repository or the public options payload. Missing rates fail closed.
    cloud_rates = {}
    try:
        raw = json.loads(os.environ.get("WEOS_PARTITION_CLOUD_RATES", "{}"))
        for mm in ("6", "8"):
            for shade in ("clear", "brown", "grey", "extra_clear"):
                value = raw.get(mm, {}).get(shade)
                if isinstance(value, (int,float)) and not isinstance(value,bool) and math.isfinite(value) and value > 0:
                    cloud_rates.setdefault(mm,{})[shade] = value
    except (ValueError, TypeError, AttributeError):
        cloud_rates = {}
    data["cloudRates"] = cloud_rates
    return data


def cloud_glass_catalogue_item(glass_id, thickness):
    """Distinct partition cloud glass SKU; no substitution with plain/fluted glass."""
    if not str(glass_id).startswith("cloud_"):
        return None
    prefix = f"cloud_{thickness:g}_"
    if not glass_id.startswith(prefix):
        raise ValueError("Cloud glass does not match the chosen thickness")
    shade = glass_id[len(prefix):]
    rate = partition_catalogue()["cloudRates"].get(f"{thickness:g}", {}).get(shade)
    if rate is None:
        raise ValueError("Choose a supported 6 or 8 mm cloud glass shade")
    return {"shade": shade, "rate": rate, "name": f"{thickness:g} mm {shade.replace('_', ' ')} cloud glass",
            "colour": "clear" if shade == "extra_clear" else shade}


def partition_glass_library_item(glass_id, thickness):
    """Resolve the selected single pane within the caller's Glass Library scope."""
    from WEOS.factory.glass_catalogue import get_glass

    if glass_id == "5mm_toughened":
        glass_id = "5mm_clear_toughened"  # historical 5 mm picker alias
    if not glass_id or len(glass_id) > 160:
        return {}
    try:
        item = get_glass(glass_id)
    except FileNotFoundError:
        return {}
    if item.get("makeup", "single") != "single":
        raise ValueError("Choose a single glass pane for this partition system")
    if float(item.get("overallMm") or item.get("thicknessMm") or 0) != thickness:
        raise ValueError("Selected glass does not match the chosen thickness")
    return item


def partition_library_rate(item):
    if item.get("status", "active") != "active":
        return None
    unit = str(item.get("rateUnit") or "sqft").lower().strip()
    rate = item.get("rate")
    if rate in (None, ""):
        return None
    if unit in ("sqft", "sft", "sq ft"):
        return float(rate)
    if unit in ("sqm", "m2", "sq m"):
        return float(rate) * .09290304
    return None


def partition_fixing_requirements(config, installed_kg):
    """Backing is decided per installed opening, not the quote's aggregate weight."""
    layers = partition_catalogue()["supportPlyLayersMm"]
    mandatory = config != "1+1" or (installed_kg is not None and installed_kg > 70)
    if mandatory:
        ply = " + ".join(map(str, layers))
        return layers, (f"Customer to provide level, aligned {ply} mm plywood backing before fitting. "
                        "Direct fixing to the beam is not permitted. "
                        "Backing and site preparation are not included in this quote. "
                        "Verify the substrate and anchors for the installed load.")
    return [], ("Level plywood backing is recommended, not required. If omitted, the customer must "
                "provide a properly levelled and aligned beam for fitting. "
                "Backing and site preparation are not included in this quote. "
                "Verify the substrate and anchors for the installed load.")


def plan_track_stock(track_span_mm, track_count, stock_lengths_ft):
    """Buy the fewest total stock feet for equal, full-width cuts in one opening."""
    # State n covers exactly n lanes; a stock bar may produce more than one lane.
    # No joints or cross-opening remnants are assumed by this workshop plan.
    best = [()] + [None] * track_count
    for n in range(1, track_count + 1):
        candidates = []
        for ft in stock_lengths_ft:
            fits = min(n, int((ft * MM_PER_FT + 1e-7) // track_span_mm))
            for lanes in range(1, fits + 1):
                prior = best[n - lanes]
                if prior is not None:
                    candidates.append(prior + ((ft, lanes),))
        if candidates:
            best[n] = min(candidates, key=lambda plan: (
                round(sum(ft for ft, _ in plan), 8), len(plan), tuple(sorted(plan))
            ))
    if best[track_count] is None:
        raise ValueError(f"Track length (ft): {track_span_mm / MM_PER_FT:g} exceeds the largest configured stock")
    return sorted(best[track_count], reverse=True)


def nominal_partition_panel_width(width, kit, overlap, movement):
    """Single established equal-leaf rule for native and public estimates."""
    clear = width - movement
    if kit.get("centre"):
        return (clear / 2 + overlap) / 2
    return (clear + overlap * kit["sliding"]) / (kit["fixed"] + kit["sliding"])


def partition_layout_basis():
    """Measurement-only configuration hints; no rates or vendor data."""
    basis=partition_catalogue()
    return {**{k:basis[k] for k in ("overlapMm","movementGapMm","cutStepMm","profileFaceMm","profileStockMm")},
            "preferredMinMm":762.0,"preferredMaxMm":1066.8,
            "kits":[{"id":key,"fixed":kit["fixed"],"sliding":kit["sliding"],"centre":bool(kit.get("centre"))}
                    for key,kit in basis["kits"].items()]}


def compute_partition(cfg, *, geometry_only=False):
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
    raw_w = nominal_partition_panel_width(w,kit,overlap,movement)
    pw = cut(raw_w)
    if pw <= 2 * face or (pw <= overlap and not kit.get("centre")):
        raise ValueError("Opening is too narrow for this panel layout")
    if pw > profile_stock:
        raise ValueError("A horizontal panel member exceeds the configured profile stock length")
    # Wider vendor-selected leaves can use two full bars instead of being
    # rejected just because the pair does not fit on one bar.
    horizontal_bars_per_panel = 1 if 2 * pw <= profile_stock else 2

    finish = cfg.get("colour") or "matt_black"
    defaults = basis["finishes"].get(str(finish), {})
    vertical_rate = setting("verticalRate", defaults.get("vertical"))
    horizontal_rate = setting("horizontalRate", defaults.get("horizontal"))
    divider_rate = setting("dividerRate", defaults.get("divider"))
    # Old fully priced snapshots did not bill bending; do not rewrite them.
    # A new design (or explicit override) uses the current catalogue setting.
    historical_bending = ("trackSpanMm" in overrides and "bendingRate" not in overrides)
    bending_rate = 0.0 if historical_bending else setting("bendingRate")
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
    # Measured concepts need real panel geometry, not assumed track stock.
    track_plan = [] if geometry_only else plan_track_stock(track_span, track_count, track_stocks)
    masses = {key: setting(key) for key in ("verticalStockKg", "horizontalStockKg", "dividerStockKg",
              "trackKgPerFt", "cornerConnectorKg", "hardwareKgPerSet", "glassDensityKgM3")}
    thickness = number(cfg.get("glassThicknessMm"), "glass thickness", 1, 100)
    from WEOS.factory.glass_compatibility import RULES
    if thickness > RULES["telescopic"]["maximumMm"] or thickness not in basis["thicknessMm"]:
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
    cloud = cloud_glass_catalogue_item(glass_id, thickness)
    if cloud and treatment == "ready_nano":
        raise ValueError("Cloud glass cannot use the ready nano glass option")
    if cloud and treatment == "extra_clear":
        raise ValueError("Select the exact extra clear cloud glass option instead")
    library_item = {} if fluted_colour or cloud or treatment == "ready_nano" else partition_glass_library_item(glass_id, thickness)
    colour = fluted_colour or (cloud or {}).get("colour") or library_item.get("colour") or cfg.get("glassColour") or "clear"
    if treatment == "ready_nano":
        if thickness != basis["readyNanoThicknessMm"]:
            raise ValueError("Ready-made nano-coated glass requires 10 mm glass")
        glass_rate = setting("readyNanoRate")
        treatment_rate = 0
    elif treatment == "none" or treatment in treatment_rates:
        glass_rate = setting("glassRate", fluted.get(fluted_colour) if fluted_colour else cloud["rate"] if cloud else partition_library_rate(library_item))
        treatment_rate = setting("glassFinishRate", treatment_rates.get(treatment, 0))
    else:
        raise ValueError("Choose a recognised glass finish")

    from WEOS.factory.partition_infill import design_for_partition, design_zones, stock_bars, visible_rings

    glass_label = f"{thickness:g} mm ready-made nano-coated glass" if treatment == "ready_nano" else (
        (f"{thickness:g} mm {fluted_colour} fluted glass" if fluted_colour else
         str((cloud or {}).get("name") or library_item.get("name") or cfg.get("glassLabel") or f"{thickness:g} mm glass")[:100])
        + (f" + {treatment_labels[treatment]}" if treatment in treatment_rates else ""))
    default_glass = {"name":glass_label, "thickness":thickness, "rate":glass_rate,
                     "finish":treatment, "finishRate":treatment_rate, "fluted":bool(fluted_colour), "type":"fluted" if fluted_colour else "plain",
                     "colour":colour, **({"glassAppearance":"cloud","opticalFinish":"extra_clear" if cloud["shade"]=="extra_clear" else treatment} if cloud else {})}

    def zone_glass(value):
        if not value or value.get("type", "inherit") == "inherit":
            spec = dict(default_glass)
            if not value:
                return spec
            return zone_surcharge(value,spec)
        mm = number(value.get("thickness"), "zone glass thickness", 1, 100)
        if mm > RULES["telescopic"]["maximumMm"] or mm not in basis["thicknessMm"]:
            raise ValueError("Use 4, 5, 6, 8 or 10 mm glass for a glass zone")
        typ = value["type"]
        glass_appearance=value.get("glassAppearance") or ("cloud" if typ=="custom" and any(token in str(value.get("name","")).lower() for token in ("cloud glass","hammered","water ripple")) else None)
        if glass_appearance is not None and (glass_appearance!="cloud" or typ not in ("custom","cloud")):
            raise ValueError("Cloud / hammered appearance requires custom glass with actual rate.")
        fabric_pattern=value.get("fabricPattern")
        fabric_sample=None
        if fabric_pattern:
            from WEOS.factory.woodenmax_telescopic import _fabric_swatches
            fabric_sample=_fabric_swatches().get(fabric_pattern)
            if typ!="custom" or not fabric_sample or glass_appearance:
                raise ValueError("Select a supported fabric glass sample.")
        colour = str(value.get("colour") or "clear")
        coat = value.get("finish") or "none"
        rate = None
        horizontal_flutes = False
        optical_finish = None
        if typ == "cloud":
            cloud_spec = cloud_glass_catalogue_item(f"cloud_{mm:g}_{colour}", mm)
            if coat == "extra_clear":
                raise ValueError("Choose the extra clear cloud glass shade directly")
            rate, name, colour = cloud_spec["rate"], cloud_spec["name"], cloud_spec["colour"]
            glass_appearance = "cloud"
            optical_finish = "extra_clear" if cloud_spec["shade"] == "extra_clear" else coat
        elif typ == "fluted":
            rate = basis["flutedRates"].get(f"{mm:g}", {}).get(colour)
            if rate is None:
                raise ValueError("Choose 6 or 8 mm fluted glass")
            name = f"{mm:g} mm {colour} fluted glass"
            horizontal_flutes = value.get("fluteDirection") == "horizontal"
            if horizontal_flutes:
                name += " (horizontal)"
        elif typ == "ready_nano":
            if mm != basis["readyNanoThicknessMm"]:
                raise ValueError("Ready-made nano glass is 10 mm")
            rate, coat = setting("readyNanoRate"), "none"
            name = f"{mm:g} mm ready-made nano-coated glass"
        elif typ == "plain":
            name = f"{mm:g} mm {colour} toughened glass"
            standard_id = (f"{mm:g}mm_toughened" if colour == "clear" else f"{mm:g}mm_{colour}_toughened")
            main_id = "5mm_toughened" if glass_id == "5mm_clear_toughened" else glass_id
            rate = (glass_rate if mm == thickness and main_id == standard_id and treatment != "ready_nano"
                    else partition_library_rate(partition_glass_library_item(standard_id, mm)))
        elif typ == "catalogue":
            picked_id = str(value.get("glassId") or "")
            item = partition_glass_library_item(picked_id, mm)
            if not item and not (value.get("effectiveName") and value.get("effectiveRate") is not None):
                raise ValueError("Select glass from the library for this thickness")
            name = str(value.get("effectiveName") or item.get("name") or picked_id)[:100]
            colour = str(value.get("effectiveColour") or item.get("colour") or colour)
            rate = partition_library_rate(item)
        elif typ == "custom":
            p = fabric_sample["label"] if fabric_sample else str(value.get("name") or "").strip()[:65]
            if not p:
                raise ValueError("Enter a name for custom glass")
            name = f"{mm:g} mm {p}"
        else:
            raise ValueError("Select a recognised glass type")
        if colour not in ("clear", "grey", "black", "brown") and typ != "catalogue":
            raise ValueError("Select a recognised glass colour")
        if coat != "none" and coat not in treatment_rates:
            raise ValueError("Select a recognised glass treatment")
        if value.get("rate") not in ("",None):
            rate = number(value["rate"], name + " rate")
        elif value.get("effectiveRate") is not None:
            rate = number(value["effectiveRate"], name + " saved rate")
        finish_rate = (number(value["effectiveFinishRate"],name+" saved finish rate")
                       if value.get("effectiveFinishRate") is not None else treatment_rates.get(coat,0))
        return zone_surcharge(value, {"name":name + (" + " + treatment_labels[coat] if coat != "none" else ""),
                "thickness":mm, "rate":rate, "finish":coat, "finishRate":finish_rate,
                "fluted":typ == "fluted", "colour":colour, "type":typ,
                "horizontalFlutes": typ == "fluted" and horizontal_flutes,
                **({"fabricPattern":fabric_pattern} if fabric_sample else {}),
                **({"glassAppearance":glass_appearance} if glass_appearance else {}),
                **({"opticalFinish":optical_finish} if optical_finish else {})})

    def zone_surcharge(value,spec):
        charge = value.get("surchargeRate")
        if charge in (None,""):
            return spec
        name = str(value.get("surchargeName") or "").strip()[:65]
        if not name:
            raise ValueError("Name the special glass work")
        return {**spec, "surchargeName":name, "surchargeRate":number(charge,"special glass rate")}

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

    layout_input = cfg.get("partitionDesign") or {}
    gallery_meta = {}
    if isinstance(layout_input,dict) and layout_input.get("galleryPreset"):
        from WEOS.factory.woodenmax_telescopic import WoodenMaxTelescopicDesignBody, telescopic_design_template
        preset=layout_input["galleryPreset"]
        sizing={k:v for k,v in dict(overlapMm=overlap,movementGapMm=movement,cutStepMm=step,
               topTrackMm=header,hardwareAllowanceMm=allowance,slidingBottomGapMm=moving_gap,fixedBottomGapMm=fixed_gap).items()}
        # Edited leaves keep their explicit geometry, while unedited ones and
        # new sashes get the native gallery pattern regenerated at the actual size.
        edited=layout_input.get("galleryEditedPanels") or []
        if not isinstance(edited,list) or any(not isinstance(i,str) for i in edited):
            raise ValueError("Invalid edited gallery panel selection")
        edited=[f"P{i}" for i in range(1,n+1) if f"P{i}" in edited]
        assembly_edited=layout_input.get("galleryAssemblyEdited") is True
        old_sizing=layout_input.get("gallerySizing")
        changed=(layout_input.get("galleryConfiguration"),layout_input.get("galleryWidthMm"),layout_input.get("galleryHeightMm")) != (key,w,h)
        if changed or (old_sizing is not None and old_sizing!=sizing):
            fresh=telescopic_design_template(WoodenMaxTelescopicDesignBody(width=w,height=h,configuration=key,preset=preset), geometry=sizing)
            old_panels=layout_input.get("panels") or {}
            for label,recipe in fresh["panels"].items():
                prior=old_panels.get(label) or {}
                if label in edited:
                    fresh["panels"][label]=deepcopy(prior) or {"dividers":[],"glass":{}}
                    continue
                # Valid custom pane choices can include zones absent from
                # the original recipe's sparse glass overrides.
                recipe.setdefault("glass",{}).update(deepcopy(prior.get("glass") or {}))
            if assembly_edited:
                fresh["assemblyPaths"]=deepcopy(layout_input.get("assemblyPaths") or [])
            layout_input={**layout_input,**fresh}
            if not fresh.get("assemblyPaths"):
                layout_input.pop("assemblyPaths",None)
            # Marked dimensions are retained and the native anchor checker
            # flags stale references. Never treat the old figures as verified.
        gallery_meta={k:layout_input[k] for k in ("galleryPreset","galleryConfiguration","galleryWidthMm","galleryHeightMm")}
        if old_sizing is not None or changed:
            gallery_meta["gallerySizing"]=sizing
        if edited:
            gallery_meta["galleryEditedPanels"]=edited
        if assembly_edited:
            gallery_meta["galleryAssemblyEdited"]=True
    layouts, extra_work, assembly_paths = design_for_partition(layout_input, [f"P{i}" for i in range(1,n+1)], number, w, h)
    from WEOS.factory.partition_dimensions import check_member_anchors, read_dimensions
    marked_dimensions = read_dimensions(layout_input.get("dimensions"),number,[f"P{i}" for i in range(1,n+1)],w,h,key)
    frozen_layouts = deepcopy(layouts)
    glass_groups = {}
    custom_divider_segments = []
    bending_plan = []
    assembly_bending = {}
    custom_connectors = 0
    custom_hold = []
    kerf = setting("dividerStockKerfMm")
    def add_pane(panel_name, zone_name, gw, gh, pc, spec, *, nominal_area=None, shape_cut=False):
        nonlocal glass_area
        if spec.get("horizontalFlutes"):
            # Turn the stock sheet, not the finished pane, to run the ribs across it.
            bill_w = ceil_stock(gw, glass_heights, f"{panel_name} {zone_name} rotated stock width (mm)")
            bill_h = ceil_stock(gh, glass_widths, f"{panel_name} {zone_name} rotated stock height (mm)")
        else:
            bill_w = ceil_stock(gw, glass_widths, f"{panel_name} {zone_name} glass width (mm)")
            bill_h = ceil_stock(gh, glass_heights, f"{panel_name} {zone_name} glass height (mm)")
        bills = pc * bill_w * bill_h / SQMM_PER_SQFT
        glass_area += bills
        group = (spec["name"],spec["rate"],spec["finish"],spec["finishRate"],spec.get("surchargeName"),spec.get("surchargeRate"))
        glass_groups[group] = glass_groups.get(group,0)+bills
        panes.append(dict(panel=panel_name, zone=zone_name, widthMm=gw, heightMm=gh, width_mm=gw, height_mm=gh,
                          billingWidthMm=bill_w, billingHeightMm=bill_h, billAreaSqft=round(bills,5),
                          cutAreaMm2=round(nominal_area if nominal_area is not None else gw*gh,3),
                          thicknessMm=spec["thickness"], thickness_mm=spec["thickness"],
                          qty=pc, quantity=pc, name=spec["name"], spec=spec["name"], templateRequired=shape_cut,
                          **({"specialWork":spec["surchargeName"]} if spec.get("surchargeName") else {})))

    dividers = 0
    for i, role in enumerate(roles, 1):
        name = f"P{i}"
        gap = fixed_gap if role == "fixed" else moving_gap
        ph = cut(h - header - allowance - gap)
        gh = cut(ph - 2 * rail_face + 2 * bite)
        if gh <= 0 or ph > profile_stock:
            raise ValueError("Panel height does not fit inside the opening and configured profile stock")
        panel_x = (i-1)*(pw-overlap) + (overlap+movement if kit.get("centre") and i>=3 else 0)
        panel = dict(label=name, xMm=panel_x, role=role, type=role, widthMm=pw, heightMm=ph, bottomGapMm=gap)
        panels.append(panel)
        profile(f"Vertical profile ({face:g}×{depth:g} mm)", ph, 2, name, angle=45)
        profile("Top / bottom panel profile", pw, 2, name, angle=45, collar_square=True)

        layout = layouts.get(name)
        assembly = [{**entry,"points":[[x-panel_x,y-gap] for x,y in entry["points"]],
                     **({"assemblyBendGroup":index} if entry.get("insideFirst") else {})}
                    for index,entry in enumerate(assembly_paths)]
        if assembly and layout is None:
            layout = {"dividers":[],"glass":{}}
        divider = pw - 2 * face + 2 * bite > glass_widths[-1]
        if layout:
            if divider and not layout["dividers"]:
                layout = {**layout, "dividers":[{"zone":"1","axis":"vertical","start":50,"end":50}]}
            zones, guides, aperture = design_zones(layout,pw,ph,face,rail_face,bite,divider_face,divider_bite,number,name,assembly)
            panel["hasDivider"] = False
            panel["zoneShapes"] = []
            panel["customDividers"] = guides
            if guides:
                custom_hold.append(f"{name}: verify custom divider joints, dimensions and glass templates before cutting.")
            for zone_id, poly in zones.items():
                x0,y0,x1,y1 = poly.bounds
                rectangular = poly.equals_exact(poly.envelope, 1e-7) or abs(poly.area-poly.envelope.area)<.01
                # A shaped pane is billed on its enclosing stock rectangle, not polygon area.
                # Report a deliberately rounded-up blank and never represent it as a finished cut.
                gw = cut(x1-x0) if rectangular else math.ceil(x1-x0-1e-8)
                zz_h = cut(y1-y0) if rectangular else math.ceil(y1-y0-1e-8)
                zone_parent = next((zone_id[:k] for k in range(len(zone_id),0,-1)
                                    if zone_id[:k] in layout["glass"]), None)
                selection = layout["glass"].get(zone_parent)
                spec = zone_glass(selection)
                if selection and selection.get("type","inherit") != "inherit":
                    saved = frozen_layouts[name]["glass"][zone_parent]
                    if saved.get("type") == "catalogue":
                        suffix = " + " + treatment_labels.get(spec["finish"], "")
                        saved["effectiveName"] = spec["name"].removesuffix(suffix) if spec["finish"] != "none" else spec["name"]
                        saved["effectiveColour"] = spec["colour"]
                    saved.update(effectiveRate=spec["rate"],effectiveFinishRate=spec["finishRate"])
                add_pane(name,zone_id,gw,zz_h,1,spec,nominal_area=None if rectangular else poly.area,
                         shape_cut=not rectangular)
                panel["zoneShapes"].append({"id":zone_id,"rings":visible_rings(poly,aperture),
                                             "colour":spec["colour"],"fluted":spec["fluted"],
                                             "texture":spec["type"]=="custom", "finish":spec.get("opticalFinish",spec["finish"]),
                                             "horizontalFlutes":spec.get("horizontalFlutes", False),
                                             **({"fabricPattern":spec["fabricPattern"]} if spec.get("fabricPattern") else {}),
                                             **({"glassAppearance":spec["glassAppearance"]} if spec.get("glassAppearance") else {})})
            for guide in guides:
                if guide["curved"]:
                    lengths = [seg["lengthMm"] for seg in guide["segments"]]
                    if lengths and guide.get("assemblyBendGroup") is not None:
                        group=assembly_bending.setdefault(guide["assemblyBendGroup"],{"panels":[],"lengths":[]})
                        group["panels"].append(name)
                        group["lengths"].extend(lengths)
                    elif lengths:
                        # Each independent arch/bent member gets its own stock
                        # consumption, minimum one full bar. Multiple pieces of
                        # that arch can share a bar if they physically fit.
                        bars = stock_bars(lengths, profile_stock, kerf)
                        bending_plan.append(dict(panel=name, zone=guide["zone"], mode=guide["mode"],
                            developedLengthMm=round(sum(lengths),3), segmentLengthsMm=lengths,
                            stockLengthMm=profile_stock, stockBars=bars,
                            ratePerBar=bending_rate, amount=None if bending_rate is None else round(bars*bending_rate,2)))
                if guide["mode"] not in ("oval","capsule"):
                    custom_connectors += basis["connectorsPerDivider"]
                for seg in guide["segments"]:
                    length = seg["lengthMm"]
                    custom_divider_segments.append(length)
                    kind = "Bent" if guide["curved"] else ("Angled" if guide["angled"] else "Straight")
                    cuts.append(dict(profile=f"{kind} divider (estimate)", length_mm=length,
                                     quantity=1, panel=f"{name} · {guide['zone']}", angle="Verify joints/template",
                                     cut_angle=None, templateRequired=True, total_length_mm=length))
            continue
        if divider:
            dividers += 1
            # Divider terminates against the inside faces of the horizontal members.
            profile("Vertical glass divider", cut(ph - 2 * rail_face), 1, name)
        panel["hasDivider"] = divider
        inside = (pw - 2 * face - (divider_face if divider else 0)) / (2 if divider else 1)
        gw = cut(inside + bite + (divider_bite if divider else bite))
        if gw <= 0:
            raise ValueError("Glass width must be positive")
        add_pane(name,"1",gw,gh,2 if divider else 1,default_glass)
        if layouts and not divider:
            default_zones, _, aperture = design_zones({"dividers":[],"glass":{}},pw,ph,face,rail_face,bite,
                                                     divider_face,divider_bite,number,name)
            panel["zoneShapes"] = [{"id":"1","rings":visible_rings(default_zones["1"],aperture),
                                    "colour":default_glass["colour"],"fluted":default_glass["fluted"],
                                    "texture":False,"finish":default_glass.get("opticalFinish",default_glass["finish"]),
                                    **({"glassAppearance":"cloud"} if cloud else {})}]
    if not geometry_only:
        profile("Top track · full width", track_span, track_count, "Opening")
    row("vertical", "Vertical profile – full stock", n * 2, "pc", vertical_rate)
    row("horizontal", "Top / bottom profile – full stock", n * horizontal_bars_per_panel, "pc", horizontal_rate)
    row("divider", "Vertical divider – full stock", dividers, "pc", divider_rate)
    row("custom_divider", "Custom divider – billed stock bars", stock_bars(custom_divider_segments, profile_stock, kerf), "pc", divider_rate)
    for group in assembly_bending.values():
        lengths=group["lengths"]
        bars=stock_bars(lengths, profile_stock, kerf)
        bending_plan.append(dict(panel=" + ".join(group["panels"]),zone="Full opening",mode="path",
            developedLengthMm=round(sum(lengths),3),segmentLengthsMm=lengths,
            stockLengthMm=profile_stock,stockBars=bars,ratePerBar=bending_rate,
            amount=None if bending_rate is None else round(bars*bending_rate,2)))
    bending_bars = sum(entry["stockBars"] for entry in bending_plan)
    if bending_bars and not historical_bending:
        row("bending", "Bending service – full profile stock lengths", bending_bars, "bar", bending_rate)
        rows[-1]["stockLengthMm"] = profile_stock
        rows[-1]["bendingPlan"] = bending_plan
    row("gi", "Heavy-duty GI corner connector", n * basis["cornersPerPanel"], "pc", corner_rate)
    row("divider_connector", "Divider connector", dividers * basis["connectorsPerDivider"] + custom_connectors, "pc", divider_connector_rate)
    row("sliding_kit", f"Sliding hardware kit {key}", 1, "set", kit_rate)
    if geometry_only:
        missing.append("track_stock_unverified")
    else:
        row("track", "Top track – full stock", sum(ft for ft, _ in track_plan), "ft", track_rate)
        lengths = {ft for ft, _ in track_plan}
        rows[-1].update(
            stockCount=len(track_plan),
            stockLengthFt=next(iter(lengths)) if len(lengths) == 1 else None,
            stockPlan=[{"stockLengthFt": ft, "trackCuts": cuts} for ft, cuts in track_plan],
        )
    if not (layouts or assembly_paths):
        row("glass", str(glass_label) + " – rate per billed sq ft", glass_area, "sqft", glass_rate)
        if treatment_rate:
            row("glass_finish", treatment_labels[treatment], glass_area, "sqft", treatment_rate)
    else:
        for i,(key_spec, bill) in enumerate(glass_groups.items(),1):
            glass_name, material_rate, coat, coat_rate, special_work, special_rate = key_spec
            row(f"glass_zone_{i}", glass_name + " – billed stock", bill, "sqft", material_rate)
            if coat_rate:
                row(f"glass_finish_zone_{i}", treatment_labels[coat] + " – " + glass_name, bill, "sqft", coat_rate)
            if special_work:
                row(f"glass_special_zone_{i}", special_work + " – " + glass_name, bill, "sqft", special_rate)
    for i,item in enumerate(extra_work,1):
        pack = item.get("billing") == "package"
        row(f"extra_work_{i}", item["name"], 1, "package" if pack else "set", item["amount"])
        if pack:
            rows[-1]["chargeBasis"] = "package"
    row("labour", "Making – stock glass area", glass_area, "sqft", labour)
    if not cfg.get("partitionSupplyOnly"):
        row("installation", "Installation", 1, "set", install)
    package_cost = round(sum(r["amount"] for r in rows if r.get("chargeBasis") == "package"), 2)
    opening_cost = round(sum(r["amount"] or 0 for r in rows if r.get("chargeBasis") != "package"), 2)
    total_cost = round(opening_cost * qty + package_cost, 2)
    unit_cost = round(total_cost / qty, 2)
    for r in rows:
        r["totalAmount"] = (None if r["amount"] is None else
                            round(r["amount"] * (1 if r.get("chargeBasis") == "package" else qty), 2))
    area = w * h / SQMM_PER_SQFT
    sale_unit = "opening" if cfg.get("saleUnit") == "opening" else "sqft"
    billing = qty * (1 if sale_unit == "opening" else area)
    manual = cfg.get("manualRatePerUnit")
    rate = None
    if geometry_only:
        selling = 0
    elif manual not in (None, ""):
        base_rate = number(manual, "selling rate")
        selling = round(base_rate * billing + package_cost, 2)
        rate = round(selling / billing, 6) if package_cost else base_rate
    elif not missing and markup:
        opening_sell = round(opening_cost * (1 + markup / 100), 2)
        package_sell = round(package_cost * (1 + markup / 100), 2)
        selling = round(opening_sell * qty + package_sell, 2)
        rate = round(selling / billing, 6)
    else:
        selling = 0
    snapshot = dict(profileFaceMm=face, profileDepthMm=depth, horizontalFaceMm=rail_face, horizontalCollarMm=collar,
                    dividerFaceMm=divider_face, glassBiteMm=bite, dividerBiteMm=divider_bite,
                    overlapMm=overlap, movementGapMm=movement, topTrackMm=header, hardwareAllowanceMm=allowance,
                    slidingBottomGapMm=moving_gap, fixedBottomGapMm=fixed_gap, cutStepMm=step,
                    profileStockMm=profile_stock, trackStockFt=track_stocks, glassHeightStockMm=glass_heights,
                    glassWidthStockMm=glass_widths, verticalRate=vertical_rate, horizontalRate=horizontal_rate,
                    dividerRate=divider_rate, bendingRate=bending_rate, trackRatePerFt=track_rate, cornerRate=corner_rate,
                    dividerConnectorRate=divider_connector_rate, kitRate=kit_rate, labourPerSqft=labour,
                    installationPerSet=install, markupPercent=markup, trackSpanMm=track_span,
                    laneDepthMm=depth_per_lane, dividerStockKerfMm=kerf, **masses)
    snapshot["readyNanoRate" if treatment == "ready_nano" else "glassRate"] = glass_rate
    if treatment in treatment_rates:
        snapshot["glassFinishRate"] = treatment_rate
    distinct = list(dict.fromkeys(pane["name"] for pane in panes))
    if (layouts or assembly_paths) and len(distinct) != 1:
        glass_label = "Mixed glass · " + " / ".join(distinct)
    elif (layouts or assembly_paths) and distinct:
        glass_label = distinct[0]
    # Installed weight uses cut lengths and cut glass area, not purchase slabs/bars.
    density = masses["glassDensityKgM3"]
    glass_kg = sum(g["qty"] * g["cutAreaMm2"] * g["thicknessMm"] for g in panes) * density / 1e9
    alu_kg = (sum(2 * p["heightMm"] * masses["verticalStockKg"]
                  + 2 * p["widthMm"] * masses["horizontalStockKg"]
                  + (cut(p["heightMm"] - 2 * rail_face) * masses["dividerStockKg"] if p["hasDivider"] else 0)
                  for p in panels) / profile_stock
              + sum(custom_divider_segments) * masses["dividerStockKg"] / profile_stock
              + (0 if geometry_only else track_span / MM_PER_FT * track_count * masses["trackKgPerFt"]))
    hardware_kg = n * basis["cornersPerPanel"] * masses["cornerConnectorKg"] + masses["hardwareKgPerSet"]
    unit_weight = dict(aluminiumKg=round(alu_kg, 4), glassKg=round(glass_kg, 4),
                       hardwareKg=round(hardware_kg, 4),
                       totalKg=None if geometry_only else round(alu_kg + glass_kg + hardware_kg, 4),
                       estimatedGeometry=True)
    support, fixing_note = partition_fixing_requirements(key, alu_kg + glass_kg + hardware_kg)
    outdated_dimensions = check_member_anchors(marked_dimensions,panels,w,h,key)
    return dict(partitionConfig=key, partitionSetup=snapshot, shape="straight", operation="sliding",
                frameKind="profile", doorSide=cfg.get("doorSide") or "right", handle=bool(cfg.get("handle", True)),
                widthMm=w, heightMm=h, qty=qty, panelWidthMm=pw, nominalPanelWidthMm=raw_w,
                panels=panels, footprint=dict(kind="straight", frontMm=w),
                colour=finish, glassLabel=glass_label, glassThicknessMm=thickness,
                glassColour=colour, **({"glassAppearance":"cloud","glassOpticalFinish":default_glass["opticalFinish"]} if cloud else {}), glassStockAreaSqft=round(glass_area, 5),
                areaSqft=round(area, 5), glassCuts=panes, cuts=cuts, items=rows, missingRates=missing,
                unitCost=unit_cost, costTotal=total_cost, packageCost=package_cost, costComplete=not missing,
                saleUnit=sale_unit, billableQty=round(billing, 6), sellingPerUnit=rate, sellingTotal=selling,
                trackCount=track_count, fixingDepthMm=fixing_depth, fixingPlyMm=support,
                fixingNote=fixing_note, fixingNoteVersion=2, customLayout=bool(layouts or assembly_paths), customLayoutChecks=custom_hold, bendingStockPlan=bending_plan, bendingStockBars=bending_bars,
                markedDimensions=marked_dimensions, outdatedMemberDimensions=outdated_dimensions, extraWork=extra_work,
                partitionDesignSnapshot={"panels":frozen_layouts,"extraWork":extra_work,**gallery_meta,
                                         **({"assemblyPaths":assembly_paths} if assembly_paths else {}),
                                         **({"dimensions":marked_dimensions} if marked_dimensions else {})}, glassKg=round(glass_kg, 3), windowUnitWeight=unit_weight,
                profitTotal=round(selling-total_cost,2) if rate is not None and not missing else None,
                costPerSqft=round(total_cost / (area * qty), 2), sellingPerSqft=round(selling / (area * qty), 2) if rate is not None else None)


def partition_svg(q, *, rose_gloss=True):
    """Legacy shower CAD style, with the calculated 16×45 telescopic leaves."""
    from WEOS.factory.partition_infill import texture_strokes
    from WEOS.factory.partition_dimensions import svg_dimensions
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
    out = [f'<title>Glass partition {escape(q["partitionConfig"])} · {w:g} × {h:g} mm</title>',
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

    stops = {pos[2]: pos[3] for pos in positions if not pos[0]}
    delta = {pos[2]: (stops[min(stops,key=lambda i:abs(i-pos[2]))]-pos[3]) / s
             for pos in positions if pos[0]}
    fittings = []
    for moving, bank, i, x, y, pw, yy, lead, p, toward_left, lift_mm in sorted(positions):
        xx, ph = x+pw, yy-y
        tf, rf = face*s, b["horizontalFaceMm"]*s
        sa, sb = y+collar, yy-collar
        gx, gr, gt, gb = x+tf, xx-tf, y+rf, yy-rf
        m = min(tf, rf-collar)
        fill = "#e9f5fb" if moving else "#f3f8fb"
        base_glass_colour=escape(str(q.get("glassColour","clear")))
        base_glass_style="cloud" if q.get("glassAppearance")=="cloud" else "fluted" if "fluted" in str(q.get("glassLabel","")).lower() else "plain"
        base_glass_finish=q.get("glassOpticalFinish") or ("extra_clear" if "extra clear" in str(q.get("glassLabel","")).lower() else "none")
        if base_glass_style=="cloud":
            fill={"clear":"#d4e9ec","grey":"#aebcc8","brown":"#c9aa91"}.get(base_glass_colour,fill)
        motion = f' data-motion-part="p{i}"' if moving else ''
        motion += f' data-motion-leaf="p{i} {(x-x0)/s:.4f} {(xx-x0)/s:.4f} {delta.get(i,0):.4f} {bank:d}"'
        out.append(f'<g{motion} aria-label="{escape(p["label"])}" data-partition-panel="{i+1}"'
                   f' data-draft-panel="{x:.6f} {yy:.6f} {s:.8f} {(ph-2*rf)/(p["heightMm"]-2*b["horizontalFaceMm"]):.8f} {b["horizontalFaceMm"]:g}" data-role="{p["role"]}" data-overlap-step-mm="{lift_mm:g}" data-floor-gap-mm="{p["bottomGapMm"]:g}">'
                   f'<rect x="{x:.2f}" y="{sa:.2f}" width="{pw:.2f}" height="{sb-sa:.2f}" data-profile-coat="1" fill="#f2f2f3" stroke="{stroke}" stroke-width="{sw}"/>'
                   f'<rect x="{gx:.2f}" y="{gt:.2f}" width="{gr-gx:.2f}" height="{gb-gt:.2f}" fill="{fill}" stroke="{stroke}" stroke-width=".65" data-glass-zone="{i+1}-1" data-glass-colour="{base_glass_colour}" data-glass-style="{base_glass_style}" data-glass-finish="{base_glass_finish}"/>')
        if collar:
            for cy in (y,sb):
                out.append(f'<rect x="{gx:.2f}" y="{cy:.2f}" width="{gr-gx:.2f}" height="{collar:.2f}"'
                           ' fill="#ececef" stroke="#111" stroke-width=".58" data-collar-angle="90"/>')
        for a,bx,d,e in ((x,sa,x+m,sa+m),(xx,sa,xx-m,sa+m),(x,sb,x+m,sb-m),(xx,sb,xx-m,sb-m)):
            out.append(f'<path d="M{a:.2f},{bx:.2f}L{d:.2f},{e:.2f}"'
                       ' fill="none" stroke="#111" stroke-width=".65" data-miter="45"/>')
        r_mm = b["horizontalFaceMm"]
        ys = (gb-gt)/(p["heightMm"]-2*r_mm)
        def path_mm(points, close=False):
            return "M" + " L".join(f"{x+pt[0]*s:.2f},{gt+(pt[1]-r_mm)*ys:.2f}" for pt in points) + (" Z" if close else "")
        for z in p.get("zoneShapes",[]):
            palette = {"clear":"#ecf6fc", "grey":"#aebcc8", "brown":"#c9aa91", "black":"#86929d", "blue":"#9bb8ce", "green":"#a9c5b2", "bronze":"#c2a287", "white":"#e2e4e1", "frosted":"#d7e0e4"}
            for rings in z["rings"]:
                d = " ".join(path_mm(ring,True) for ring in rings)
                colour = palette.get(z["colour"], palette["clear"])
                if z["colour"] == "clear":
                    colour = "#d7e0e4" if z["finish"] in ("frosting", "nr") else ("#d4e9ec" if z["texture"] else colour)
                glass_style="cloud" if z.get("glassAppearance")=="cloud" else "fluted" if z["fluted"] else "custom" if z["texture"] else "frosted" if z["finish"] in ("frosting","nr") else "plain"
                fabric_attr=(f' data-fabric-glass="1" data-fabric-pattern="{escape(z["fabricPattern"])}"' if z.get("fabricPattern") else "")
                out.append(f'<path d="{d}" fill="{colour}" fill-rule="evenodd" data-glass-zone="{i+1}-{z["id"]}"'
                           f' data-glass-colour="{escape(z["colour"])}" data-glass-style="{glass_style}" data-glass-finish="{escape(z["finish"])}"{fabric_attr}/>')
                if z["fluted"] or z["texture"]:
                    hatch = " ".join(path_mm(seg) for seg in texture_strokes(rings,fluted=z["fluted"],horizontal=z.get("horizontalFlutes",False)))
                    if hatch:
                        out.append(f'<path d="{hatch}" fill="none" stroke="#87a0ae" stroke-opacity=".52" stroke-width=".36"'
                                   ' pointer-events="none" data-zone-texture="1"/>')
        for guide in p.get("customDividers",[]):
            for seg in guide["segments"]:
                d = path_mm(seg["path"])
                stroke_w = max(.65,b["dividerFaceMm"]*s)
                out.append(f'<path d="{d}" fill="none" stroke="#111" stroke-width="{stroke_w+.48:.2f}"'
                           ' stroke-linejoin="round" data-custom-divider="1"/>'
                           f'<path d="{d}" fill="none" stroke="#ececef" stroke-width="{stroke_w:.2f}"'
                           ' stroke-linejoin="round" data-divider-metal="1"/>')
        if p["hasDivider"]:
            d = b["dividerFaceMm"]*s
            out.append(f'<rect x="{x+(pw-d)/2:.2f}" y="{gt:.2f}" width="{d:.2f}" height="{gb-gt:.2f}" data-profile-coat="1" fill="#f2f2f3" stroke="#111" stroke-width=".65"/>')
        if moving:
            fittings.append(f'<g data-motion-part="p{i}" data-top-hardware="1" aria-label="Two top rollers connected to the track">')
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
        motion = f' data-motion-part="p{i}"' if moving else ""
        out.append(f'<rect{motion} x="{x:.2f}" y="{tick:.2f}" width="{pw:.2f}" height="2.25"'
                   f' stroke="#405260" stroke-width=".5" fill="{"#dbeefb" if moving else "#f3f8fb"}"/>')
    plan_end = plan_y+9+(q["trackCount"]-1)*4
    depth_x = x0+tw+9
    out.append(f'<path d="M{depth_x-2:.2f},{plan_y+9:.2f}h4 m-2,0 V{plan_end:.2f} m-2,0 h4"'
               ' fill="none" stroke="#334155" stroke-width=".65" data-fixing-depth-dimension="1"/>')
    out.append(f'<text x="{x0:.2f}" y="{plan_y+42:.2f}" fill="#334155" font-size="8">'
               f'Panel width: {q["panelWidthMm"]:g} mm each</text>')
    marks, view = svg_dimensions(q, positions, x0, y1, s, overall_w, overall_h)
    xview,yview,view_w,view_h = view
    root = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{xview:.2f} {yview:.2f} {view_w:.2f} {view_h:.2f}"'
            f' width="{view_w:.2f}" height="{view_h:.2f}" data-model-system="shower" font-family="sans-serif"'
            f' data-draft-frame="{x0:g} {y1:g} {s:.8f}" data-sliding-demo="telescopic {x0:g} {s:.8f} 0 {w:g} {y1:g}"'
            f' data-weos-dimension-style="cad-arrows-v1" data-elevation-box="{xview:.2f} {yview:.2f} {view_w:.2f} {view_h:.2f}">')
    from WEOS.factory.powder_finishes import gloss_rose_gold, is_rose_gold, slim_shower_linework
    svg = slim_shower_linework(root+"".join(out)+"</g>"+marks+"</svg>")
    return gloss_rose_gold(svg) if rose_gloss and is_rose_gold(q.get("colour")) else svg
