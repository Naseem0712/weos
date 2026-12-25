"""Editable glass zones for 16×45 partitions.

Coordinates are pane-local millimetres internally and percentages in the saved
design. Profile cuts generated here are estimating lengths; a site template is
required before issuing custom divider/shape cuts to the workshop.
"""
from __future__ import annotations

import math
from collections.abc import Mapping

from shapely.affinity import scale
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import split, substring


def design_for_partition(raw, labels, number, width=None, height=None):
    if raw is None:
        raw = {}
    if not isinstance(raw, Mapping):
        raise ValueError("Invalid panel design")
    panels = raw.get("panels") or {}
    if not isinstance(panels, Mapping) or set(panels) - set(labels):
        raise ValueError("Select a panel in the current layout")
    clean = {}
    for label, design in panels.items():
        if not isinstance(design, Mapping):
            raise ValueError(f"{label}: invalid panel design")
        dividers, glass = design.get("dividers") or [], design.get("glass") or {}
        if (not isinstance(dividers, list) or len(dividers) > 14 or not isinstance(glass, Mapping)
                or len(glass) > 30 or any(not isinstance(v, Mapping) for v in glass.values())):
            raise ValueError(f"{label}: too many dividers or invalid glass selection")
        if dividers or glass:
            clean[label] = {"dividers": dividers, "glass": glass, **({"mirrored":True} if design.get("mirrored") is True else {})}

    extras = raw.get("extraWork") or []
    if not isinstance(extras, list) or len(extras) > 20:
        raise ValueError("Add up to 20 extra work entries")
    work = []
    for item in extras:
        if not isinstance(item, Mapping):
            raise ValueError("Invalid extra work entry")
        name = str(item.get("name") or "").strip()[:90]
        if not name:
            raise ValueError("Enter a name for each extra work entry")
        billing = item.get("billing", "opening")
        if billing not in ("opening", "package"):
            raise ValueError("Choose by opening or one-time package for each extra charge")
        amount = round(number(item.get("amount"), name + " amount"), 2)
        work.append({"name": name, "amount": amount,
                     **({"billing": "package"} if billing == "package" else {})})
    assembly = raw.get("assemblyPaths") or []
    if not isinstance(assembly, list) or len(assembly) > 14:
        raise ValueError("Use up to 14 full-opening paths")
    paths = []
    for entry in assembly:
        path = draft_path(entry, number)
        if path.get("relativePoints") is not None and width is not None and height is not None:
            path["points"] = [[x*width,y*height] for x,y in path["relativePoints"]]
        paths.append(path)
    return clean, work, paths


def draft_path(entry, number):
    if not isinstance(entry, Mapping):
        raise ValueError("Invalid drawn path")
    points = entry.get("points")
    if not isinstance(points, list) or not 2 <= len(points) <= 120:
        raise ValueError("A drawn member needs 2–120 points")
    if any(not isinstance(pt, list) or len(pt) != 2 for pt in points):
        raise ValueError("Each point needs X and Y offsets in mm")
    clean = [[number(pt[0], "X offset", -30000, 30000),
              number(pt[1], "Y offset", -30000, 30000)] for pt in points]
    line = LineString(clean)
    if not line.is_simple or line.length <= 0:
        raise ValueError("Draw a path without crossing itself")
    pieces = number(entry.get("pieces", 1), "stock pieces", 1, 12)
    if pieces != int(pieces):
        raise ValueError("Stock pieces must be a whole number")
    result = {"mode":"path", "points":clean, "pieces":int(pieces),
              **({"cadKind":"mirrorArch"} if entry.get("cadKind") == "mirrorArch" and len(clean) == 63 else {})}
    if entry.get("insideFirst") is True:
        result["insideFirst"] = True
    relative = entry.get("relativePoints")
    if relative is not None:
        if (not isinstance(relative,list) or len(relative)!=len(clean)
                or any(not isinstance(pt,list) or len(pt)!=2 for pt in relative)):
            raise ValueError("Invalid proportional path.")
        result["relativePoints"] = [[number(x,"relative X",0,1),number(y,"relative Y",0,1)] for x,y in relative]
    return result


def _apply_draft_path(zones, guides, entry, pw, ph, opening, face, gap, number, *, assembly=False):
    data = draft_path(entry, number)
    line = LineString([(x, ph-y) for x, y in data["points"]])
    # Extend only near a sash edge, to include the glazing pocket. A genuinely
    # dangling endpoint stays a trim member until it reaches glass/frame.
    def extend(points, dist):
        a,b = points[0],next((p for p in points[1:] if p != points[0]), points[0])
        length = math.dist(a,b)
        return (a[0]+dist*(a[0]-b[0])/length,a[1]+dist*(a[1]-b[1])/length) if length else a
    for zone, pane in list(zones.items()):
        clipped = line.intersection(pane).intersection(opening)
        pieces = [clipped] if clipped.geom_type == "LineString" else getattr(clipped,"geoms",[])
        pieces = [p for p in pieces if p.geom_type == "LineString" and p.length > .5]
        if not pieces:
            continue
        if data["pieces"] > 1:
            pieces = [substring(seg,i/data["pieces"],(i+1)/data["pieces"],normalized=True)
                      for seg in pieces for i in range(data["pieces"])]
        # Multiple collinear click points are still a straight profile, not
        # a bending operation. Curved freeform paths keep the existing HOLD.
        non_collinear = any(abs((b[0]-a[0])*(c[1]-b[1])-(b[1]-a[1])*(c[0]-b[0])) > 0.01
                            for a,b,c in zip(data["points"],data["points"][1:],data["points"][2:]))
        guides.append({"zone":zone,"mode":"path","axis":"free","curved":non_collinear,
                       "angled":True, **({"assemblyBendGroup":entry["assemblyBendGroup"]} if entry.get("assemblyBendGroup") is not None else {}), "segments":[{"path":list(p.coords),"lengthMm":round(p.length,3)} for p in pieces]})
        coords = list(line.coords)
        for at, direction in ((0,1),(-1,-1)):
            point = Point(coords[at])
            if point.distance(pane.boundary) <= 10 and (point.distance(opening.boundary) <= 10 or
                                                        point.distance(pane.boundary) < .25):
                if direction == 1:
                    coords = [extend(coords,16), *coords]
                else:
                    coords.append(extend(coords[::-1],16))
        cutter = LineString(coords)
        parts = list(split(pane,cutter).geoms)
        if len(parts) == 1:
            if data.get("insideFirst"):
                raise ValueError("Continuous arch cannot divide the selected panel; adjust dimensions.")
            continue
        if data.get("insideFirst"):
            interior = Polygon(line.coords)
            if not interior.is_valid:
                raise ValueError("Continuous arch must form a simple enclosed shape.")
            parts.sort(key=lambda p:-(p.intersection(interior).area / p.area))
        else:
            parts.sort(key=lambda p:(round(p.centroid.x, 5), p.centroid.y))
        slot = cutter.buffer(gap, cap_style=2)
        clean = [p.difference(slot) for p in parts]
        if len(parts) > 8 or any(p.geom_type != "Polygon" or p.is_empty or
                   min(p.bounds[2]-p.bounds[0],p.bounds[3]-p.bounds[1]) <= face for p in clean):
            if assembly and not data.get("insideFirst"):
                # A continuation grazing a stile must not make a tiny pane.
                # Keep as decorative trim in that leaf and hold for template.
                continue
            raise ValueError("Path leaves a glass zone too small; move it away from the edge")
        del zones[zone]
        for i,p in enumerate(clean):
            zones[zone+chr(65+i)] = p
        if len(zones)>30:
            raise ValueError("Use up to 30 glass zones per panel")


def design_zones(layout, pw, ph, frame_x, frame_y, bite, joint_face, joint_bite, number, label, assembly=()):
    """Return physical glass polygons and non-duplicated divider centre lines."""
    stock = box(frame_x-bite, frame_y-bite, pw-frame_x+bite, ph-frame_y+bite)
    opening = box(frame_x, frame_y, pw-frame_x, ph-frame_y)
    half_gap = joint_face/2 - joint_bite
    zones = {"1": stock}
    dividers = []
    for entry in layout["dividers"]:
        if not isinstance(entry, Mapping):
            raise ValueError(f"{label}: invalid divider")
        if entry.get("mode") == "path":
            _apply_draft_path(zones,dividers,entry,pw,ph,opening,joint_face,half_gap,number)
            continue
        zone = str(entry.get("zone") or "")
        if zone not in zones:
            raise ValueError(f"{label}: divider target {zone!r} no longer exists")
        poly = zones[zone]
        x0, y0, x1, y1 = poly.bounds
        w, h = x1-x0, y1-y0
        mode = entry.get("mode") or "split"
        inner_ties = []
        suffixes = ("A", "B")
        axis = entry.get("axis") or "horizontal"
        a = number(entry.get("start", 50), "start %", 1, 99)/100
        b = number(entry.get("end", 50), "end %", 1, 99)/100
        bow = number(entry.get("bow", 0), "bend %", -80, 80)/100
        if mode in ("oval", "capsule"):
            if entry.get("widthMm") is not None:
                rx = number(entry["widthMm"], "insert width", joint_face, 15000)/2
                ry = number(entry.get("heightMm"), "insert height", joint_face, 15000)/2
                cx = number(entry.get("xMm"),"centre from left",0,pw)
                cy = ph-number(entry.get("yMm"),"centre from bottom",0,ph)
            else:
                rx, ry = w*a/2, h*b/2
                cx, cy = (x0+x1)/2, (y0+y1)/2
            if mode == "capsule" and abs(rx-ry) > 1e-7:
                r = min(rx,ry)
                spine = ([(cx,cy-ry+r),(cx,cy+ry-r)] if ry > rx else [(cx-rx+r,cy),(cx+rx-r,cy)])
                path = LineString(LineString(spine).buffer(r,quad_segs=24).exterior.coords)
            else:
                path = LineString([(cx+rx*math.cos(i*math.tau/96), cy+ry*math.sin(i*math.tau/96))
                                   for i in range(96)] + [(cx+rx, cy)])
            if not poly.contains(path.buffer(joint_face / 2)):
                raise ValueError(f"{label} {zone}: insert must fit inside the selected glass zone")
            inner = Polygon(path.coords)
            outside = poly.difference(inner.buffer(half_gap))
            parts = [inner.buffer(-half_gap), outside]
            centre = path
            tie_axis = entry.get("frameTie")
            if tie_axis is not None:
                if mode != "capsule" or tie_axis not in ("horizontal", "vertical"):
                    raise ValueError(f"{label} {zone}: choose horizontal or vertical capsule ties")
                # Two members bridge from the capsule midline to the sash on
                # opposite sides. The outside is two separate pieces of glass,
                # not one rectangular pane with a closed hole cut through it.
                horizontal = tie_axis == "horizontal"
                bridge = LineString([(x0-w,cy),(x1+w,cy)] if horizontal else [(cx,y0-h),(cx,y1+h)])
                ties = bridge.intersection(opening).difference(inner)
                inner_ties = list(ties.geoms) if ties.geom_type == "MultiLineString" else [ties]
                if len(inner_ties) != 2 or any(t.geom_type != "LineString" or t.length < joint_face for t in inner_ties):
                    raise ValueError(f"{label} {zone}: insufficient space for two frame ties")
                gap = bridge.buffer(half_gap, cap_style=2)
                outside_halves = outside.difference(gap)
                halves = list(outside_halves.geoms) if outside_halves.geom_type == "MultiPolygon" else []
                if len(halves) != 2 or any(part.interiors for part in halves):
                    raise ValueError(f"{label} {zone}: ties must divide the surrounding glass into two open-edge panes")
                halves.sort(key=lambda part:part.centroid.y if horizontal else part.centroid.x)
                parts = [parts[0], *halves]
                # Keep inside accent and existing outside-glass inheritance.
                suffixes = ("A", "BA", "BB")
        elif mode == "arch":
            rx, height = w*a/2,h*b
            ry = min(rx,height)
            cx, spring = (x0+x1)/2,y1-height+ry
            path = LineString([(cx-rx,y1+h), *[(cx+rx*math.cos(math.pi+i*math.pi/48),
                              spring+ry*math.sin(math.pi+i*math.pi/48)) for i in range(49)], (cx+rx,y1+h)])
            anchor = entry.get("archAnchor", "bottom")
            if anchor not in ("top", "bottom"):
                raise ValueError(f"{label} {zone}: select top or bottom arch anchor")
            if anchor == "top":
                path = scale(path, yfact=-1, origin=(0,(y0+y1)/2))
            pieces = list(split(poly,path).geoms)
            centre = path.intersection(poly).intersection(opening)
            if len(pieces) != 2 or centre.geom_type != "LineString":
                raise ValueError(f"{label} {zone}: arch must enter and leave through the {anchor} of the zone")
            # Zone A remains the inside accent regardless of which edge it meets.
            pieces.sort(key=lambda geom:geom.centroid.y if anchor=="top" else -geom.centroid.y)
            gap = path.buffer(half_gap,cap_style=2)
            parts = [piece.difference(gap) for piece in pieces]
        else:
            if mode not in ("split", "trim") or axis not in ("horizontal", "vertical"):
                raise ValueError("Choose a horizontal or vertical divider")
            if axis == "vertical":
                points = [(x0+w*((1-t)*a+t*b+bow*4*t*(1-t)),y0+t*h) for t in (i/48 for i in range(49))]
                normal = (0,1)
            else:
                points = [(x0+t*w,y0+h*((1-t)*a+t*b+bow*4*t*(1-t))) for t in (i/48 for i in range(49))]
                normal = (1,0)
            # Extend outside the zone so numerical roundoff cannot leave an
            # apparently uncut edge. The clipped centreline is used for costing.
            pad = max(w,h)+1
            line = LineString([(points[0][0]-normal[0]*pad,points[0][1]-normal[1]*pad), *points,
                               (points[-1][0]+normal[0]*pad,points[-1][1]+normal[1]*pad)])
            centre = line.intersection(poly).intersection(opening)
            if centre.length <= joint_face:
                raise ValueError(f"{label} {zone}: divider is outside the glass")
            if mode == "trim":
                parts = None
            else:
                pieces = list(split(poly,line).geoms)
                if len(pieces) != 2:
                    raise ValueError(f"{label} {zone}: divider must cross the zone once; reduce the bend or change its endpoints")
                pieces.sort(key=lambda geom:(geom.centroid.x if axis == "vertical" else geom.centroid.y))
                gap = line.buffer(half_gap, cap_style=2)
                parts = [piece.difference(gap) for piece in pieces]

        curves = mode in ("oval","capsule","arch") or bow != 0
        angled = mode in ("split","trim") and a != b
        segments = list(centre.geoms) if centre.geom_type == "MultiLineString" else [centre]
        segments = [seg for seg in segments if seg.geom_type == "LineString" and seg.length > 0.1]
        if not segments:
            raise ValueError(f"{label} {zone}: no divider length")
        count = number(entry.get("pieces",1), "divider stock pieces", 1, 12)
        if count != int(count):
            raise ValueError("Divider stock pieces must be a whole number")
        count = int(count)
        if count > 1:
            segments = [substring(seg,i/count,(i+1)/count,normalized=True)
                        for seg in segments for i in range(count)]
        dividers.append({"zone":zone, "mode":mode, "axis":axis, "curved":curves, "angled":angled,
                         "segments":[{"path":list(seg.coords), "lengthMm":round(seg.length, 3)} for seg in segments]})
        for tie in inner_ties:
            dividers.append({"zone":zone,"mode":"frame-tie","axis":tie_axis,"curved":False,"angled":False,
                             "segments":[{"path":list(tie.coords),"lengthMm":round(tie.length,3)}]})
        if parts is not None:
            if any(p.geom_type != "Polygon" or p.is_empty or p.area <= 0 or
                   min(p.bounds[2]-p.bounds[0],p.bounds[3]-p.bounds[1]) <= joint_face for p in parts):
                raise ValueError(f"{label} {zone}: divider leaves a glass zone too small or disconnected")
            del zones[zone]
            for suffix, child in zip(suffixes,parts):
                zones[zone + suffix] = child

    if layout.get("mirrored"):
        zones = {label:scale(p,xfact=-1,origin=(pw/2,0)) for label,p in zones.items()}
        for guide in dividers:
            for segment in guide["segments"]:
                segment["path"] = [(pw-x,y) for x,y in segment["path"]]
    for entry in assembly:
        _apply_draft_path(zones,dividers,entry,pw,ph,opening,joint_face,half_gap,number,assembly=True)
    # A former zone is a valid parent default when a new path divides it.
    if not assembly and not any(e.get("mode")=="path" for e in layout["dividers"]) and (
        any(not any(z.startswith(old) for z in zones) for old in layout["glass"])
    ):
        raise ValueError(f"{label}: glass is assigned to a deleted zone")
    return zones, dividers, opening


def stock_bars(lengths, stock, kerf):
    """Independent first-fit packing for this divider profile and finish."""
    free = []
    for n in sorted(lengths, reverse=True):
        if n > stock + 1e-6:
            raise ValueError("Custom divider exceeds the stock length. Increase divider stock pieces or select longer stock.")
        for i,left in enumerate(free):
            if left + 1e-6 >= n+kerf:
                free[i] -= n+kerf
                break
        else:
            free.append(stock-n)
    return len(free)


def visible_rings(poly, aperture):
    clipped = poly.intersection(aperture)
    geoms = [clipped] if clipped.geom_type == "Polygon" else getattr(clipped,"geoms",[])
    return [[list(p.exterior.coords), *[list(r.coords) for r in p.interiors]]
            for p in geoms if p.geom_type == "Polygon" and not p.is_empty]


def texture_strokes(rings, *, fluted, horizontal=False):
    """Clip simple CAD strokes to each pane. No SVG patterns required in PDFs."""
    if fluted and horizontal:
        rotated = [[(y, x) for x, y in ring] for ring in rings]
        return [[(y, x) for x, y in seg] for seg in texture_strokes(rotated, fluted=True)]
    poly = Polygon(rings[0], rings[1:])
    if poly.is_empty:
        return []
    x0,y0,x1,y1 = poly.bounds
    w,h = x1-x0,y1-y0
    step = max(17.0, w/65)
    out = []
    if fluted:
        lines = [LineString([(x0+i*step,y0),(x0+i*step,y1)])
                 for i in range(1,math.ceil(w/step))]
    else:
        step = max(62.0, max(w,h)/25)
        span = max(w,h)+1
        lines = [LineString([(x0+d,y1),(x0+d+span,y1-span)])
                 for d in (i*step for i in range(-math.ceil(h/step),math.ceil(w/step)))]
    for line in lines:
        clipped = line.intersection(poly)
        segments = [clipped] if clipped.geom_type == "LineString" else getattr(clipped,"geoms",[])
        out.extend(list(seg.coords) for seg in segments if seg.geom_type == "LineString" and seg.length > 0.2)
    return out
