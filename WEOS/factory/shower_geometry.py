"""Nominal cut-free geometry for the WEOS shower preview and estimate."""
from __future__ import annotations

from html import escape
from math import cos, isfinite, radians, sin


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


def outer_shower_jambs(height, width, wall_width=0, wall_height=0, wall_side="left"):
    """The masonry-side jamb stops at the glazing sill, not the floor."""
    return {side: height - (wall_height if wall_width and (side == wall_side or wall_width >= width) else 0)
            for side in ("left", "right")}


def shower_geometry(
    width_mm, height_mm, *, operation="hinged", half_wall_width_mm=0,
    half_wall_height_mm=0, half_wall_side="left", outer_frame=False,
    return_width_mm=0, return_side="left", swing="out", fixed_width_mm=0, hinge_mount="outer",
    hinges=3, glass_kind="plain", glass_colour="clear", glass_treatment="none", frame_colour="matt_black",
    hardware_finish="ss_matt", profile=False, mitred_leaf=False, mitred_chokhat=False,
    frame_face_mm=16, rail_face_mm=30, rail_collar_mm=14, track_face_mm=45,
    sliding_bottom_gap_mm=12, fixed_bottom_gap_mm=12, folding_jambs=(),
    handle=True, handle_style="pull", handle_side=None, hinge_height_mm=100,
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
    if operation not in ("hinged", "sliding", "fixed", "folding"):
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
    if operation == "folding":
        leaf=(w-fixed)/2
        for i in range(2):
            panel("fold", (fixed if left else 0)+i*leaf,leaf,h)
    else:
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
    framed_hinge = bool(profile and operation == "hinged")
    framed_chokhat = bool(framed_hinge and outer_frame)
    floor_gap = 10 if framed_hinge else 0
    frame_face = 16 if framed_chokhat else 0
    sash_inset = 10 if framed_chokhat else 0
    if framed_hinge and (h <= floor_gap+sash_inset or door_width <= 2*sash_inset):
        raise ValueError("Opening is too small for the selected hinged frame")
    leaf = dict(side_inset_mm=sash_inset,top_inset_mm=sash_inset,bottom_gap_mm=floor_gap,
                width_mm=door_width-2*sash_inset,height_mm=h-floor_gap-sash_inset)
    meeting_jamb = dict(side="left" if left else "right", face_mm=frame_face,
                        length_mm=leaf["height_mm"]) if framed_chokhat and fixed else None
    return dict(
        width_mm=w, height_mm=h, operation=operation, panels=panels,
        half_wall=dict(x_mm=(0 if left else w-hw), width_mm=hw, height_mm=hh),
        door_x_mm=door_x, door_width_mm=door_width,
        hinge_side=hinge_side, hinge_x_mm=hinge_x,
        swing=swing, slide_direction=("left" if left else "right"),
        nominal_slide_travel_mm=travel,
        return_width_mm=rw, return_side=return_side,
        outer_frame_sides=(["top", "left", "right"] if outer_frame and operation not in ("sliding","folding") else []),
        outer_jambs_mm=outer_shower_jambs(h, w, hw, hh, half_wall_side),
        hinged_leaf=leaf if framed_hinge else None, opening_frame_face_mm=frame_face,
        meeting_jamb=meeting_jamb,
        folding_jambs=[side for side in ("left","right") if side in folding_jambs] if operation=="folding" else [],
    )


def shower_hinge_top_offsets(leaf_height, count, hinge_height):
    """150 mm clear to the end hinge bodies, equal gaps in between."""
    if count == 1:
        if leaf_height < hinge_height:
            raise ValueError("The selected hinge does not fit this door")
        return [(leaf_height-hinge_height)/2]
    available=leaf_height-300-count*hinge_height
    if available < 0:
        raise ValueError("The selected hinges cannot fit with 150 mm clearance at both ends. Use fewer or shorter hinges.")
    pitch=hinge_height+available/(count-1)
    return [150+i*pitch for i in range(count)]


def shower_towel_layout(x, y, width, height, side, scale):
    """Schematic elevations: the wet-side grip rises from the dry rail level."""
    stroke=min(max(18*scale,1.6),width*.10)
    inset=min(max(55*scale,stroke),width*.22)
    near=x+inset if side=="left" else x+width-inset
    span=min(350*scale,width-2*inset)
    far=near+span if side=="left" else near-span
    grip=min(200*scale,height*.30)
    rail_y=max(y+grip+stroke,y+height-1000*scale)
    rail_y=min(rail_y,y+height-stroke)
    return near,far,rail_y,grip,stroke


def shower_glass_legend(kind="plain", colour="clear", treatment="none", thickness=None):
    finish = {"frosting": "frosted", "nr": "NR", "nano_coating": "nano coat",
              "ready_nano": "ready nano"}.get(treatment)
    words = [f"{float(thickness):g} mm" if thickness else "", colour,
             "fluted" if kind == "fluted" else "", finish or ""]
    if kind != "fluted" and not finish:
        words.append("toughened")
    return " ".join(part for part in words if part)


def render_shower_quote_svg(width_mm, height_mm, **kwargs):
    """Quote board: large front view and independently fitted mini views."""
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" font-family="Arial,sans-serif" viewBox="0 0 1100 520" width="1100" height="520" role="img" aria-label="Shower quote elevation, plan and side view">']
    parts.append('<rect width="1100" height="520" fill="white"/>')
    parts.append('<path d="M742 22V498 M756 259H1080" stroke="#d0dde4" stroke-width="1.4"/>')
    parts.append('<text x="16" y="30" font-family="Arial,sans-serif" font-size="22" font-weight="700" fill="#213748">Front elevation (mm)</text>')
    legend = shower_glass_legend(kwargs.get("glass_kind", "plain"), kwargs.get("glass_colour", "clear"),
                                  kwargs.get("glass_treatment", "none"), kwargs.get("glass_thickness_mm"))
    parts.append(f'<text x="725" y="30" text-anchor="end" font-family="Arial,sans-serif" '
                 f'font-size="17" fill="#3b5967" data-glass-legend="1">Glass: {escape(legend)}</text>')
    g = shower_geometry(width_mm,height_mm,**{k:v for k,v in kwargs.items() if k != "glass_thickness_mm"})
    notes = {"hinged": f"{g['hinge_side'].title()} hinge · opens {g['swing']}",
             "sliding": f"Slides {g['slide_direction']}", "fixed": "Fixed glazing",
             "folding": f"2 leaves stack {g['hinge_side']} · folds {g['swing']}"}
    side_note = (f"{g['return_width_mm']:,.0f} mm {g['return_side']} return" if g["return_width_mm"]
                 else ("Fixed glass above half wall" if g["half_wall"]["height_mm"] else "Glazing edge view"))
    for y,title,note in ((33,"TOP VIEW / PLAN",notes[g["operation"]]),(300,"SIDE VIEW",side_note)):
        parts.append(f'<text x="769" y="{y}" font-family="Arial,sans-serif" font-size="17" font-weight="700" fill="#213748">{escape(title)}</text>'
                     f'<text x="769" y="{y+20}" font-family="Arial,sans-serif" font-size="15" fill="#506575">{escape(note)}</text>')
    front_scale = min(460/float(width_mm),248/float(height_mm))
    front_w, front_h = float(width_mm)*front_scale, float(height_mm)*front_scale
    front_box = (320-front_w/2-50,316-front_h-36,front_w+160,front_h+126)
    rw, dw = g["return_width_mm"], g["door_width_mm"]
    fs=min(420/g["width_mm"],81/max(1,rw))
    if g["operation"]!="sliding":
        fs=min(fs,80/max(1,dw))
    span=g["width_mm"]*fs
    left=108 if rw and g["return_side"]=="left" else 21
    right=108 if rw and g["return_side"]=="right" else 21
    plan_box=(320-span/2-left,49,span+left+right,176)
    side_box=(47,40,552,246) if rw else (177,51,276,240)
    for name, x, y, width, height, bounds in (
        ("elevation", 10, 43, 718, 463, front_box),
        ("plan", 754, 59, 341, 193, plan_box),
        ("side", 754, 328, 341, 186, side_box),
    ):
        svg = render_shower_svg(width_mm, height_mm, view=name, transparent=True, board=True, **kwargs)
        x0,y0,bw,bh=bounds
        scale=min(width/bw,height/bh)
        tx,ty=x+(width-bw*scale)/2-x0*scale,y+(height-bh*scale)/2-y0*scale
        parts.append(f'<g data-quote-view="{name}" transform="translate({tx:.3f} {ty:.3f}) scale({scale:.5f})">'
                     f'{svg[svg.index(">")+1:-6]}</g>')
    return "".join(parts) + "</svg>"


def render_shower_svg(width_mm, height_mm, *, view="both", transparent=False, board=False, **kwargs):
    """Return self-contained responsive SVG; view is both (elevation and plan), elevation, plan, side or all."""
    if view not in ("elevation", "plan", "both", "side", "all"):
        raise ValueError("Invalid shower drawing view")
    if view == "all":
        import re
        parts = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1015 655" width="1015" height="655" role="img" data-shower-board="1" aria-label="Shower front, side and top plan">']
        for name,x,y,w,h in (("elevation",0,0,615,423),("side",558,16,455,325),("plan",120,424,775,226)):
            sub=render_shower_svg(width_mm,height_mm,view=name,transparent=transparent,**kwargs)
            start=sub.index(">")
            head=re.sub(r' (width|height)="[^"]+"','',sub[:start])
            tail=sub[start:]
            parts.append(f'{head} x="{x}" y="{y}" width="{w}" height="{h}" data-shower-view="{name}"{tail}')
        return "".join(parts)+"</svg>"
    from WEOS.factory.gate_engine import _svg_brick_hatch
    from WEOS.factory.geometry import casement_hinge_svg
    from WEOS.factory.window_handle_symbol import TOUCH_POCKET, TOUCH_HANDLE_REVISION, symbol_dimensions
    thickness=kwargs.pop("glass_thickness_mm", None)
    g = shower_geometry(width_mm, height_mm, **kwargs)
    glass_kind, glass_colour, treatment=(kwargs.get("glass_kind", "plain"), kwargs.get("glass_colour", "clear"),
                                        kwargs.get("glass_treatment", "none"))
    glass_note=shower_glass_legend(glass_kind, glass_colour, treatment, thickness)
    w, h = g["width_mm"], g["height_mm"]
    hw, hh, hx = (g["half_wall"][k] for k in ("width_mm", "height_mm", "x_mm"))
    rw = g["return_width_mm"]
    rr = g["return_side"] == "right"
    op = g["operation"]
    door_width = g["door_width_mm"]
    ink, slate, glass, wall, frame, action = (
        "#172b38", "#506575", "#e9f7fa", "#8b8378", "#364755", "#006977"
    )
    glass={"grey":"#c4d0d7","brown":"#e7d0b9","black":"#657583"}.get(kwargs.get("glass_colour"),glass)
    if kwargs.get("glass_treatment")=="frosting":
        glass={"grey":"#dbe3e8","brown":"#eee1d4","black":"#a3acb4"}.get(kwargs.get("glass_colour"),"#e9f2f3")
    frame={"matt_black":"#2e3740","brush_gold":"#997448","gold":"#a8814e","rose_gold":"#ac6c63","grey":"#6a7882"}.get(kwargs.get("frame_colour"),frame)
    glass_edge={"grey":"#657f8e","brown":"#997243","black":"#465865"}.get(glass_colour,"#4e8694")
    # Keep the finish as a subtle face tint rather than a solid dark beam.
    metal_fill="#"+"".join(f"{round(int(frame[i:i+2],16)*.17+255*.83):02x}" for i in (1,3,5))
    hardware={"black":"#2e3740","gold":"#a8814e","rose_gold":"#ac6c63","chrome_gloss":"#93a2ae","chrome_matt":"#83909b","ss_matt":"#7a8b98"}.get(kwargs.get("hardware_finish"),frame)
    profile_ink = "#151515"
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

    def component_dimensions(marks, floor):
        # Adjacent panes share the base datum. Stacked or very slim components
        # receive a separate outside rail wherever the printed labels would collide.
        rows = []
        for x, pw, width_mm, height_mm, part, name in sorted(marks, key=lambda m: (m[0], m[4]=="wall")):
            txt=f"{name} {mm(width_mm)} × {mm(height_mm)}"
            tx=x+pw/2
            tw=len(txt)*5.4+8
            interval=(tx-tw/2,tx+tw/2)
            j=next((i for i,row in enumerate(rows) if all(interval[1]+5 < lo or interval[0] > hi+5 for lo,hi in row)),len(rows))
            if j==len(rows):
                rows.append([])
            rows[j].append(interval)
            dy=floor+14+j*19
            a.append(f'<g data-shower-component="{part}">')
            dimension(x,dy,x+pw,dy)
            label(tx,dy+12,txt,size=9,strong=True,color=slate)
            a.append("</g>")

    def round_hardware(cx,cy,ww,hh,rx,part,fill,stroke=profile_ink,sw=.65):
        box(cx-ww/2,cy-hh/2,ww,hh,fill,stroke,sw,
            f'rx="{fmt(rx)}" data-part="{part}"')

    def pull(cx,cy,ph,scale,*,concealed=False,max_w=None):
        if concealed:
            _,_,rw,rh,rr,_=symbol_dimensions("touch")
            _,_,iw,ih,ir=TOUCH_POCKET
            hs=min(max(scale,.115),ph*.24/rh)
            xs=min(max(hs,.20),max_w/rw) if max_w else hs
            a.append(f'<g data-handle-symbol="touch" data-handle-revision="{TOUCH_HANDLE_REVISION}">')
            round_hardware(cx,cy,rw*xs,rh*hs,rr*xs,"concealed-handle-plate",hardware)
            round_hardware(cx,cy,iw*xs,ih*hs,ir*xs,"concealed-handle-pocket","#44545d",profile_ink,.45)
            a.append("</g>")
            return
        hh=min(165*max(scale,.11),ph*.26)
        pad=min(5.2,hh*.31)
        if not hh or not pad:
            return
        for yy in (cy-hh*.38,cy+hh*.38):
            round_hardware(cx,yy,pad,pad,pad*.5,"pull-mount",hardware)
        grip=pad*.52
        round_hardware(cx,cy,grip,hh,grip/2,"pull-grip",hardware)

    def towel_pull(x, y, pw, ph, side, scale):
        near,far,level,grip,thick=shower_towel_layout(x,y,pw,ph,side,scale)
        a.append('<g data-shower-towel="l" data-rail-mm="350" data-grip-mm="200" data-level-from-bottom-mm="1000">')
        box(near-thick/2,level-grip,thick,grip+thick/2,metal_fill,profile_ink,.65,
            f'rx="{fmt(thick/2)}" data-part="towel-handle-pull" data-towel-face="inside"')
        box(min(near,far)-thick/2,level-thick/2,abs(far-near)+thick,thick,hardware,profile_ink,.65,
            f'rx="{fmt(thick/2)}" data-part="towel-handle-rail" data-towel-face="outside"')
        a.append('</g>')

    def brick_wall(x,y,ww,hh,part,plan_wall=False):
        if min(ww,hh)<=0: return
        a.append(f'<g data-part="{part}" data-wall-bond="running">')
        step=.10 if plan_wall else .15
        _svg_brick_hatch(a, sx=lambda v:x+v*step, sy=lambda v:y+v*step,
                         x_mm=0,y_mm=0,w_mm=ww/step,h_mm=hh/step,
                         role=part,brick_l=145 if plan_wall else 180,brick_h=56 if plan_wall else 70)
        a.append('</g>')

    def glass_panel(x,y,ww,hh,part,edge_width=1.0):
        if min(ww,hh)<=0: return
        box(x,y,ww,hh,glass,glass_edge,edge_width,f'data-part="{part}"')
        if glass_kind=="fluted" and ww>=8 and hh>=8:
            gx=x+4
            while gx<x+ww-2:
                line(gx,y+1,gx,y+hh-1,glass_edge,.46,'stroke-opacity=".42" data-glass-flute="1"')
                gx+=5
        elif treatment=="frosting" and ww>=18 and hh>=16:
            # Short alternating hatch marks, kept entirely within the pane.
            yy=y+9
            while yy<y+hh-3:
                gx=x+7+(5 if int((yy-y)/10)%2 else 0)
                while gx<x+ww-5:
                    line(gx,yy,gx+3,yy-2,glass_edge,.45,'stroke-opacity=".48" data-frost-mark="1"')
                    gx+=13
                yy+=10

    def frame_segment(x,y,ww,hh,part):
        box(x,y,ww,hh,metal_fill,profile_ink,.65,f'data-part="{part}" data-cad-profile="1"')

    def plan_glass(x1,y1,x2,y2,part,profile=False):
        off=2.2 if profile else .9
        h_line=abs(y2-y1)<.01
        d1,d2=(0,off) if h_line else (off,0)
        box(min(x1,x2)-d1,min(y1,y2)-d2,abs(x2-x1)+2*d1,abs(y2-y1)+2*d2,
            metal_fill if profile else glass,profile_ink if profile else glass_edge,.7,f'data-part="{part}"')
        line(x1,y1,x2,y2,glass_edge,.6)

    elev = view in ("elevation", "both", "all")
    plan = view in ("plan", "both", "all")
    show_side = view == "side"
    yplan = 422 if elev else 0
    yside = yplan + (260 if plan else 0)
    full_h = yside + (320 if show_side else 0)
    a.append(f'<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Shower design; dimensions in millimetres" viewBox="0 0 650 {full_h}" width="650" height="{full_h}" font-family="Arial, sans-serif">')
    if not transparent:
        box(0,0,650,full_h,"white")


    if elev:
        if not board:
            label(20,25,"Front elevation","start",15,True)
        marks=[]
        hinge_blocks=[]
        scale=min(460/w,248/h)
        ow, oh = w*scale,h*scale
        x0, x1 = 320-ow/2,320+ow/2
        top, floor = 316-oh,316
        if not rw or rr:
            brick_wall(x0-16,top,16,oh,"left-wall")
        if not rw or not rr:
            brick_wall(x1,top,16,oh,"right-wall")
        if hw:
            wx=x0+hx*scale
            brick_wall(wx,floor-hh*scale,hw*scale,hh*scale,"half-wall")
            marks.append((wx,hw*scale,hw,hh,"wall","Wall"))
        for p in g["panels"]:
            if p["plane"] != "front":
                continue
            x=x0+p["x_mm"]*scale
            pw,ph=p["width_mm"]*scale,p["height_mm"]*scale
            y=floor-p["sill_mm"]*scale-ph
            bay_x,bay_w=x,pw
            folding_leaf=p["kind"]=="fold"
            door=p["kind"]=="door" or folding_leaf
            is_profile=bool(kwargs.get("profile"))
            leaf=g["hinged_leaf"] if p["kind"]=="door" else None
            if leaf:
                x+=leaf["side_inset_mm"]*scale
                y+=leaf["top_inset_mm"]*scale
                pw=leaf["width_mm"]*scale
                ph=leaf["height_mm"]*scale
            sliding_profile=is_profile and op in ("sliding","folding")
            face=min(kwargs.get("frame_face_mm",16)*scale,pw/4,ph/4) if is_profile else 0
            rail=min(kwargs.get("rail_face_mm",30)*scale,ph/5) if sliding_profile else face
            collar=min(kwargs.get("rail_collar_mm",14)*scale,rail*.9) if sliding_profile else 0
            if sliding_profile:
                bottom_gap=(kwargs.get("sliding_bottom_gap_mm",12) if door else kwargs.get("fixed_bottom_gap_mm",12))*scale
                floor_gap=min(bottom_gap,ph/8)
                # Do not push the bottom of an above-wall pane into the masonry.
                ph-=floor_gap
            if face:
                frame_segment(x,y+collar,pw,ph-2*collar,"door-profile" if leaf else ("fixed-profile" if not door else "panel-profile"))
            glass_panel(x+face,y+rail,pw-2*face,ph-2*rail,f'{p["kind"]}-glass')
            if sliding_profile and collar:
                for cy,part in ((y,"sliding-top-collar"),(y+ph-collar,"sliding-bottom-collar")):
                    frame_segment(x+face,cy,pw-2*face,collar,part)
                mitre=min(face,rail-collar)
                for sx,sy,cx,cy in ((1,1,x,y+collar),(-1,1,x+pw,y+collar),(1,-1,x,y+ph-collar),(-1,-1,x+pw,y+ph-collar)):
                    line(cx,cy,cx+sx*mitre,cy+sy*mitre,frame,.7,'data-shower-mitre="45"')
            if face and kwargs.get("mitred_leaf") and op!="sliding":
                for sx,sy,cx,cy in ((1,1,x,y),(-1,1,x+pw,y),(1,-1,x,y+ph),(-1,-1,x+pw,y+ph)):
                    line(cx,cy,cx+sx*face,cy+sy*face,frame,.8,'data-shower-mitre="45"')
            title="Leaf" if folding_leaf else ("Door" if door else "Fixed")
            marks.append((bay_x,bay_w,p["width_mm"],p["height_mm"],p["kind"],"Door bay" if leaf else title))
            if folding_leaf:
                # Meeting-side hardware is schematic; the vendor kit defines the final positions.
                mx=x0+(g["door_x_mm"]+g["door_width_mm"]/2)*scale
                if abs(x+pw-mx)<.5:
                    for frac in (.22,.52,.82):
                        a.append(casement_hinge_svg(mx,y+ph*frac,w=3.4,h=7.2,stroke=profile_ink,
                            stroke_width=.45,fill=hardware,extra_attrs='data-part="fold-hinge"'))
                hand=x+pw*.78 if g["hinge_side"]=="left" else x+pw*.22
                near_latch=(g["hinge_side"]=="left" and x>=mx-.5) or (g["hinge_side"]=="right" and x<mx-.5)
                if near_latch and kwargs.get("handle",True):
                    if kwargs.get("handle_style")=="towel":
                        towel_pull(x,y,pw,ph,"left" if g["hinge_side"]=="right" else "right",scale)
                    else:
                        pull(hand,y+ph*.60,ph,scale)
            elif door:
                if op == "hinged":
                    px=x0+g["hinge_x_mm"]*scale
                    if leaf and g["opening_frame_face_mm"]:
                        px+=g["opening_frame_face_mm"]*scale*(1 if g["hinge_side"]=="left" else -1)
                    count=min(max(int(kwargs.get("hinges",3)),1),12)
                    if is_profile:
                        height_mm=kwargs.get("hinge_height_mm",100)
                        leaf_mm=leaf["height_mm"] if leaf else p["height_mm"]
                        offsets=shower_hinge_top_offsets(leaf_mm,count,height_mm)
                        for offset in offsets:
                            hinge_blocks.append((px,y+(offset+height_mm/2)*scale,height_mm*scale,offset))
                    else:
                        hh_hinge=min(max(7.4,82*scale),ph*.50/max(1,count-1))
                        for i in range(count):
                            frac=.18+(i/max(1,count-1))*.64 if count>1 else .50
                            hinge_blocks.append((px,y+ph*frac,hh_hinge,None))
                    pull_side=kwargs.get("handle_side") or ("left" if g["hinge_side"]=="right" else "right")
                else:
                    pull_side=kwargs.get("handle_side") or ("right" if g["slide_direction"]=="left" else "left")
                concealed=op=="sliding" and is_profile and kwargs.get("handle_style")=="concealed"
                inset=max(face/2,min(pw/10,3.2)) if concealed else min(13,pw/4)
                hand=x+inset if pull_side=="left" else x+pw-inset
                if kwargs.get("handle",True):
                    if kwargs.get("handle_style")=="towel":
                        towel_pull(x,y,pw,ph,pull_side,scale)
                    else:
                        pull(hand,y+ph*.60,ph,scale,concealed=concealed,max_w=min(pw*.20,max(face,4.8)))
        if g["outer_frame_sides"] and op!="sliding":
            d=min((g["opening_frame_face_mm"] or 22)*scale,ow/8,oh/8)
            lf=fmt(top+g["outer_jambs_mm"]["left"]*scale)
            rf=fmt(top+g["outer_jambs_mm"]["right"]*scale)
            a.append(f'<path data-part="outer-frame" data-cad-profile="1" '
                     f'data-left-jamb-mm="{fmt(g["outer_jambs_mm"]["left"])}" data-right-jamb-mm="{fmt(g["outer_jambs_mm"]["right"])}" '
                     f'd="M {fmt(x0)} {lf} V {fmt(top)} H {fmt(x1)} V {rf} H {fmt(x1-d)} '
                     f'V {fmt(top+d)} H {fmt(x0+d)} V {lf} Z" fill="{metal_fill}" stroke="#171717" stroke-width=".8"/>')
        if g["outer_frame_sides"] and op!="sliding" and kwargs.get("mitred_chokhat"):
            line(x0,top,x0+d,top+d,ink,.65,'data-chokhat-mitre="45"')
            line(x1,top,x1-d,top+d,ink,.65,'data-chokhat-mitre="45"')
        if mj:=g["meeting_jamb"]:
            dx=x0+(g["door_x_mm"]+(g["door_width_mm"] if mj["side"]=="right" else 0))*scale
            face=mj["face_mm"]*scale
            frame_segment(dx-(face if mj["side"]=="right" else 0),
                          top+g["hinged_leaf"]["top_inset_mm"]*scale,face,mj["length_mm"]*scale,"meeting-chokhat")
        if op in ("sliding","folding"):
            track_h=kwargs.get("track_face_mm",45)*scale
            dx=x0+g["door_x_mm"]*scale if op=="folding" else x0
            tw=g["door_width_mm"]*scale if op=="folding" else ow
            frame_segment(dx,top-track_h,tw,track_h,"track")
            if op=="folding":
                d=22*scale
                for jamb_side in g["folding_jambs"]:
                    frame_segment(dx if jamb_side=="left" else dx+tw-d,top,d,oh,f"fold-jamb-{jamb_side}")
        line(x0-16,floor,x1+16,floor,"#9a8875",1)
        for px, py, hinge_h, offset in hinge_blocks:
            mark='data-part="hinge"'
            if offset is not None:
                mark+=f' data-hinge-from-leaf-top-mm="{fmt(offset)}"'
            a.append(casement_hinge_svg(px,py,w=min(5,hinge_h*.52),h=hinge_h,stroke=profile_ink,
                stroke_width=.65,fill=hardware,extra_attrs=mark))
        component_dimensions(marks,floor)
        dimension(x0,top-15,x1,top-15)
        label(320,top-24,f"{mm(w)} W",size=12,strong=True)
        dimension(x1+29,top,x1+29,floor)
        label(x1+36,(floor+top)/2,f"{mm(h)} H","start",12,True)
        if not board:
            label(320,413,glass_note,size=10,color=slate)

    if plan:
        if elev:
            line(20,yplan,630,yplan,"#d0dde4",1)
        if not board:
            label(20,yplan+25,"Top view / plan","start",15,True)
        scale=min(420/w,81/max(1,rw),80/max(1,door_width))
        if op=="sliding":
            scale=min(420/w,81/max(1,rw))
        ow=w*scale
        x0,x1=320-ow/2,320+ow/2
        ym=yplan+137
        if board:
            label(320,ym-53,"WET SIDE",size=10,strong=True,color=slate)
            label(320,ym+84,"DRY SIDE",size=10,strong=True,color=slate)
        else:
            label(20,ym-27,"WET SIDE","start",11,True,slate)
            label(20,ym+43,"DRY SIDE","start",11,True,slate)
        if not rw or rr:
            brick_wall(x0-17,ym-39,17,78,"left-side-wall",True)
        if not rw or not rr:
            brick_wall(x1,ym-39,17,78,"right-side-wall",True)
        if hw:
            brick_wall(x0+hx*scale,ym-7,hw*scale,14,"half-wall-plan",True)
        if rw:
            xr=x1 if rr else x0
            ry=ym-rw*scale
            plan_glass(xr,ym,xr,ry,"fixed-return",kwargs.get("profile"))
            xd=xr+18 if rr else xr-18
            dimension(xd,ry,xd,ym)
            label(xd+(8 if rr else -8),(ry+ym)/2,f"{mm(rw)}","start" if rr else "end",11,True)
        for p in g["panels"]:
            if p["plane"] == "front" and p["kind"] == "fixed":
                plan_glass(x0+p["x_mm"]*scale,ym,x0+(p["x_mm"]+p["width_mm"])*scale,ym,
                           "fixed-glass-plan",kwargs.get("profile"))
        if op != "fixed":
            dx=x0+g["door_x_mm"]*scale
            dw=door_width*scale
            leaf_spec=g["hinged_leaf"]
            closed_x=dx+(leaf_spec["side_inset_mm"]*scale if leaf_spec else 0)
            closed_width=leaf_spec["width_mm"]*scale if leaf_spec else dw
            line(closed_x,ym,closed_x+closed_width,ym,slate,2,'stroke-dasharray="6 4" data-position="closed"')
            if kwargs.get("handle",True) and kwargs.get("handle_style")=="towel" and op!="folding":
                side=kwargs.get("handle_side") or ("left" if (g["hinge_side"]=="right" if op=="hinged" else g["slide_direction"]=="right") else "right")
                near,far,*_=shower_towel_layout(closed_x,0,closed_width,1000*scale,side,scale)
                offset=max(3,36*scale)
                line(near,ym+offset,far,ym+offset,hardware,1.5,'data-towel-plan-face="outside"')
                line(near,ym-offset,near,ym+offset,profile_ink,1,'data-towel-plan-junction="1"')
                box(near-1.6,ym-offset-1.6,3.2,3.2,metal_fill,profile_ink,.5,'data-towel-plan-face="inside"')
            if op == "sliding":
                s=-1 if g["slide_direction"]=="left" else 1
                new_x=dx+s*g["nominal_slide_travel_mm"]*scale
                frame_segment(x0,ym-17,ow,6,"track-plane")
                plan_glass(new_x,ym-14,new_x+dw,ym-14,"sliding-glass-plan",kwargs.get("profile"))
                line(new_x,ym-14,new_x+dw,ym-14,action,1,'data-position="open"')
                if not board:
                    label(320,ym+40,f"Slides {g['slide_direction']}",size=12,strong=True,color=action)
            elif op=="folding":
                px=x0+g["hinge_x_mm"]*scale
                travel=1 if g["hinge_side"]=="left" else -1
                sign=1 if g["swing"]=="out" else -1
                leaf=dw/2
                projection=leaf*cos(radians(82))*travel
                middle_x, middle_y=px+projection,ym+sign*leaf*sin(radians(82))
                tip_x=px+2*projection
                frame_segment(dx,ym-3,dw,6,"fold-track-plan")
                for jamb_side in g["folding_jambs"]:
                    frame_segment(dx if jamb_side=="left" else dx+dw-3,ym-9,3,18,f"fold-jamb-plan-{jamb_side}")
                for xa,ya,xb,yb in ((px,ym,middle_x,middle_y),(middle_x,middle_y,tip_x,ym)):
                    line(xa,ya,xb,yb,action,2.3,'data-position="open" data-fold-leaf="1"')
                box(middle_x-1.7,middle_y-1.7,3.4,3.4,metal_fill,frame,.5,'data-part="fold-plan-hinge"')
                if not board:
                    label(320,yplan+226,f"2 leaves stack {g['hinge_side']} · folds {g['swing']}",size=12,strong=True,color=action)
            else:
                px=x0+g["hinge_x_mm"]*scale
                leaf_spec=g["hinged_leaf"]
                if leaf_spec:
                    insert=leaf_spec["side_inset_mm"]*scale
                    dw=leaf_spec["width_mm"]*scale
                    dx+=insert
                    px=dx if g["hinge_side"]=="left" else dx+dw
                    if mj:=g["meeting_jamb"]:
                        pos=dx-insert if mj["side"]=="left" else dx+dw+insert
                        face=mj["face_mm"]*scale
                        frame_segment(pos-(face if mj["side"]=="right" else 0),ym-5,face,10,"meeting-chokhat-plan")
                sign=1 if g["swing"]=="out" else -1
                leaf=dx if g["hinge_side"]=="right" else dx+dw
                end_y=ym+sign*dw
                sweep=int((g["hinge_side"]=="left") == (sign>0))
                plan_glass(px,ym,px,end_y,"hinged-glass-plan",kwargs.get("profile"))
                line(px,ym,px,end_y,action,1,'data-position="open"')
                a.append(f'<path data-part="swing-arc" d="M {fmt(leaf)} {fmt(ym)} A {fmt(dw)} {fmt(dw)} 0 0 {sweep} {fmt(px)} {fmt(end_y)}" stroke="{action}" stroke-width="1.6" fill="none"/>')
                if not board:
                    label(630,yplan+221,f"{g['hinge_side'].title()} hinge · swings {g['swing']}","end",12,True,action)
    if show_side:
        if yside:
            line(20,yside,630,yside,"#d0dde4",1)
        if not board:
            label(20,yside+25,"Side elevation","start",15,True)
        yfloor=yside+278
        scale=min(400/max(rw,1),206/h)
        sh=h*scale
        sw=rw*scale if rw else 20
        xx=320-sw/2
        yy=yfloor-sh
        if rw:
            f=min(kwargs.get("frame_face_mm",16)*scale,sw/8,sh/8) if kwargs.get("profile") else 0
            if f:
                frame_segment(xx,yy,sw,sh,"return-profile")
            glass_panel(xx+f,yy+f,sw-2*f,sh-2*f,"side-return")
            dimension(xx,yy-14,xx+sw,yy-14)
            label(320,yy-23,f"{mm(rw)} W",size=12,strong=True)
        elif hw:
            glass_panel(xx,yy,sw,(h-hh)*scale,"side-fixed-glass")
            brick_wall(xx,yfloor-hh*scale,sw,hh*scale,"side-half-wall")
            label(xx-12,yy+(h-hh)*scale/2,"Fixed","end",12)
            label(xx-12,yfloor-hh*scale/2,"Wall","end",12)
        else:
            glass_panel(xx,yy,sw,sh,"side-glass")
            label(xx-12,(yy+yfloor)/2,"Glass","end",12)
        line(xx-18,yfloor,xx+sw+18,yfloor,"#9a8875",1)
        dimension(xx+sw+25,yy,xx+sw+25,yfloor)
        label(xx+sw+32,(yy+yfloor)/2,f"{mm(h)} H","start",12,True)
    a.append("</svg>")
    return "".join(a)
