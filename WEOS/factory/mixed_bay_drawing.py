"""Place an actual sliding elevation inside each configured casement bay."""
from collections.abc import Mapping
from dataclasses import replace

from WEOS.factory.geometry import rect_polyline
from WEOS.factory.geometry_engine import build_drawing, compute_two_track_layout
from WEOS.factory.product_loader import load_product
from WEOS.factory.types import Rect


def attach_nested_sliding_bays(drawing, bays, host, style):
    """Overlay the configured child without extending its tracks into the host frame."""
    meta = drawing.metadata
    host_panels = [r for r in meta.get("shutters", ()) if r.get("pack") == "sliding"]
    used = set()
    added = []
    for bay in bays:
        cfg = bay.get("sliding") if isinstance(bay.get("sliding"), Mapping) else {}
        series = bay.get("profileSeries") or cfg.get("sectionSeries")
        connector = cfg.get("connector") or {}
        try:
            W, H = float(bay["widthMm"]), float(bay["heightMm"])
            x0, y0 = host.x0 + float(bay["xMm"]), host.y0 + float(bay["yMm"])
            from WEOS.factory.design_cost import resolve_costing_setup
            from WEOS.factory.product_setup import defined_track_options
            if not series:
                continue
            product = load_product(str(series))
            setup = resolve_costing_setup({"product": str(series), "sectionSeries": str(series)}, product=product)
            tracks = [float(t["trackCount"]) for t in defined_track_options(setup or {})]
            track = float(cfg.get("trackCount") or (tracks[0] if len(tracks) == 1 else 0))
            count = int(cfg.get("glassShutters") or 2)
            face, depth = float(connector.get("faceMm") or 0), float(connector.get("depthMm") or 0)
            # An unknown adapter remains unverified; do not guess its face.
            reserve = face if face in (12, 25, 38) and depth in (75, 100) else 0.0
            if track not in tracks or count not in (2, 3, 4) or (count == 3 and track < 3):
                continue
            child = compute_two_track_layout(W-2*reserve, H-2*reserve, product["geometry"],
                                             track_count=track, glass_count=count, opening=cfg.get("opening"))
            model = build_drawing(child, product_name=str(series), parameters={}, style=style,
                                  square_joinery=str(series) == "minimul")
        except (ArithmeticError, KeyError, TypeError, ValueError, FileNotFoundError):
            continue
        ranks = []
        for r in host_panels:
            idx = r["index"]
            if idx in used:
                continue
            distance = abs((r["x0"]+r["x1"])/2 - (x0+W/2)) + abs((r["y0"]+r["y1"])/2 - (y0+H/2))
            ranks.append((distance, idx))
        if not ranks:
            continue
        distance, idx = min(ranks)
        if distance > min(W,H)*0.3:
            continue
        used.add(idx)
        tag = f"nested_slider_{idx}_"
        drawing.polylines = [pl for pl in drawing.polylines if pl.name != f"fix_shutter_{idx}_glass"]
        drawing.segments = [sg for sg in drawing.segments if not sg.name.startswith(f"fix_shutter_{idx}_outer_")]
        dx, dy = x0+reserve, y0+reserve
        if reserve:
            drawing.add_polyline(rect_polyline(Rect(x0,y0,x0+W,y0+H), closed=True,
                                               layer="PROFILES", name=tag+"adapter_outer"))
        for pl in model.polylines:
            drawing.add_polyline(replace(pl, name=tag+pl.name,
                                         points=tuple(pt.offset(dx,dy) for pt in pl.points)))
        for sg in model.segments:
            drawing.add_segment(replace(sg, name=tag+sg.name,
                                        start=sg.start.offset(dx,dy), end=sg.end.offset(dx,dy)))
        added.append({"index":idx,"position":bay.get("position"),"series":series,"trackCount":track,
                      "x0":dx,"x1":dx+child.W,"y0":dy,"y1":dy+child.H,
                      "widthMm":child.W,"heightMm":child.H,"adapterFaceMm":reserve})
    if added:
        meta["nestedSlidingBays"] = added
