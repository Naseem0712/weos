"""Nominal cut-free geometry for the WEOS shower preview and estimate."""
from __future__ import annotations

from html import escape
from math import isfinite


def _mm(value, name, zero_ok=False):
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a dimension in mm")
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{name} must be a dimension in mm") from None
    if not isfinite(n) or n < 0 or (n == 0 and not zero_ok):
        raise ValueError(f"{name} must be {'nonnegative' if zero_ok else 'positive'}")
    return n


def shower_geometry(
    width_mm, height_mm, *, operation="hinged", half_wall_width_mm=0,
    half_wall_height_mm=0, half_wall_side="left", outer_frame=False,
    return_width_mm=0, return_side="left", swing="out", fixed_width_mm=0, hinge_mount="outer",
    hinges=3, glass_kind="plain", glass_colour="clear", glass_treatment="none", frame_colour="matt_black",
    hardware_finish="ss_matt", profile=False, mitred_leaf=False, mitred_chokhat=False,
):
    """Nominal panels and motion, without fabrication deductions or hardware approval.

    Coordinates are viewed from the dry side, X measured left to right and sill
    Y measured up from floor. Return is always fixed glass on the wet side.
    Outer frame is a three-sided front surround, never a floor profile.
    Half wall is existing masonry, not a billable component.
    """
    w = _mm(width_mm, "Opening width")
    h = _mm(height_mm, "Opening height")
    hw = _mm(half_wall_width_mm, "Half-wall width", True)
    hh = _mm(half_wall_height_mm, "Half-wall height", True)
    rw = _mm(return_width_mm, "Return width", True)
    fw = _mm(fixed_width_mm, "Fixed-side width", True)
    if operation not in ("hinged", "sliding", "fixed"):
        raise ValueError("Invalid shower operation")
    if half_wall_side not in ("left", "right") or return_side not in ("left", "right"):
        raise ValueError("Invalid shower side")
    if swing not in ("in", "out"):
        raise ValueError("Invalid swing direction")
    if bool(hw) != bool(hh) or hh >= h or hw > w or fw > w:
        raise ValueError("Half wall needs valid width and height within the opening")
    if hw and fw and fw != hw:
        raise ValueError("Fixed-side width must match the half-wall width here")
    fixed = hw or fw or (w / 2 if operation == "sliding" else 0)
    if fixed >= w and operation != "fixed":
        raise ValueError("Leave clear width for the door")
    left = half_wall_side == "left"
    panels = []

    def panel(kind, x, width, height, sill=0, plane="front"):
        if width > 0:
            panels.append(dict(kind=kind, x_mm=x, sill_mm=sill, width_mm=width,
                               height_mm=height, plane=plane))

    if fixed:
        panel("fixed", 0 if left else w-fixed, fixed, h-hh, hh)
    panel("fixed" if operation == "fixed" else "door",
          fixed if left else 0, w-fixed, h)
    if rw:
        panel("fixed", 0 if return_side == "left" else w, rw, h, plane="return")
    door_x = fixed if left else 0
    door_width = (w-fixed) if operation != "fixed" else 0
    travel = min(door_width, fixed) if operation == "sliding" else 0
    hinge_side = "right" if left else "left"
    hinge_x = w if left else 0
    if hinge_mount == "meeting" and operation == "hinged":
        hinge_side = "left" if left else "right"
        hinge_x = door_x if left else door_x+door_width
    return dict(
        width_mm=w, height_mm=h, operation=operation, panels=panels,
        half_wall=dict(x_mm=(0 if left else w-hw), width_mm=hw, height_mm=hh),
        door_x_mm=door_x, door_width_mm=door_width,
        hinge_side=hinge_side, hinge_x_mm=hinge_x,
        swing=swing, slide_direction=("left" if left else "right"),
        nominal_slide_travel_mm=travel,
        return_width_mm=rw, return_side=return_side,
        outer_frame_sides=(["top", "left", "right"] if outer_frame else []),
    )


def render_shower_quote_svg(width_mm, height_mm, **kwargs):
    """Quote board: large front view and independently fitted mini views."""
    import re

    parts = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1100 520" width="1100" height="520" role="img" aria-label="Shower quote elevation, plan and side view">']
    parts.append('<rect width="1100" height="520" fill="white"/>')
    parts.append('<path d="M742 22V498 M756 259H1080" stroke="#d0dde4" stroke-width="1.4"/>')
    parts.append('<text x="16" y="30" font-family="Arial,sans-serif" font-size="22" font-weight="700" fill="#213748">Front elevation</text>')
    g = shower_geometry(width_mm,height_mm,**kwargs)
    notes = {"hinged": f"{g['hinge_side'].title()} hinge · opens {g['swing']}",
             "sliding": f"Slides {g['slide_direction']}", "fixed": "Fixed glazing"}
    side_note = (f"{g['return_width_mm']:,.0f} mm {g['return_side']} return" if g["return_width_mm"]
                 else ("Fixed glass above half wall" if g["half_wall"]["height_mm"] else "Glazing edge view"))
    for y,title,note in ((33,"TOP VIEW / PLAN",notes[g["operation"]]),(300,"SIDE VIEW",side_note)):
        parts.append(f'<text x="769" y="{y}" font-family="Arial,sans-serif" font-size="17" font-weight="700" fill="#213748">{escape(title)}</text>'
                     f'<text x="769" y="{y+20}" font-family="Arial,sans-serif" font-size="15" fill="#506575">{escape(note)}</text>')
    front_scale = min(460/float(width_mm),248/float(height_mm))
    front_w, front_h = float(width_mm)*front_scale, float(height_mm)*front_scale
    front_box = (320-front_w/2-24,316-front_h-37,front_w+148,front_h+48)
    for name, x, y, width, height in (
        ("elevation", 10, 43, 718, 463),
        ("plan", 754, 59, 341, 193),
        ("side", 754, 328, 341, 186),
    ):
        svg = render_shower_svg(width_mm, height_mm, view=name, **kwargs)
        end = svg.index(">")
        head = re.sub(r' (width|height)="[^"]+"', "", svg[:end])
        if name == "elevation":
            # Tight crop around the actual opening, arrows and overall dimensions.
            # The quote text below carries the descriptive bay captions.
            box = " ".join(f"{n:.3f}" for n in front_box)
        else:
            box = "13 43 620 179" if name == "plan" else "14 43 620 244"
        head = re.sub(r'viewBox="[^"]+"', f'viewBox="{box}"', head)
        parts.append(f'{head} x="{x}" y="{y}" width="{width}" height="{height}" preserveAspectRatio="xMidYMid meet" data-quote-view="{name}"{svg[end:]}')
    return "".join(parts) + "</svg>"


def render_shower_svg(width_mm, height_mm, *, view="both", transparent=False, **kwargs):
    """Return self-contained responsive SVG; view is both (elevation and plan), elevation, plan, side or all."""
    if view not in ("elevation", "plan", "both", "side", "all"):
        raise ValueError("Invalid shower drawing view")
    if view == "all":
        import re
        parts = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1015 655" width="1015" height="655" role="img" data-shower-board="1" aria-label="Shower front, side and top plan">']
        for name,x,y,w,h in (("elevation",0,0,615,365),("side",558,16,455,325),("plan",120,375,775,275)):
            sub=render_shower_svg(width_mm,height_mm,view=name,transparent=transparent,**kwargs)
            start=sub.index(">")
            head=re.sub(r' (width|height)="[^"]+"','',sub[:start])
            tail=sub[start:].replace("showerFlutes", f"showerFlutes-{name}")
            parts.append(f'{head} x="{x}" y="{y}" width="{w}" height="{h}" data-shower-view="{name}"{tail}')
        return "".join(parts)+"</svg>"
    g = shower_geometry(width_mm, height_mm, **kwargs)
    w, h = g["width_mm"], g["height_mm"]
    hw, hh, hx = (g["half_wall"][k] for k in ("width_mm", "height_mm", "x_mm"))
    rw = g["return_width_mm"]
    rr = g["return_side"] == "right"
    op = g["operation"]
    door_width = g["door_width_mm"]
    ink, slate, glass, wall, frame, action = (
        "#213748", "#506575", "#d9f1f5", "#e7dfd2", "#364755", "#006977"
    )
    glass={"grey":"#c4d0d7","brown":"#e7d0b9","black":"#657583"}.get(kwargs.get("glass_colour"),glass)
    if kwargs.get("glass_treatment")=="frosting":
        glass={"grey":"#dbe3e8","brown":"#eee1d4","black":"#a3acb4"}.get(kwargs.get("glass_colour"),"#e9f2f3")
    frame={"matt_black":"#2e3740","brush_gold":"#997448","gold":"#a8814e","rose_gold":"#ac6c63","grey":"#6a7882"}.get(kwargs.get("frame_colour"),frame)
    hardware={"black":"#2e3740","gold":"#a8814e","rose_gold":"#ac6c63","chrome_gloss":"#93a2ae","chrome_matt":"#83909b","ss_matt":"#7a8b98"}.get(kwargs.get("hardware_finish"),frame)
    a = []

    def fmt(v):
        return f"{v:.3f}".rstrip("0").rstrip(".") or "0"

    def mm(v):
        return f"{v:,.0f}"

    def line(x1,y1,x2,y2,stroke=ink,sw=2,extra=""):
        a.append(f'<line x1="{fmt(x1)}" y1="{fmt(y1)}" x2="{fmt(x2)}" y2="{fmt(y2)}" stroke="{stroke}" stroke-width="{sw}" {extra}/>')

    def box(x,y,ww,hh,fill,stroke="none",sw=1,extra=""):
        a.append(f'<rect x="{fmt(x)}" y="{fmt(y)}" width="{fmt(ww)}" height="{fmt(hh)}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}" {extra}/>')

    def label(x,y,txt,align="middle",size=13,strong=False,color=ink):
        a.append(f'<text x="{fmt(x)}" y="{fmt(y)}" fill="{color}" text-anchor="{align}" font-size="{size}" font-weight="{700 if strong else 400}">{escape(txt)}</text>')

    def dimension(x1,y1,x2,y2):
        line(x1,y1,x2,y2,slate,1)
        for x,y in ((x1,y1),(x2,y2)):
            line(x-3,y+3,x+3,y-3,slate,1)

    elev = view in ("elevation", "both", "all")
    plan = view in ("plan", "both", "all")
    side = view in ("side", "all")
    yplan = 360 if elev else 0
    yside = yplan + (260 if plan else 0)
    full_h = yside + (320 if side else 0)
    a.append(f'<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Shower design; dimensions in millimetres" viewBox="0 0 650 {full_h}" width="650" height="{full_h}" font-family="Arial, sans-serif">')
    if not transparent:
        box(0,0,650,full_h,"white")
    a.append('<defs><pattern id="showerFlutes" width="7" height="7" patternUnits="userSpaceOnUse"><path d="M1 0V7" stroke="#7b99a3" stroke-opacity=".35" stroke-width=".7"/></pattern></defs>')

    if elev:
        label(20,25,"Front elevation · closed position","start",15,True)
        scale=min(460/w,248/h)
        ow, oh = w*scale,h*scale
        x0, x1 = 320-ow/2,320+ow/2
        top, floor = 316-oh,316
        if not rw or rr:
            box(x0-14,top,14,oh,wall,"#9a8875",1,'data-part="left-wall"')
        if not rw or not rr:
            box(x1,top,14,oh,wall,"#9a8875",1,'data-part="right-wall"')
        if hw:
            wx=x0+hx*scale
            box(wx,floor-hh*scale,hw*scale,hh*scale,wall,"#9a8875",1,'data-part="half-wall"')
            if hw*scale >= 100 and hh*scale >= 38:
                label(wx+hw*scale/2,floor-hh*scale/2-2,"Half wall",size=12,strong=True)
                label(wx+hw*scale/2,floor-hh*scale/2+14,f"{mm(hw)} × {mm(hh)}",size=12)
        for p in g["panels"]:
            if p["plane"] != "front":
                continue
            x=x0+p["x_mm"]*scale
            pw,ph=p["width_mm"]*scale,p["height_mm"]*scale
            y=floor-p["sill_mm"]*scale-ph
            door=p["kind"]=="door"
            box(x,y,pw,ph,glass,frame if kwargs.get("profile") else "#528e99",3 if kwargs.get("profile") else 1.5,
                f'data-part="{p["kind"]}-glass"')
            if kwargs.get("glass_kind")=="fluted":
                box(x+2,y+2,max(pw-4,0),max(ph-4,0),"url(#showerFlutes)")
            if kwargs.get("mitred_leaf") and op!="sliding":
                face=min(5,pw/4,ph/4)
                box(x+face,y+face,pw-2*face,ph-2*face,"none",frame,1.1)
                for sx,sy,cx,cy in ((1,1,x,y),(-1,1,x+pw,y),(1,-1,x,y+ph),(-1,-1,x+pw,y+ph)):
                    line(cx,cy,cx+sx*face,cy+sy*face,ink,1,'data-shower-mitre="45"')
            if pw >= 72 and ph >= 36:
                label(x+pw/2,y+ph/2,("Sliding door" if op=="sliding" else "Hinged door")
                      if door else "Fixed glass",size=12,strong=True)
            if door:
                if op == "hinged":
                    px=x0+g["hinge_x_mm"]*scale
                    count=min(max(int(kwargs.get("hinges",3)),1),12)
                    for i in range(count):
                        frac=.18+(i/max(1,count-1))*.64 if count>1 else .50
                        box(px-4,y+ph*frac-4,8,8,hardware,extra='data-part="hinge"')
                    hand=x+min(14,pw/4) if g["hinge_side"]=="right" else x+pw-min(14,pw/4)
                else:
                    hand=x+pw-min(14,pw/4) if g["slide_direction"]=="left" else x+min(14,pw/4)
                line(hand,y+ph*.56,hand,y+ph*.65,action,3)
        if g["outer_frame_sides"]:
            a.append(f'<path data-part="outer-frame" d="M {fmt(x0)} {floor} V {fmt(top)} H {fmt(x1)} V {floor}" fill="none" stroke="{frame}" stroke-width="4"/>')
        if g["outer_frame_sides"] and kwargs.get("mitred_chokhat"):
            line(x0,top,x0+5,top+5,ink,1,'data-chokhat-mitre="45"')
            line(x1,top,x1-5,top+5,ink,1,'data-chokhat-mitre="45"')
        if op == "sliding":
            line(x0,top+6,x1,top+6,frame,2,'data-part="track"')
        line(x0-16,floor,x1+16,floor,"#9a8875",1)
        dimension(x0,top-15,x1,top-15)
        label(320,top-22,f"{mm(w)} overall",size=12,strong=True)
        dimension(x1+32,top,x1+32,floor)
        label(x1+40,(floor+top)/2,f"{mm(h)} H","start",12,True)
        if hw:
            label(20,339,f"{g['slide_direction'].title()} half wall: {mm(hw)} W × {mm(hh)} H mm","start",12,color=slate)
        if door_width:
            label(630,339,f"Door bay: {mm(door_width)} mm nominal","end",12,color=slate)

    if plan:
        if elev:
            line(20,yplan,630,yplan,"#d0dde4",1)
        label(20,yplan+25,"Top view / plan","start",15,True)
        scale=min(420/w,81/max(1,rw),80/max(1,door_width))
        if op=="sliding":
            scale=min(420/w,81/max(1,rw))
        ow=w*scale
        x0,x1=320-ow/2,320+ow/2
        ym=yplan+137
        label(20,ym-27,"WET SIDE","start",11,True,slate)
        label(20,ym+43,"DRY SIDE","start",11,True,slate)
        if not rw or rr:
            box(x0-13,ym-39,13,78,wall,"#9a8875",1,'data-part="left-side-wall"')
        if not rw or not rr:
            box(x1,ym-39,13,78,wall,"#9a8875",1,'data-part="right-side-wall"')
        if hw:
            box(x0+hx*scale,ym-7,hw*scale,14,wall,"#9a8875",1,'data-part="half-wall-plan"')
        if rw:
            xr=x1 if rr else x0
            ry=ym-rw*scale
            line(xr,ym,xr,ry,"#528e99",4,'data-part="fixed-return"')
            xd=xr+18 if rr else xr-18
            dimension(xd,ry,xd,ym)
            label(xd+(8 if rr else -8),(ry+ym)/2,f"{mm(rw)} return","start" if rr else "end",11,True)
        for p in g["panels"]:
            if p["plane"] == "front" and p["kind"] == "fixed":
                line(x0+p["x_mm"]*scale,ym,x0+(p["x_mm"]+p["width_mm"])*scale,ym,
                     "#528e99",4,'data-part="fixed-glass-plan"')
        if op != "fixed":
            dx=x0+g["door_x_mm"]*scale
            dw=door_width*scale
            line(dx,ym,dx+dw,ym,slate,2,'stroke-dasharray="6 4" data-position="closed"')
            if op == "sliding":
                s=-1 if g["slide_direction"]=="left" else 1
                new_x=dx+s*g["nominal_slide_travel_mm"]*scale
                line(x0,ym-14,x1,ym-14,frame,1,'data-part="track-plane"')
                line(new_x,ym-14,new_x+dw,ym-14,action,5,'data-position="open"')
                label(320,ym+40,f"Slides {g['slide_direction']} beside the fixed side",size=12,strong=True,color=action)
            else:
                px=x0+g["hinge_x_mm"]*scale
                sign=1 if g["swing"]=="out" else -1
                leaf=dx if g["hinge_side"]=="right" else dx+dw
                end_y=ym+sign*dw
                sweep=int((g["hinge_side"]=="left") == (sign>0))
                line(px,ym,px,end_y,action,4,'data-position="open"')
                a.append(f'<path data-part="swing-arc" d="M {fmt(leaf)} {fmt(ym)} A {fmt(dw)} {fmt(dw)} 0 0 {sweep} {fmt(px)} {fmt(end_y)}" stroke="{action}" stroke-width="1.6" fill="none"/>')
                label(630,yplan+221,f"{g['hinge_side'].title()} hinge · swings {g['swing']}","end",12,True,action)
        label(20,yplan+246,"mm · Nominal drawing; verify clearances against selected hardware.","start",11,color=slate)
    if side:
        if yside:
            line(20,yside,630,yside,"#d0dde4",1)
        label(20,yside+25,"Side elevation","start",15,True)
        yfloor=yside+278
        scale=min(400/max(rw,1),206/h)
        sh=h*scale
        sw=rw*scale if rw else 20
        xx=320-sw/2
        yy=yfloor-sh
        if rw:
            box(xx,yy,sw,sh,glass,"#528e99",1.5,'data-part="side-return"')
            dimension(xx,yy-14,xx+sw,yy-14)
            label(320,yy-23,f"{mm(rw)} fixed return · {g['return_side']}",size=12,strong=True)
        elif hw:
            box(xx,yy,sw,(h-hh)*scale,glass,"#528e99",1.5,'data-part="side-fixed-glass"')
            box(xx,yfloor-hh*scale,sw,hh*scale,wall,"#9a8875",1,'data-part="side-half-wall"')
            label(xx-12,yy+(h-hh)*scale/2,"Glass above wall","end",12)
            label(xx-12,yfloor-hh*scale/2,"Half wall","end",12)
        else:
            box(xx,yy,sw,sh,glass,"#528e99",1.5,'data-part="side-glass"')
            label(xx-12,(yy+yfloor)/2,"Glazing plane","end",12)
        line(xx-18,yfloor,xx+sw+18,yfloor,"#9a8875",1)
        dimension(xx+sw+25,yy,xx+sw+25,yfloor)
        label(xx+sw+32,(yy+yfloor)/2,f"{mm(h)} H","start",12,True)
        label(20,yside+306,"Dimensions in mm. Edge view is schematic when no return is fitted.","start",11,color=slate)
    a.append("</svg>")
    return "".join(a)
