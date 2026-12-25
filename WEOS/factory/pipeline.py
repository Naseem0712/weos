"""Factory calculate pipeline — orchestrates engines → JobResult.

DXF export is NOT part of the default calculate path.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Sequence

from WEOS.factory.bom_engine import compute_bom
from WEOS.factory.brush_engine import compute_brush
from WEOS.factory.cut_list_engine import compute_cut_list
from WEOS.factory.formula import build_context
from WEOS.factory.geometry_engine import build_drawing, compute_two_track_layout, dim_style_from_profile
from WEOS.factory.glass_engine import compute_glass
from WEOS.factory.hardware_engine import compute_hardware
from WEOS.factory.job_types import JobResult
from WEOS.factory.materials_engine import compute_materials
from WEOS.factory.product_loader import (
    apply_customer_options,
    apply_geometry_overrides,
    geometry_as_engine_dict,
    load_product,
)
from WEOS.factory.quotation_engine import compute_quotation
from WEOS.factory.track_rail_engine import compute_track_rail, separate_track_rail_applies
from WEOS.factory.weight_engine import compute_weight

VISUAL_SLIDING_MM = 35.0
VISUAL_CASEMENT_MM = 50.0


def _visual_profile_mm(sys_kind: str | None, width: float, height: float) -> float:
    """Print-only profile thickness so large openings still show double-line joints."""
    sk = str(sys_kind or "sliding").strip().lower()
    casementish = sk in (
        "casement",
        "openable",
        "opening",
        "bifold",
        "fold",
        "fold_sliding",
        "fold_and_sliding",
        "ventilator",
        "bathroom_ventilator",
    )
    base = VISUAL_CASEMENT_MM if casementish else VISUAL_SLIDING_MM
    minor = max(min(float(width or 1), float(height or 1)), 1.0)
    visual = max(base, minor * 0.018)
    return min(visual, minor * 0.08)


def _visual_geom(geom: Mapping[str, Any], sys_kind: str | None, width: float, height: float) -> tuple[dict[str, Any], float]:
    v = _visual_profile_mm(sys_kind, width, height)
    g = dict(geom)
    tw = float(g.get("trackWidth") or 0) or v
    fw = float(g.get("frameWidth") or 0) or v
    ref = min(tw, fw) if min(tw, fw) > 0 else v
    if v > ref + 0.4:
        scale = v / ref
        g["trackWidth"] = tw * scale
        g["frameWidth"] = fw * scale
        if g.get("interlockWidth"):
            try:
                g["interlockWidth"] = float(g["interlockWidth"]) * scale
            except (TypeError, ValueError):
                pass
    return g, v


# Hardware parts that belong to an operable leaf (never to a fixed lite).
_LEAF_HARDWARE_WORDS = (
    "handle", "hinge", "friction", "stay", "lock", "keeper", "espag", "roller", "wheel",
    "interlock", "striker", "multipoint", "multi-point", "restrictor", "cleat (shutter)",
    "setting block",
)


def _is_leaf_hardware(part_name: str) -> bool:
    low = str(part_name or "").lower()
    return any(w in low for w in _LEAF_HARDWARE_WORDS)


def casement_hardware_for_operable(
    rules,
    ctx: Mapping[str, float],
    *,
    geom: Mapping[str, Any],
    width: float,
    height: float,
    extras: Mapping[str, Any],
    operable_count: int,
    all_hardware,
):
    """Scale casement hardware by OPERABLE leaves.

    * ``operable_count == 0`` (all panels fixed) → no hardware at all.
    * Otherwise leaf parts (handle / hinge / friction stay / lock / espag / roller /
      shutter cleats / setting blocks) are re-evaluated with
      ``shutterCount = operable_count``; frame consumables keep their value.
    """
    if int(operable_count) <= 0:
        return []
    total = int(float(geom.get("shutterCount") or 0) or 0)
    if total <= 0 or int(operable_count) >= total:
        return list(all_hardware)
    geom_op = dict(geom)
    geom_op["shutterCount"] = float(operable_count)
    ctx_op = build_context(width, height, geom_op, extras=extras)
    op_items = compute_hardware(rules, ctx_op)
    out = []
    for base, op in zip(all_hardware, op_items):
        out.append(op if _is_leaf_hardware(base.description) else base)
    return out


def _operable_section_depths(product, system, section_series, section_sizes,
                             casement_layout, casement_panels, handle_overrides, count):
    """Preview depth follows the actual section setup, never the visible stile face."""
    from math import isfinite
    from WEOS.factory.layout_options import normalize_casement_bands, casement_panel_subdivision

    def depth(row):
        try:
            n = float(row.get("hMm") or row.get("sectionDepthMm") or row.get("depthMm") or 0)
        except (AttributeError, TypeError, ValueError):
            return 0
        return n if isfinite(n) and n > 0 else 0

    if system not in {"bifold", "casement", "openable", "opening"}:
        return {}
    source = product
    if section_series and section_series not in {product.get("sectionSeries"), product.get("id")}:
        try:
            source = load_product(str(section_series))
        except FileNotFoundError:
            return {}
    setup = source.get("setup") or {}
    cm = setup.get("casement") or {}
    if system == "bifold":
        # Registered folding leaf section uses the same saved setup editor.
        # Do not infer depth from the unrelated casement profile or leafStile.
        d = depth({"hMm": (section_sizes or {}).get("leafDepthMm")})
        if str(setup.get("type") or "").lower() in {"fold", "bifold", "fold_sliding"}:
            d = d or depth(cm.get("shutter"))
        return {i: d for i in range(count)} if d else {}
    doors = cm.get("doors") or {}
    if not doors:
        return {}
    default = (casement_layout or {}).get("doorSize") or doors.get("active") or "slim"
    def picked(key):
        if cm.get("kind") == "stile":
            return doors.get("hingeSide") or doors.get("allSides")
        if cm.get("kind") == "slim_profile":
            return doors.get("allSides") or doors.get("vertical") or doors.get(key)
        return doors.get(key) or doors.get("allSides")
    bands = normalize_casement_bands(casement_layout, casement_panels, handle_overrides, glass_count=count)
    dims = []
    for band in bands:
        for panel in band.get("panels") or ():
            d = depth(picked(panel.get("doorSize") or default))
            dims.extend([d] * (2 if casement_panel_subdivision(panel) else 1))
    return {i: d for i, d in enumerate(dims) if d}


def generate_job(
    width: float,
    height: float,
    product_id: str | Path | None = "29mm_sliding",
    overrides: Mapping[str, Any] | None = None,
    *,
    glass: str | None = None,
    colour: str | None = None,
    handle: str | None = None,
    partitions: Any = None,
    mesh: bool = False,
    track_count: float | None = None,
    section_series: str | None = None,
    glass_count: int | None = None,
    mesh_count: int | None = None,
    opening: str | None = None,
    opening_side: str | None = None,
    opening_explicit: bool = False,
    fixed_shutters: Any = None,
    system: str | None = None,
    fold_left: int | None = None,
    fold_right: int | None = None,
    section_sizes: Mapping[str, Any] | None = None,
    handle_finish: str | None = None,
    handle_style: str | None = None,
    handle_level: float | None = None,
    handle_overrides: Mapping[Any, Any] | None = None,
    grid: Mapping[str, Any] | None = None,
    sash_overlap_mm: float | None = None,
    mullion_gap_mm: float | None = None,
    frame_material: str | None = None,
    casement_layout: Mapping[str, Any] | None = None,
    casement_panels: Sequence[Mapping[str, Any]] | None = None,
    hinges_per_door: int | None = None,
    public_quote: bool = False,
    drawing_only: bool = False,
) -> JobResult:
    from WEOS.factory.layout_options import resolve_mesh_track, resolve_shutter_config

    product = load_product(product_id)
    from WEOS.factory.glass_compatibility import line_glass_issue
    issue = line_glass_issue({"sectionSeries": section_series, "product": str(product_id), "glass": glass}, product)
    if issue:
        raise ValueError(issue)
    product = apply_customer_options(product, glass=glass, colour=colour, handle=handle, section_series=section_series)
    product = apply_geometry_overrides(product, overrides)

    # Strip non-engineering meta from glass before engine (options catalogue)
    glass_rules = {k: v for k, v in (product.get("glass") or {}).items() if not str(k).startswith("_") and k != "options"}

    geom = dict(product["geometry"])
    if product.get("minimulRules"):
        geom["equalLappedSashes"] = True
    series_doc = None
    if section_series:
        try:
            from WEOS.factory.section_catalogue import get_series

            series_doc = get_series(str(section_series))
        except Exception:
            series_doc = None
    m_in = 0
    try:
        if mesh_count is not None:
            m_in = int(mesh_count)
    except (TypeError, ValueError):
        m_in = 0
    mesh_flag = bool(mesh) or m_in > 0
    mesh_res = resolve_mesh_track(
        mesh=mesh_flag,
        track_count=track_count if track_count is not None else float(geom.get("trackCount") or 2),
        series=series_doc,
    )
    geom["trackCount"] = mesh_res["trackCount"]

    sys_kind = str(system or "sliding").strip().lower()
    is_bifold = sys_kind in ("bifold", "fold", "fold_sliding", "fold_and_sliding")
    is_grid = sys_kind == "grid"
    is_casement = sys_kind in ("casement", "openable", "opening")

    # Casement: derive frame / door / mullion faces from Series Setup when the
    # caller did not pass explicit sectionSizes (slim|big mullion face = overall
    # including 20 mm wings; geometry body = face − 40).
    if is_casement:
        try:
            from WEOS.factory.product_setup import derive_section_sizes, normalize_setup

            setup_blob = product.get("setup") if isinstance(product.get("setup"), Mapping) else None
            if setup_blob:
                norm = normalize_setup(setup_blob) if setup_blob.get("type") or setup_blob.get("casement") else setup_blob
                derived = derive_section_sizes(norm)
                # Honour per-design slim/big mullion override from casement_layout.
                cm = norm.get("casement") if isinstance(norm.get("casement"), Mapping) else {}
                mull = cm.get("mullions") if isinstance(cm.get("mullions"), Mapping) else {}
                pick = None
                if isinstance(casement_layout, Mapping):
                    pick = casement_layout.get("mullionSize") or casement_layout.get("mullion")
                if pick and isinstance(mull.get(str(pick)), Mapping):
                    sec = mull.get(str(pick)) or {}
                    try:
                        face = float(
                            sec.get("wMm")
                            or sec.get("widthMm")
                            or sec.get("faceMm")
                            or 0
                        )
                    except (TypeError, ValueError):
                        face = 0.0
                    if face > 0:
                        derived = dict(derived)
                        derived["mullion"] = face
                if derived:
                    merged = dict(derived)
                    if section_sizes:
                        merged.update({k: v for k, v in section_sizes.items() if v not in (None, "")})
                    section_sizes = merged
                if mullion_gap_mm is None and section_sizes and section_sizes.get("mullion"):
                    mullion_gap_mm = float(section_sizes["mullion"])
                if sash_overlap_mm is None:
                    sash_overlap_mm = 20.0
        except Exception:
            pass

    if is_grid:
        shutter_cfg = {"glassCount": 1, "meshCount": 0, "opening": "center", "fixedShutters": []}
    elif is_bifold:
        fl = int(fold_left) if fold_left is not None else 2
        fr = int(fold_right) if fold_right is not None else 1
        total_leaves = max(fl + fr, 1)
        shutter_cfg = {
            "glassCount": total_leaves,
            "meshCount": 0,
            "opening": "center",
            "fixedShutters": [],
        }
    else:
        shutter_cfg = resolve_shutter_config(
            glass_count=glass_count,
            mesh_count=mesh_count,
            mesh=bool(mesh_res.get("mesh")) or mesh_flag,
            track_count=float(mesh_res["trackCount"]),
            fixed_shutters=fixed_shutters,
            opening=opening,
            opening_explicit=bool(opening_explicit),
            opening_side=opening_side,
            default_glass=int(float(geom.get("shutterCount") or 2)),
        )

    if not (is_casement or is_bifold or is_grid):
        from WEOS.factory.sliding_size_rules import size_issue
        from WEOS.factory.layout_options import external_fixed_modules
        main=external_fixed_modules(width,height,partitions)["main"] if partitions else {"widthMm":width,"heightMm":height}
        error=size_issue(section_series or product.get("sectionSeries") or str(product_id),
                         main["widthMm"],main["heightMm"],shutter_cfg["glassCount"])
        if error:
            raise ValueError(error)
    selected_sliding_setup = None
    if (sys_kind == "sliding" and float(mesh_res["trackCount"]) == 3
            and shutter_cfg["glassCount"] == 3 and not shutter_cfg["meshCount"]
            and set(shutter_cfg["fixedShutters"]) in ({0}, {2})):
        from WEOS.factory.design_cost import resolve_costing_setup
        from WEOS.factory.geometry_engine import supports_three_track_fixed_stack
        selected_sliding_setup = resolve_costing_setup(
            {"sectionSeries": section_series, "trackCount": mesh_res["trackCount"]}, product=product
        )
        geom["threeTrackFixedStack"] = supports_three_track_fixed_stack(selected_sliding_setup)

    mixed_workshop = None
    if is_casement and isinstance(casement_layout, Mapping):
        from WEOS.factory.mixed_casement_slider import has_sliding_bay
        if has_sliding_bay(casement_layout):
            from WEOS.factory.c50_workshop import RULE_FILES, _rules, build_casement_workshop_plan
            from WEOS.factory.layout_options import external_fixed_modules
            mixed_series = section_series or product.get("sectionSeries") or str(product_id)
            if mixed_series in RULE_FILES:
                host = external_fixed_modules(width, height, partitions)["main"]
                mixed_workshop = build_casement_workshop_plan({
                    "product": str(product_id), "sectionSeries": mixed_series, "system": "casement",
                    "width": host["widthMm"], "height": host["heightMm"],
                    "glass": glass, "casementLayout": casement_layout,
                }, mixed_host=True)
                if (mixed_workshop or {}).get("slidingBays"):
                    rules = _rules(mixed_series)
                    geom["trackWidth"] = float(rules["frame"]["faceMm"])
                    sash_overlap_mm = float(rules["leaf"]["additionPerEdgeMm"])
                    geom["overlap"] = min(float(geom.get("overlap") or 0), geom["trackWidth"] - 0.1)
                    section_sizes = {**(section_sizes or {}), "workshopMullionFace":float(rules["mullion"]["faceMm"])}

    fixed_faces: dict[str, dict[str, float]] = {}
    if partitions:
        from WEOS.factory.layout_options import normalize_partitions
        from WEOS.factory.product_setup import derive_section_sizes, normalize_setup

        for part in normalize_partitions(partitions):
            fixed_series_id = part.get("profileSeries")
            if not fixed_series_id or fixed_series_id in fixed_faces:
                continue
            fixed_faces[fixed_series_id] = {}
            try:
                from WEOS.factory.c50_workshop import RULE_FILES, _rules
                if fixed_series_id in RULE_FILES:
                    face = float(_rules(fixed_series_id)["frame"]["faceMm"])
                    fixed_faces[fixed_series_id] = dict.fromkeys(
                        ("leftJamb", "rightJamb", "topRail", "bottomRail"), face)
                    continue
                fixed_product = load_product(fixed_series_id)
                fixed_setup = fixed_product.get("setup")
                if isinstance(fixed_setup, Mapping):
                    fixed_faces[fixed_series_id] = derive_section_sizes(normalize_setup(fixed_setup))
            except (KeyError, ValueError, FileNotFoundError):
                # Show a schematic bay. Costing will report the missing series.
                pass

    layout = compute_two_track_layout(
        width,
        height,
        geom,
        partitions=partitions,
        mesh=bool(mesh_res.get("mesh")) and not is_bifold,
        track_count=float(mesh_res["trackCount"]),
        glass_count=shutter_cfg["glassCount"],
        mesh_count=shutter_cfg["meshCount"],
        opening=shutter_cfg["opening"],
        opening_side=shutter_cfg.get("openingSide") or opening_side,
        fixed_shutters=shutter_cfg["fixedShutters"],
        system="bifold" if is_bifold else sys_kind,
        fold_left=fold_left,
        fold_right=fold_right,
        section_sizes=section_sizes,
        handle_level=handle_level,
        handle_overrides=handle_overrides,
        grid=grid,
        sash_overlap_mm=sash_overlap_mm,
        mullion_gap_mm=mullion_gap_mm,
        casement_layout=casement_layout,
        casement_panels=casement_panels,
        hinges_per_door=hinges_per_door,
        fixed_profile_faces=fixed_faces,
    )
    if is_bifold:
        # Actual-geometry sizing owns the auto count. Reuse that exact split
        # for visual rendering and downstream metadata rather than re-auto-size.
        fold_left, fold_right = layout.fold_left, layout.fold_right
        shutter_cfg["glassCount"] = layout.glass_count
    params = geometry_as_engine_dict(product)
    params["track_count"] = float(mesh_res["trackCount"])
    params["shutter_count"] = float(layout.glass_count)
    style = dim_style_from_profile(product.get("dimensioning") or {})
    visual_geom, visual_mm = _visual_geom(geom, sys_kind, width, height)
    if (mixed_workshop or {}).get("slidingBays"):
        visual_geom = dict(geom)
    if product.get("minimulRules"):
        # Keep the documented slim sightlines; the generic large-window visual
        # scaling otherwise makes this series look like a heavy sash.
        visual_geom = dict(geom)
        visual_mm = float(geom.get("trackWidth") or visual_mm)
    try:
        visual_layout = compute_two_track_layout(
            width,
            height,
            visual_geom,
            partitions=partitions,
            mesh=bool(mesh_res.get("mesh")) and not is_bifold,
            track_count=float(mesh_res["trackCount"]),
            glass_count=shutter_cfg["glassCount"],
            mesh_count=shutter_cfg["meshCount"],
            opening=shutter_cfg["opening"],
            opening_side=shutter_cfg.get("openingSide") or opening_side,
            fixed_shutters=shutter_cfg["fixedShutters"],
            system="bifold" if is_bifold else sys_kind,
            fold_left=fold_left,
            fold_right=fold_right,
            section_sizes=section_sizes,
            handle_level=handle_level,
            handle_overrides=handle_overrides,
            grid=grid,
            sash_overlap_mm=sash_overlap_mm,
            mullion_gap_mm=mullion_gap_mm,
            casement_layout=casement_layout,
            casement_panels=casement_panels,
            hinges_per_door=hinges_per_door,
            fixed_profile_faces=fixed_faces,
        )
    except Exception:
        visual_layout = layout
        visual_mm = float(geom.get("trackWidth") or geom.get("frameWidth") or visual_mm)
    interlock_cards = None
    if product.get("minimulRules") and layout.system == "sliding":
        from WEOS.factory.minimul import drawing_interlock_cards
        interlock_cards = drawing_interlock_cards(
            product, height=layout.module_outer.height, glass_count=layout.glass_count,
            track_count=mesh_res["trackCount"], opening=layout.opening,
        )
    elif not public_quote and layout.system in ("sliding", "telescopic", "synchron"):
        from WEOS.factory.design_cost import resolve_costing_setup
        from WEOS.factory.product_setup import derive_sliding_interlock_cuts

        selected_setup = selected_sliding_setup if selected_sliding_setup is not None else resolve_costing_setup(
            {"sectionSeries": section_series, "trackCount": mesh_res["trackCount"]}, product=product
        )
        resolved = derive_sliding_interlock_cuts(
            selected_setup, width_mm=layout.module_outer.width, height_mm=layout.module_outer.height, glass_count=layout.glass_count,
            mesh_count=layout.mesh_count, opening=layout.opening, track_count=mesh_res["trackCount"],
            section_series=section_series or str(product.get("id") or ""),
        )
        interlock_cards = {
            name: next((row for row in resolved.get("lines", []) if row.get("use") == "interlock_" + name), {})
            for name in ("slim", "renf")
        }
    # Fabrication rules are independent of the renderer's generic series.
    # Do not apply these WEOS-only joint conventions to public web previews.
    joint_series = str(section_series or product.get("sectionSeries") or product.get("id") or "")
    square_sash_joinery = joint_series == "minimul" or (
        not public_quote and joint_series in {"35mm_gulf", "35mm_prestige"})
    interlock_square_joinery = not public_quote and joint_series == "29mm_premium"
    all_miter_joinery = not public_quote and joint_series == "27mm_domal"
    drawing = build_drawing(
        visual_layout,
        product_name=str(product.get("displayName", product.get("id", "opening"))),
        parameters=params,
        style=style,
        interlock_cards=interlock_cards,
        square_joinery=square_sash_joinery,
        interlock_square_joinery=interlock_square_joinery,
        all_miter_joinery=all_miter_joinery,
    )
    if (mixed_workshop or {}).get("slidingBays"):
        from WEOS.factory.mixed_bay_drawing import attach_nested_sliding_bays
        attach_nested_sliding_bays(drawing, mixed_workshop["slidingBays"], layout.module_outer, style)
    # Stash mesh/track resolution on drawing metadata for PDF/preview consumers
    meta = dict(drawing.metadata or {})
    if product.get("id") == "minimul":
        meta["schematicOnly"] = True
    meta["mesh"] = (bool(mesh_res.get("mesh")) or shutter_cfg["meshCount"] > 0) and not is_bifold
    meta["track_count"] = float(mesh_res["trackCount"])
    meta["mesh_track"] = mesh_res
    meta["glass_count"] = int(layout.glass_count)
    meta["mesh_count"] = int(layout.mesh_count)
    meta["opening"] = layout.opening
    meta["opening_side"] = shutter_cfg.get("openingSide") or opening_side or "right"
    meta["system"] = layout.system
    depth_by_leaf = _operable_section_depths(product, layout.system, section_series, section_sizes,
        casement_layout, casement_panels, handle_overrides, shutter_cfg["glassCount"])
    if depth_by_leaf:
        meta["motionSectionDepths"] = depth_by_leaf
    meta["visualProfileMm"] = round(float(visual_mm), 1)
    meta["visualSeries"] = (
        "casement50"
        if str(sys_kind or "").lower()
        in ("casement", "openable", "opening", "bifold", "fold", "fold_sliding", "fold_and_sliding", "ventilator")
        else "sliding35"
    )
    # Only the 40mm prestige recipe has been explicitly reviewed for
    # four independent tracks and the full side-stack animation.
    if str(section_series or product.get("sectionSeries") or product.get("id") or "") == "40mm_prestige":
        meta["fourTrackMotionReviewed"] = True
    from WEOS.factory.window_handle_symbol import normalize_window_handle_style

    meta["handle_style"] = normalize_window_handle_style(handle_style)
    if handle_finish:
        meta["handle_finish"] = str(handle_finish)
    elif colour and ("black" in str(colour).lower() or "dark" in str(colour).lower()):
        meta["handle_finish"] = "black"
    else:
        meta["handle_finish"] = "silver"
    drawing.metadata = meta

    # The editor needs this exact production geometry, but prices and cut lists
    # belong to independent requests. Neither can affect the drawing below.
    if drawing_only:
        return JobResult(
            profile_id=str(product.get("id", "")),
            display_name=str(product.get("displayName", "")),
            width=float(width),
            height=float(height),
            geometry_params=params,
            layout_meta=layout.meta(),
            drawing=drawing,
            profile_path=str(product.get("_path", "")),
        )

    # Glass / hardware quantities follow the actual glass shutter / leaf count
    geom["shutterCount"] = float(layout.glass_count)
    operable_count = sum(1 for sp in layout.shutters if sp.role == "glass" and sp.operable)
    fixed_count = max(int(layout.glass_count) - operable_count, 0)

    extras_ctx = {
        "operableCount": float(operable_count),
        "fixedCount": float(fixed_count),
        "meshCount": float(layout.mesh_count),
        "leftShutterWidth": layout.left_shutter_width,
        "rightShutterWidth": layout.right_shutter_width,
        "leftGlassWidth": layout.left_glass_width,
        "rightGlassWidth": layout.right_glass_width,
        "glassHeight": layout.glass_height,
        "shutterInset": layout.shutter_inset,
        "interlockLeft": layout.interlock_left,
        "interlockRight": layout.interlock_right,
        "trackCount": float(mesh_res["trackCount"]),
    }
    ctx = build_context(width, height, geom, extras=extras_ctx)

    glass_items = [] if product.get("id") == "minimul" else compute_glass(layout, glass_rules, ctx)
    hardware = compute_hardware(product.get("hardware") or [], ctx)
    if layout.system in ("casement", "openable", "opening"):
        # Casement rule: a FIXED lite carries no hardware at all (no handle, hinge,
        # friction stay, lock, espag, roller). Leaf hardware follows the number of
        # operable leaves; an all-fixed design has zero hardware.
        hardware = casement_hardware_for_operable(
            product.get("hardware") or [],
            ctx,
            geom=geom,
            width=width,
            height=height,
            extras=extras_ctx,
            operable_count=operable_count,
            all_hardware=hardware,
        )
    brush = compute_brush(product.get("brush") or {}, ctx)
    picked_series = section_series or product.get("sectionSeries") or product.get("id")
    track_rail = (compute_track_rail(product.get("trackRail") or {}, ctx)
                  if separate_track_rail_applies(picked_series, layout.system) else [])
    cut_list = compute_cut_list(product.get("cutList") or [], ctx, waste_factor=1.0)
    # Product Library materials[] — formula-driven; keeps 29mm hardware engines intact
    materials = compute_materials(product.get("materials") or [], ctx, line_qty=1.0)
    bom = compute_bom(
        cut_list=cut_list,
        glass=glass_items,
        hardware=hardware,
        brush=brush,
        track_rail=track_rail,
        extras=product.get("bomExtras"),
        ctx=ctx,
    )
    # Append library materials into BOM when present
    if materials:
        bom = list(bom) + list(materials)

    # Phase 2 — Series Setup members (wFactor/hFactor) + weight→hardware rules.
    # Empty members/rules leave legacy cut-list / #admin-rules path untouched.
    setup_pack: dict[str, Any] = {}
    try:
        from WEOS.factory.job_types import LineItem as _LI
        from WEOS.factory.product_setup import apply_setup_bom, is_sliding_lock_handle, sliding_uses_miter_joinery

        setup_blob = product.get("setup") if isinstance(product.get("setup"), Mapping) else None
        if product.get("id") == "minimul":
            setup_blob = None  # the dedicated engineering cost owns MINIMUL, not generic allowances
        glass_kg_total = sum(float(g.weight_kg or 0) * float(g.quantity or 1) for g in glass_items)
        # Count side-swing vs top-hung from layout packs (casement hardware stays).
        side_swing_n = 0.0
        top_hung_n = 0.0
        for sp in layout.shutters:
            if getattr(sp, "role", None) != "glass" or not getattr(sp, "operable", False):
                continue
            pack = str(getattr(sp, "pack", "") or "").lower()
            if pack == "top_hung":
                top_hung_n += 1.0
            else:
                side_swing_n += 1.0
        setup_pack = apply_setup_bom(
            setup_blob,
            width_mm=float(width),
            height_mm=float(height),
            ctx={
                **dict(ctx),
                "shutterCount": float(geom.get("shutterCount") or layout.glass_count or 1),
                "glassCount": float(layout.glass_count or 0),
                "meshCount": float(layout.mesh_count or 0),
                "leafCount": float(operable_count or geom.get("shutterCount") or 1),
                "sideSwingDoors": side_swing_n,
                "topHungDoors": top_hung_n,
                "system": str(layout.system or ""),
                "opening": layout.opening,
                "operableSlidingGlassCount": operable_count,
                "sectionSeries": picked_series,
            },
            glass_kg_total=glass_kg_total,
            shutter_count=float(geom.get("shutterCount") or layout.glass_count or 1),
            system_type=str(
                (setup_blob or {}).get("type")
                or layout.system
                or product.get("productType")
                or ""
            ),
            qty=1.0,
            public_quote=public_quote,
        )
        if (str((setup_blob or {}).get("type")).lower() == "sliding"
                and sliding_uses_miter_joinery((setup_blob or {}).get("sliding") or {})
                and setup_pack.get("hardwarePackLines")):
            hardware = [item for item in hardware if not is_sliding_lock_handle(item.description)]
            bom = [item for item in bom if not (
                item.category == "hardware" and is_sliding_lock_handle(item.description))]
        for m in setup_pack.get("members") or []:
            bom.append(
                _LI(
                    category="profile",
                    description=str(m.get("name") or "member"),
                    quantity=float(m.get("qty") or m.get("metres") or 0),
                    unit=str(m.get("unit") or "RM").lower().replace("rm", "m"),
                    length_mm=float(m.get("metres") or 0) * 1000.0,
                    remarks=str(m.get("remarks") or ""),
                    unit_rate=float(m["unitRate"]) if m.get("unitRate") is not None else None,
                )
            )
        for h in setup_pack.get("hardware") or []:
            item = _LI(
                category="hardware",
                description=str(h.get("name") or "hardware"),
                quantity=float(h.get("qty") or 0),
                unit=str(h.get("unit") or "PC"),
                length_mm=0.0,
                remarks=str(h.get("remarks") or ""),
                unit_rate=float(h["unitRate"]) if h.get("unitRate") is not None else None,
            )
            hardware = list(hardware) + [item]
            bom.append(item)
    except Exception:
        setup_pack = {}

    weight = compute_weight(
        product.get("weight") or {},
        glass_items,
        ctx,
        glass_rules=glass_rules,
        hardware=hardware,
        frame_material=frame_material,
    )
    # Prefer catalogue member kg when Series Setup members carry weightKgPerM.
    try:
        extra_alu = float((setup_pack or {}).get("aluminiumKgFromMembers") or 0)
        if extra_alu > 0 and weight is not None:
            details = dict(getattr(weight, "details", None) or {})
            details["setupMembers"] = extra_alu
            weight.details = details
            # Only replace uplift/unknown frame kg when members actually contributed
            if float(getattr(weight, "aluminium_kg", 0) or 0) <= 0 or str(
                getattr(weight, "weight_source", "") or ""
            ).startswith("glass"):
                weight.aluminium_kg = extra_alu
                weight.total_kg = float(weight.glass_kg or 0) + extra_alu + float(weight.hardware_kg or 0)
                weight.weight_source = "catalogue"
    except Exception:
        pass
    quotation = compute_quotation(
        product.get("quotation") or {},
        weight=weight,
        glass=glass_items,
        hardware=hardware,
        brush=brush,
        track_rail=track_rail,
        hardware_rules=product.get("hardware") or [],
    )

    return JobResult(
        profile_id=str(product.get("id", "")),
        display_name=str(product.get("displayName", "")),
        width=float(width),
        height=float(height),
        geometry_params=params,
        layout_meta=layout.meta(),
        drawing=drawing,
        glass=glass_items,
        hardware=hardware,
        brush=brush,
        track_rail=track_rail,
        cut_list=cut_list,
        bom=bom,
        materials=materials,
        weight=weight,
        quotation=quotation,
        profile_path=str(product.get("_path", "")),
    )


# Keep old name for shims
def export_job_package(job: JobResult, out_dir: str | Path, *, basename: str | None = None, include_dxf: bool = False) -> dict[str, Path]:
    from WEOS.factory.json_export import export_json
    from WEOS.factory.svg_export import export_svg

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    base = basename or f"{job.profile_id}_{int(job.width)}x{int(job.height)}"
    paths: dict[str, Path] = {
        "svg": export_svg(job.drawing, out_dir / f"{base}.svg"),
        "json": export_json(job, out_dir / f"{base}.json"),
    }
    if include_dxf:
        from WEOS.factory.dxf_export import export_dxf

        paths["dxf"] = export_dxf(job.drawing, out_dir / f"{base}.dxf")
    return paths
