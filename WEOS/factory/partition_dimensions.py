"""Non-commercial CAD annotations for glass partition elevations."""
from __future__ import annotations

import math
from collections.abc import Mapping


def read_dimensions(raw, number, labels, width, height, configuration):
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("Invalid marked dimension list")
    labels = set(labels)
    result = []
    for dim in raw:
        if not isinstance(dim, Mapping):
            raise ValueError("Invalid marked dimension")
        axis = dim.get("axis", "aligned")
        if axis not in ("aligned", "horizontal", "vertical"):
            raise ValueError("Choose an aligned, horizontal or vertical dimension")
        opening = dim.get("opening", [width,height])
        if not isinstance(opening,list) or len(opening) != 2:
            raise ValueError("Invalid marked opening size")
        # Keep measurements on the original opening only. A resized duplicate
        # must never present a non-associative annotation as a new cut size.
        opening = [number(v,"marked opening size (mm)",1,30000) for v in opening]
        points = []
        for key in ("a","b"):
            p = dim.get(key)
            if not isinstance(p, Mapping):
                raise ValueError("Mark two points on the elevation")
            label = p.get("panel", "")
            if not isinstance(label,str) or (label and label not in labels):
                # An old mark can survive a layout change; it won't render on
                # a leaf that no longer exists in that layout.
                if not isinstance(label,str) or label not in {"P1","P2","P3","P4","P5","P6"}:
                    raise ValueError("Invalid panel reference in marked dimension")
            points.append({"x":round(number(p.get("x"),"marked X offset",0,opening[0]),3),
                           "y":round(number(p.get("y"),"marked Y offset",0,opening[1]),3),
                           **({"panel":label} if label else {}),
                           **({"memberAnchor":p["memberAnchor"]} if isinstance(p.get("memberAnchor"),bool) else {})})
        a,b = points
        dx,dy = b["x"]-a["x"], b["y"]-a["y"]
        value = abs(dx) if axis=="horizontal" else abs(dy) if axis=="vertical" else math.hypot(dx,dy)
        if value < 1:
            raise ValueError("Choose points at least 1 mm apart on the measured axis")
        config = dim.get("configuration",configuration)
        if config not in ("1+1","1+2","1+3","1+4","1+5","2+2"):
            raise ValueError("Invalid dimension layout")
        result.append({"a":a,"b":b,"axis":axis,"opening":opening,"configuration":config,
                       "offset":round(number(dim.get("offset",80),"dimension offset (mm)",-12000,12000),3)})
    return result


def check_member_anchors(dimensions, panels, width, height, configuration):
    """Hide a mark if its snapped point no longer sits on a member.

    Check actual clipped member centrelines in physical millimetres, not the
    overlaps or perspective offsets in the elevation. Free points stay fixed.
    """
    from shapely.geometry import LineString, Point

    if not dimensions:
        return []
    by_panel = {p["label"]:p for p in panels}
    guides = {}
    stale = []
    for i, dim in enumerate(dimensions):
        if dim["opening"] != [width,height] or dim["configuration"] != configuration:
            continue
        invalid = False
        for anchor in (dim["a"], dim["b"]):
            leaf = by_panel.get(anchor.get("panel"))
            if leaf is None or anchor.get("memberAnchor") is False:
                continue
            label = leaf["label"]
            if label not in guides:
                guides[label] = [LineString(seg["path"]) for g in leaf.get("customDividers", [])
                                 for seg in g["segments"]]
            point = Point(anchor["x"] - leaf["xMm"], leaf["heightMm"] - (anchor["y"] - leaf["bottomGapMm"]))
            on_member = any(line.distance(point) <= .75 for line in guides[label])
            if "memberAnchor" not in anchor:
                anchor["memberAnchor"] = on_member
            elif anchor["memberAnchor"] and not on_member:
                invalid = True
        if invalid:
            stale.append(i)
    return stale


def svg_dimensions(q, positions, x0, floor, scale, overall_w, overall_h):
    """Use physical points for the number, and the drawn (overlapping) leaf for leaders."""
    maps = {p["label"]:(y,yy,p) for _,_,_,_,y,_,yy,_,p,_,_ in positions}
    rail = q["partitionSetup"]["horizontalFaceMm"]
    left,top,right,bottom = 0.,0.,overall_w,overall_h
    markup = []
    def point(p):
        x = x0+p["x"]*scale
        v = maps.get(p.get("panel"))
        if v:
            y,yy,leaf = v
            ratio = (yy-y-2*rail*scale)/(leaf["heightMm"]-2*rail)
            return x,yy-rail*scale-(p["y"]-leaf["bottomGapMm"]-rail)*ratio
        return x,floor-p["y"]*scale

    def pair(p):
        return " ".join(f"{a:.4f}" for a in p)

    def xy(x,y):
        return f"{x:.3f},{y:.3f}"

    stale = set(q.get("outdatedMemberDimensions") or [])
    for i,d in enumerate(q.get("markedDimensions") or []):
        if i in stale:
            continue
        a,b = d["a"],d["b"]
        if (d["opening"] != [q["widthMm"],q["heightMm"]] or d["configuration"] != q["partitionConfig"]
            or any(
            p.get("panel") and p["panel"] not in maps for p in (a,b)
        )):
            continue
        p,r = point(a),point(b)
        axis = d["axis"]
        dx,dy = r[0]-p[0],r[1]-p[1]
        mmx,mmy = b["x"]-a["x"],b["y"]-a["y"]
        if axis=="horizontal":
            length = abs(mmx)
            u,n = (1 if dx>=0 else -1,0),(0,1)
            p0,r0 = (p[0],(p[1]+r[1])/2),(r[0],(p[1]+r[1])/2)
        elif axis=="vertical":
            length = abs(mmy)
            u,n = (0,1 if dy>=0 else -1),(1,0)
            p0,r0 = ((p[0]+r[0])/2,p[1]),((p[0]+r[0])/2,r[1])
        else:
            length = math.hypot(mmx,mmy)
            visible = math.hypot(dx,dy)
            if visible < .01:
                continue
            u = (dx/visible,dy/visible)
            n = (-u[1],u[0])
            p0,r0 = p,r
        signed = d["offset"]*scale
        pp = (p0[0]+signed*n[0],p0[1]+signed*n[1])
        rr = (r0[0]+signed*n[0],r0[1]+signed*n[1])
        middle = ((pp[0]+rr[0])/2,(pp[1]+rr[1])/2)
        span = math.dist(pp,rr)
        angle = (math.degrees(math.atan2(u[1],u[0]))+90)%180-90
        label = f"{length:.1f}".removesuffix(".0")+" mm"
        font = 8.4
        gap = len(label)*3.05+3
        arrow = min(4.1,max(span*.22,.65))
        keep_gap = span > gap*2+arrow*2
        def plus(pt, x=0, y=0):
            return (pt[0]+u[0]*x+n[0]*y,pt[1]+u[1]*x+n[1]*y)
        def vline(a,b):
            return f"M{xy(*a)}L{xy(*b)}"
        def witness(anchor,end):
            step = (end[0]-anchor[0],end[1]-anchor[1])
            direction = 1 if step[0]*n[0]+step[1]*n[1] >= 0 else -1
            return vline(plus(anchor,y=direction*1.6),plus(end,y=direction*2.8))
        tick = min(1.65,arrow*.46)
        arrow_path = (f"M{xy(*plus(pp,arrow,tick))}L{xy(*pp)}L{xy(*plus(pp,arrow,-tick))}"
                      f"M{xy(*plus(rr,-arrow,tick))}L{xy(*rr)}L{xy(*plus(rr,-arrow,-tick))}")
        main = (vline(pp,plus(middle,-gap))+vline(plus(middle,gap),rr) if keep_gap
                else vline(pp,rr))
        tx,ty = middle
        dy_text = 3 if keep_gap else -3
        color = "#3c4855"
        markup.append(
            f'<g data-cad-dimension="{i}" data-dim-normal="{pair(n)}" data-dim-offset="{d["offset"]:g}"'
            f' data-dim-anchor-a="{pair(p)}" data-dim-anchor-b="{pair(r)}" data-dim-a="{pair(pp)}" data-dim-b="{pair(rr)}">'
            f'<path data-dim-witness="1" d="{witness(p,pp)}{witness(r,rr)}" fill="none" stroke="{color}" stroke-width=".45"/>'
            f'<g data-dim-movable="1">'
            f'<path d="{main}{arrow_path}" fill="none" stroke="{color}" stroke-width=".68" stroke-linejoin="round"/>'
            f'<text x="{tx:.3f}" y="{ty:.3f}" dy="{dy_text}" transform="rotate({angle:.3f} {tx:.3f} {ty:.3f})"'
            f' text-anchor="middle" font-size="{font:g}" font-weight="bold" fill="{color}">{label}</text></g></g>'
        )
        margin = max(11,gap)
        left,top = min(left,pp[0]-margin,rr[0]-margin),min(top,pp[1]-margin,rr[1]-margin)
        right,bottom = max(right,pp[0]+margin,rr[0]+margin),max(bottom,pp[1]+margin,rr[1]+margin)
    return "".join(markup),(left,top,right-left,bottom-top)
