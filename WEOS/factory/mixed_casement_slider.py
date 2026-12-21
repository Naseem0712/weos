"""A sliding unit installed in a true clear bay of a casement host."""
from collections.abc import Mapping
from math import isfinite


def has_sliding_bay(layout):
    if not isinstance(layout, Mapping):
        return False
    from WEOS.factory.layout_options import casement_panel_subdivision

    for b in layout.get("bands") or ({"panels": layout.get("panels")},):
        if not isinstance(b, Mapping):
            continue
        for p in b.get("panels") or ():
            split = casement_panel_subdivision(p)
            cells = split["children"] if split else (p,)
            for cell in cells:
                role = cell.get("role") if isinstance(cell, Mapping) else cell
                if str(role or "").strip().lower() in {"sliding", "slider", "slide"}:
                    return True
    return False


def build_sliding_bay_materials(bays, line, *, colour, glass):
    from WEOS.factory import design_cost as dc
    from WEOS.factory.product_loader import load_product
    from WEOS.factory.product_setup import defined_track_options

    out = dict(cuts=[], profiles=[], hardware=[], panes=[], issues=[], modules=[], rail_cuts=[])
    for bay in bays:
        position = bay["position"]
        cfg = bay.get("sliding") if isinstance(bay.get("sliding"), Mapping) else bay
        series = str(bay.get("profileSeries") or cfg.get("sectionSeries") or "").strip()
        try:
            if not series:
                raise ValueError("Select the sliding series.")
            product = load_product(series, strict=False)
            setup = dc.resolve_costing_setup({"product": series, "sectionSeries": series}, product=product)
            if not isinstance(setup, Mapping) or setup.get("type") != "sliding":
                raise ValueError("Select a series that has sliding fabrication setup.")
            tracks = [dc._f(t["trackCount"]) for t in defined_track_options(setup)]
            track = dc._f(cfg.get("trackCount"))
            if not track and len(tracks) == 1:
                track = tracks[0]
            if track not in tracks:
                raise ValueError("Select a configured track count for this sliding bay.")
            shutters = dc._f(cfg.get("glassShutters"), 2)
            if shutters not in (2, 3, 4) or (shutters == 3 and track < 3):
                raise ValueError("Choose a supported shutter count for the selected track.")
            connector = cfg.get("connector") if isinstance(cfg.get("connector"), Mapping) else {}
            face = dc._f(connector.get("faceMm"))
            width, height = float(bay["widthMm"]), float(bay["heightMm"])
            # Reserve a continuous aluminium adapter on all four host interfaces.
            # Horizontal pieces span the clear width; vertical pieces fit between.
            if face not in (12, 25, 38) or dc._f(connector.get("depthMm")) not in (75, 100):
                raise ValueError("Select a verified aluminium rectangular adapter for this bay.")
            inner_w, inner_h = width - 2 * face, height - 2 * face
            if min(inner_w, inner_h) <= 0:
                raise ValueError("Adapter leaves insufficient room in the bay.")
            coat = connector.get("coatingPerM")
            if coat is not None and (not isfinite(float(coat)) or float(coat) < 0):
                raise ValueError("Adapter coating rate must be zero or positive.")
            tubes = []
            for side, length in (("top", width), ("bottom", width), ("left", inner_h), ("right", inner_h)):
                tube = dc._connector_cut_for_fixed({"connector": {**connector, "lengthMm": length}}, colour)
                if tube is None:
                    raise ValueError("Adapter catalogue is missing matching dimensions, stock, weight or rate.")
                cut, row = tube
                if coat is not None:
                    cut["coatingPerM"] = row["coatingPerM"] = float(coat)
                    row["coatingAmount"] = round(float(coat) * cut["lengthM"], 2)
                    row["amount"] = round(row["aluminiumAmount"] + row["coatingAmount"], 2)
                tubes.append((side, (cut, row)))
            child = dc.compute_design_cost({
                "product": series, "productId": series, "sectionSeries": series, "system": "sliding",
                "width": inner_w, "height": inner_h, "qty": 1, "colour": colour, "glass": glass,
                "glassRate": dc._line_opt(line, "glassRate"),
                "trackCount": track, "glassShutters": int(shutters), "opening": cfg.get("opening"),
            }, product=product)
            if not child.get("ok"):
                raise ValueError("; ".join(child.get("costIssues") or ()) or "Sliding cost could not be calculated.")
            for side, (cut, row) in tubes:
                out["cuts"].append({**cut,"module":position,"profileFamily":"casement"})
                out["profiles"].append({**row,"module":position,"sides":f"{position} adapter {side}"})
            out["cuts"].extend({**x,"module":position,"profileFamily":"sliding"} for x in child.get("cutSpecs") or ())
            out["profiles"].extend({**x,"module":position,"sides":f"{position} · {x.get('sides') or x.get('use') or 'slider'}"}
                                   for x in child.get("profiles") or ())
            out["hardware"].extend({**x,"module":position,"remarks":f"{position} · {x.get('remarks') or 'sliding bay'}"}
                                    for x in child.get("hardware") or ())
            out["rail_cuts"].extend({**x,"module":position} for x in child.get("separateRailCuts") or ())
            out["panes"].extend({**x,"module":position,"position":f"{position} slider {i+1}"}
                                for i,x in enumerate((child.get("glass") or {}).get("panes") or ()))
            out["modules"].append({"position":position,"series":series,"trackCount":track,
                                   "clearWidthMm":width,"clearHeightMm":height,
                                   "widthMm":inner_w,"heightMm":inner_h})
            out["issues"].extend(f"{position}: {x}" for x in child.get("costIssues") or ())
            if child.get("geometryVerified") is not True:
                out["issues"].append(f"{position}: sliding cut geometry is not verified.")
        except (ArithmeticError, KeyError, TypeError, ValueError, FileNotFoundError) as exc:
            out["issues"].append(f"{position}: {exc}")
    return out
