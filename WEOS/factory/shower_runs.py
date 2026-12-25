"""Explicit shower sides: one ordered panel run per physical wall plane."""
from collections.abc import Mapping
from html import escape
from math import cos, isfinite, pi, sin
from WEOS.factory.shower_geometry import shower_hinge_top_offsets, shower_glass_legend, shower_towel_layout

FRAMELESS_SLIDE_OVERLAP_MM = 50.8


def _dim(value, label, default=0, minimum=0):
    try:
        n=float(default if value in ("",None) else value)
    except (TypeError, ValueError):
        raise ValueError(f"Enter {label} in mm.") from None
    if not isfinite(n) or n<minimum or n>12000:
        raise ValueError(f"Enter valid {label} in mm.")
    return n


def _side(v, default):
    return v if v in ("left","right") else default


def normalize_shower_runs(cfg):
    raw=cfg.get("showerRuns")
    if not isinstance(raw,list) or len(raw) not in (1,2):
        raise ValueError("Set one side for a straight shower or two sides for an L shower.")
    if str(cfg.get("shape") or "").upper()=="U":
        raise ValueError("Use the U shower layout for three runs.")
    h=_dim(cfg.get("heightMm") or cfg.get("height"),"overall shower height",2000,1)
    runs=[]
    return_side=_side(cfg.get("returnSide"),"left")
    for i,item in enumerate(raw):
        name,wall=("Front","front") if not i else ("Return","return_a")
        if not isinstance(item,Mapping):
            raise ValueError(f"Configure the {name.lower()} shower side.")
        source=item.get("panels")
        if not isinstance(source,list) or not 1<=len(source)<=8 or any(not isinstance(p,Mapping) for p in source):
            raise ValueError(f"Add one to eight panels on the {name.lower()} side.")
        wall_side=_side(item.get("wallSide"),"left")
        wall_h=_dim(item.get("wallHeightMm"),"wall height")
        gap=_dim(item.get("bottomGapMm"),"glass clearance")
        if wall_h>=h or gap>=h:
            raise ValueError(f"Wall and glass clearance must be below the {name.lower()} height.")
        widths=[_dim(p.get("widthMm"),f"{name.lower()} panel {j+1} width",minimum=1) for j,p in enumerate(source)]
        width=sum(widths)
        wall_pane_i=0 if wall_side=="left" else len(source)-1
        wall_w=_dim(item.get("wallWidthMm"),"wall width",widths[wall_pane_i]) if wall_h else 0
        if wall_h and (not wall_w or wall_w>width):
            raise ValueError("Half-wall width must fit within its shower side.")
        start_wall=0 if wall_side=="left" else width-wall_w
        panels=[]
        x=0
        labels={"fix":"Fixed","sliding":"Sliding door","openable":"Hinged door"}
        for j,p in enumerate(source):
            role=p.get("role")
            if role not in labels:
                raise ValueError("Choose Fixed, Sliding or Hinged for every shower panel.")
            w=widths[j]
            rests_on=wall_h>0 and min(x+w,start_wall+wall_w)-max(x,start_wall)>1e-8
            if rests_on and role!="fix":
                raise ValueError(f"Only fixed glass may occupy the half-wall bay on the {name.lower()} side.")
            base=_dim(p.get("baseMm"),"height above floor",max(gap,wall_h if rests_on else 0))
            if rests_on and base<wall_h:
                raise ValueError("Raise the fixed glass to the top of the wall.")
            ph=_dim(p.get("heightMm"),"panel height",h-base,1)
            if ph+base>h+1e-7:
                raise ValueError(f"{name} panel {j+1} exceeds the overall shower height.")
            # Default door hardware anchors to the outside ends, at the corner
            # adjacent panels can meet without an artificial post.
            corner_right=(i==0 and return_side=="right") or (i==1 and return_side=="left")
            default_hinge="left" if (len(source)==1 and corner_right) or (len(source)>1 and j==0) else "right"
            default_slide=("right" if j==0 else "left") if len(source)>1 else ("left" if corner_right else "right")
            panels.append(dict(role=role,label=labels[role],widthMm=w,heightMm=ph,sillMm=base,xMm=x,wall=wall,
                               hingeSide=_side(p.get("hingeSide"),default_hinge) if role=="openable" else None,
                               direction=_side(p.get("direction"),default_slide) if role=="sliding" else None,
                               swing="in" if p.get("swing")=="in" or (not p.get("swing") and cfg.get("swingDirection")=="in") else "out"))
            x+=w
        sliders=[p for p in panels if p["role"]=="sliding"]
        track_count=_dim(item.get("trackCount"),"number of track lanes",len(sliders))
        if sliders and (track_count!=int(track_count) or not 1<=track_count<=8):
            raise ValueError("Enter a whole track count from 1 to 8 on a sliding side.")
        if not sliders:
            track_count=0
        track_p=next(iter(sliders),{})
        slider_heads=[p["sillMm"]+p["heightMm"] for p in sliders]
        if slider_heads and max(slider_heads)-min(slider_heads)>1e-7:
            raise ValueError(f"Sliding leaves sharing the {name.lower()} track need the same top height.")
        track_dir=track_p.get("direction")
        extension=_dim(item.get("trackExtensionMm"),"track extension",track_p.get("widthMm",0) if len(panels)==1 and sliders else 0)
        if extension and not sliders:
            raise ValueError("Add a sliding leaf before extending its track.")
        if len(panels)==1 and sliders and extension<=0:
            raise ValueError("A single wall-sliding leaf needs extra track beyond the opening.")
        if len(panels)==1 and sliders and extension < track_p["widthMm"]:
            raise ValueError("Extend a single wall-sliding track by at least the door width.")
        track_start=-extension if track_dir=="left" else 0
        track_end=width+(extension if track_dir=="right" else 0)
        for p in sliders:
            side=p["direction"]
            x,w=p["xMm"],p["widthMm"]
            p["slideTravelMm"]=min(w,max(0,(x-track_start) if side=="left" else (track_end-(x+w))))
            if p["slideTravelMm"]<=0:
                raise ValueError(f"A {name.lower()} sliding door cannot move {side} within its track. Change its direction or extend the track.")
        runs.append(dict(name=name,wall=wall,widthMm=width,wallWidthMm=wall_w,wallHeightMm=wall_h,
                         wallSide=wall_side,wallStartMm=start_wall if wall_h else None,bottomGapMm=gap,
                         trackLengthMm=width+extension if sliders else 0, trackExtensionMm=extension,trackCount=int(track_count),
                         trackDirection=track_dir,trackStartMm=track_start,
                         trackHeightMm=slider_heads[0] if slider_heads else None,panels=panels))
    return h,runs


def _frameless_slider_overlaps(panels):
    """Credit a same-run moving seam once, towards the door's parking bay."""
    used_seams=set()
    for index, pane in enumerate(panels):
        if pane["role"]!="sliding":
            continue
        step=-1 if pane["direction"]=="left" else 1
        other_index=index+step
        if not 0<=other_index<len(panels):
            continue
        other=panels[other_index]
        seam=min(index,other_index)
        if seam in used_seams or other["role"] not in ("fix","sliding"):
            continue
        if min(pane["sillMm"]+pane["heightMm"],other["sillMm"]+other["heightMm"]) <= max(pane["sillMm"],other["sillMm"]):
            continue
        overlap=FRAMELESS_SLIDE_OVERLAP_MM
        if other["widthMm"]<overlap:
            raise ValueError("The adjacent pane is too narrow for the 50.8 mm sliding glass overlap.")
        used_seams.add(seam)
        pane.update(glassOverlapMm=overlap, glassWidthMm=round(pane["widthMm"]+overlap,4),
                    glassXOffsetMm=-overlap if step<0 else 0)


def prepare_shower_run_members(cfg,q,runs,*,hinges,hinge_height):
    """One set's member spans. Excludes masonry, uses the same dimensions in the drawing and BOM."""
    framed=not q["frameless"]
    allow_outer=cfg.get("outerChokhat",framed) is True
    h=q["heightMm"]
    for i,run in enumerate(runs):
        panels=run["panels"]
        if not framed and cfg.get("showerOverlapV1") is True:
            _frameless_slider_overlaps(panels)
        slide=bool(run["trackLengthMm"])
        outer=allow_outer and not slide
        run["outerFrameMembers"]=[]
        run["outerChokhat"]=outer
        if outer:
            # Each run has its own top rail, but the adjoining glass corner
            # stays open between meeting doors (no vertical post through it).
            corner_end= ("right" if q["geometrySettings"]["return_side"]=="right" else "left") if i==0 else ("right" if q["geometrySettings"]["return_side"]=="left" else "left")
            sides=("left","right") if len(runs)==1 else tuple(s for s in ("left","right") if s!=corner_end)
            def end_panel(side):
                return panels[0 if side=="left" else -1]
            members=[dict(role="Head",lengthMm=run["widthMm"],ends="45° at jamb")]
            for side in sides:
                p=end_panel(side)
                sill=p["sillMm"] if run["wallSide"]==side and run["wallHeightMm"] else 0
                members.append(dict(role=side.title()+" jamb",lengthMm=h-sill,ends="45° at head",side=side,sillMm=sill))
            for j,(left,right) in enumerate(zip(panels,panels[1:])):
                if {left["role"],right["role"]}=={"openable","fix"}:
                    door=left if left["role"]=="openable" else right
                    members.append(dict(role="Fixed-to-door meeting jamb",lengthMm=door["heightMm"],
                                        ends="Verify head joint on site",xMm=right["xMm"],sillMm=door["sillMm"]))
            run["outerFrameMembers"]=members
        for p in panels:
            hinged=p["role"]=="openable"
            p["mitred"]=framed and p["role"] in ("fix","openable")
            # A 3-sided frame overlaps the leaf only on stiles actually present.
            # Corner meeting leaves deliberately omit the corner stile.
            left_border,right_border=p["xMm"],p["xMm"]+p["widthMm"]
            if outer:
                edges={0 if m.get("side")=="left" else run["widthMm"] if m.get("side")=="right" else m.get("xMm")
                       for m in run["outerFrameMembers"]}
                left_inset=10 if hinged and left_border in edges else 0
                right_inset=10 if hinged and right_border in edges else 0
            else:
                left_inset=right_inset=0
            floor_gap=max(0,10-p["sillMm"]) if framed and hinged else 0
            top_inset=10 if outer and framed and hinged and p["sillMm"]+p["heightMm"]==h else 0
            p["memberWidthMm"]=p.get("glassWidthMm",p["widthMm"])-left_inset-right_inset
            p["memberHeightMm"]=p["heightMm"]-floor_gap-top_inset
            p["drawXMm"]=left_border+left_inset+p.get("glassXOffsetMm",0)
            p["drawBaseMm"]=p["sillMm"]+floor_gap
            if min(p["memberWidthMm"],p["memberHeightMm"])<=0:
                raise ValueError("A shower panel is too small for the selected frame.")
            if hinged:
                p["hingeOffsetsMm"]=(shower_hinge_top_offsets(p["memberHeightMm"],hinges,hinge_height) if framed else
                   [p["memberHeightMm"]*(j+1)/(hinges+1)-hinge_height/2 for j in range(hinges)])
                if min(p["hingeOffsetsMm"])<0:
                    raise ValueError("The selected hinges do not fit the door.")


def validate_run_hinge_mounts(cfg,q,runs):
    if not q["frameless"] or cfg.get("hingeType")!="glass_to_glass":
        return
    for i,run in enumerate(runs):
        panels=run["panels"]
        corner=("right" if q["geometrySettings"]["return_side"]=="right" else "left") if i==0 else (
            "left" if q["geometrySettings"]["return_side"]=="right" else "right")
        for j,p in enumerate(panels):
            if p["role"]!="openable":
                continue
            side=p["hingeSide"]
            adjacent=j+(-1 if side=="left" else 1)
            native=0<=adjacent<len(panels)
            neighbor=panels[adjacent] if native else None
            if not native and len(runs)==2 and side==corner:
                other=runs[1-i]["panels"]
                neighbor=other[-1 if corner=="left" else 0]
            if not (neighbor and neighbor["role"]=="fix" and neighbor["sillMm"]<=p["sillMm"]
                    and neighbor["sillMm"]+neighbor["heightMm"]>=p["sillMm"]+p["heightMm"]):
                raise ValueError("Glass-to-glass hinges need a full-height fixed panel on the hinge side. Check the hinge side or choose wall-to-glass.")


_INK="#213748"
_AUX="#526b78"
_ACTION="#006d78"
_GLASS={"clear":"#e9f7fa","grey":"#c4d0d7","brown":"#e7d0b9","black":"#657583"}


def _line(x,y,a,b,*, ink=_INK, t=1, dash=False):
    return (f'<line x1="{x:.3f}" y1="{y:.3f}" x2="{a:.3f}" y2="{b:.3f}" stroke="{ink}" '
            f'stroke-width="{t}"'+(' stroke-dasharray="5 3"' if dash else "")+'/>')

def _rect(x,y,w,h,*, fill="none", stroke=_INK, t=1, rx=0):
    return (f'<rect x="{x:.3f}" y="{y:.3f}" width="{w:.3f}" height="{h:.3f}" rx="{rx:g}" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="{t}"/>')

def _text(x,y,s,*, size=15, anchor="middle", bold=False, ink=_INK):
    return (f'<text x="{x:.3f}" y="{y:.3f}" font-family="Arial,sans-serif" font-size="{size}" '
            f'text-anchor="{anchor}" font-weight="{700 if bold else 400}" fill="{ink}">{escape(str(s))}</text>')

def _dim_h(x,y,w,label):
    return (_line(x,y,x+w,y,ink=_AUX)+_line(x,y-4,x,y+4,ink=_AUX)+_line(x+w,y-4,x+w,y+4,ink=_AUX)
            +_text(x+w/2,y-5,label,ink=_AUX))

def _arrow(x,y,a,b):
    dx,dy=a-x,b-y
    l=max((dx*dx+dy*dy)**.5,1)
    ux,uy=dx/l,dy/l
    return (_line(x,y,a,b,ink=_ACTION,t=1.4)+_line(a,b,a-8*ux+4*uy,b-8*uy-4*ux,ink=_ACTION,t=1.4)
            +_line(a,b,a-8*ux-4*uy,b-8*uy+4*ux,ink=_ACTION,t=1.4))

def _mm(v):
    return f"{v:.0f} mm"


def _wall(x,y,w,h):
    parts=[_rect(x,y,w,h,fill="#eee7dc",stroke="#685d51")]
    for r in range(int(h//13)+1):
        j=y+r*13
        if r:
            parts.append(_line(x,j,x+w,j,ink="#b5a99a"))
        for c in range(int(w//24)+1):
            k=x+((12 if r%2 else 0)+c*24)
            if x<k<x+w:
                parts.append(_line(k,j,k,min(j+13,y+h),ink="#b5a99a"))
    return "".join(parts)


def _elevation(q, run, *, show_glass=True):
    from WEOS.factory.geometry import casement_hinge_svg

    parts=[]
    w,h=run["widthMm"],q["heightMm"]
    start=run["trackStartMm"]
    length=run["trackLengthMm"] or w
    track_end=start+length
    low=min(start,0)
    high=max(track_end,w)
    z=min(500/(high-low),310/h)
    origin=320-(high+low)*z/2
    floor=365
    top=floor-h*z
    glass=_GLASS.get(q.get("glassColour"),_GLASS["clear"])
    frosted=q.get("glassTreatment") in ("frosting","nr")
    if frosted and q.get("glassColour")=="clear":
        glass="#d8e7eb"
    face=max(16*z,2)
    parts.append(_text(20,25,run["name"]+" elevation",anchor="start",size=21,bold=True))
    if show_glass:
        parts.append(_text(620,24,shower_glass_legend(q["glassKind"],q["glassColour"],q["glassTreatment"],q["glassThicknessMm"]),
                           anchor="end",size=16,ink=_AUX))
    parts.append(_line(origin+low*z-8,floor,origin+high*z+8,floor,ink=_AUX))
    if run["wallHeightMm"]:
        x=origin+run["wallStartMm"]*z
        y=floor-run["wallHeightMm"]*z
        parts.append(_wall(x,y,run["wallWidthMm"]*z,run["wallHeightMm"]*z))
    for j,p in enumerate(run["panels"]):
        role=p["role"]
        x=origin+p["drawXMm"]*z
        ph=p["memberHeightMm"]*z
        pw=p["memberWidthMm"]*z
        y=floor-p["drawBaseMm"]*z-ph
        group=f'<g data-shower-run-pane="{j+1}" data-role="{role}">'
        parts.append(group+_rect(x,y,pw,ph,fill=glass))
        if q["glassKind"]=="fluted":
            for k in range(1,int(pw//8)+1):
                parts.append(_line(x+k*8,y+1,x+k*8,y+ph-1,ink="#9bbac4",t=0.6))
        if not q["frameless"] and min(pw,ph)>2*face:
            parts.append(_rect(x+face,y+face,pw-2*face,ph-2*face,t=0.8))
        if role=="openable":
            hx=x if p["hingeSide"]=="left" else x+pw
            for offset in p["hingeOffsetsMm"]:
                hy=y+offset*z
                hh=max(7,q["hingeHeightMm"]*z)
                ink={"gold":"#a78648","rose_gold":"#ad766c","black":"#252a2d"}.get(
                    q.get("geometrySettings",{}).get("hardware_finish"),"#506575")
                parts.append(casement_hinge_svg(hx,hy+hh/2,w=min(7,hh*.52),h=hh,stroke=ink,stroke_width=.8,
                    fill="#e3e8eb",extra_attrs=f'data-part="hinge" data-hinge-from-leaf-top-mm="{offset:g}"'))
        if q.get("integratedHandleProfile") and role=="sliding":
            # This pull is the full-height leading stile itself, not a part on the glass.
            edge=x+pw if p.get("direction")=="left" else x
            parts.append(f'<g data-integrated-handle="1">{_line(edge,y,edge,y+ph,ink="#44545d",t=1.4)}</g>')
        elif q.get("handle") and role!="fix" and pw>12:
            from WEOS.factory.window_handle_symbol import TOUCH_HANDLE_REVISION, TOUCH_POCKET, symbol_dimensions

            kind=str(q.get("handleType") or "").lower()
            name=str(q.get("handleName") or "").lower()
            if kind not in ("towel","concealed","pull"):
                kind="towel" if "towel" in name else "concealed" if any(v in name for v in ("touch","concealed","flush","recess")) else "pull"
            if kind=="concealed" and (q["frameless"] or role!="sliding"):
                kind="pull"
            latch_right=p.get("hingeSide")=="left" if role=="openable" else p.get("direction")=="left"
            side="right" if latch_right else "left"
            inset=min(pw/3,max(7,55*z))
            hx=x+pw-inset if latch_right else x+inset
            cy=y+ph*.53
            parts.append(f'<g data-part="shower-handle" data-handle-style="{kind}" data-handle-side="{side}">')
            if kind=="towel":
                near,far,level,grip,t=shower_towel_layout(x,y,pw,ph,side,z)
                parts.append('<g data-shower-towel="l" data-rail-mm="350" data-grip-mm="200" data-level-from-bottom-mm="1000">')
                parts.append('<g data-part="towel-handle-pull" data-towel-face="inside">'
                             +_rect(near-t/2,level-grip,t,grip+t/2,fill="#e3e8eb",rx=t/2)+'</g>')
                parts.append('<g data-part="towel-handle-rail" data-towel-face="outside">'
                             +_rect(min(near,far)-t/2,level-t/2,abs(far-near)+t,t,fill="#ffffff",rx=t/2)+'</g></g>')
            elif kind=="concealed":
                parts.append(f'<g data-handle-symbol="touch" data-handle-revision="{TOUCH_HANDLE_REVISION}">')
                px,py,w,h,rad,_=symbol_dimensions("touch")
                ox,oy,ow,oh,radius=TOUCH_POCKET
                hs=max(z,.15)
                parts.append(_rect(hx+px*hs,cy+py*hs,w*hs,h*hs,fill="#e3e8eb",rx=rad*hs))
                parts.append(_rect(hx+ox*hs,cy+oy*hs,ow*hs,oh*hs,fill="#44545d",rx=radius*hs))
                parts.append('</g>')
            else:
                span=max(9,min(ph*.2,30))
                parts.append(_rect(hx-2.5,cy-span/2,5,span,fill="#ffffff",rx=2))
                parts.append(_line(hx-1,cy-span/2+3,hx-1,cy+span/2-3,ink="#506575",t=.65))
            parts.append('</g>')
        if role=="sliding" and pw>30:
            mid=x+pw/2
            toward=1 if p["direction"]=="right" else -1
            parts.append(_arrow(mid-toward*15,y+ph*.38,mid+toward*15,y+ph*.38))
        parts.append('</g>')
        bay_x=origin+p["xMm"]*z
        bay_w=p["widthMm"]*z
        label_row=390 if j%2==0 else 432
        parts.append(_dim_h(bay_x,label_row,bay_w,_mm(p["widthMm"])))
        mode={"fix":"Fix","openable":"Hinged","sliding":"Slide"}[role]
        parts.append(_text(bay_x+bay_w/2,label_row+17,f"{mode} · {_mm(p['heightMm'])}",size=15))
        if p.get("glassOverlapMm"):
            note=f"Glass {p['glassWidthMm']:g} mm"
            parts.append(_text(bay_x+bay_w/2,label_row+32,note,size=13,ink=_AUX))
    for pane in run["panels"]:
        if pane.get("glassOverlapMm"):
            edge=pane["drawXMm"]+(pane["glassWidthMm"] if pane["glassXOffsetMm"]==0 else 0)
            x=origin+edge*z
            y=floor-pane["drawBaseMm"]*z
            parts.append(_line(x,y-pane["memberHeightMm"]*z,x,y,ink=_ACTION,dash=True))
    if run["outerChokhat"]:
        for m in run["outerFrameMembers"]:
            if m["role"]=="Head":
                parts.append(_rect(origin,top-face,w*z,face,fill="#ffffff"))
            else:
                jamb_x=origin+(m["xMm"] if "xMm" in m else (0 if m["side"]=="left" else w))*z
                sill=m["sillMm"]
                jy=floor-(sill+m["lengthMm"])*z
                parts.append(_rect(jamb_x-face/2,jy,face,m["lengthMm"]*z,fill="#ffffff"))
    if run["trackLengthMm"]:
        tx=origin+start*z
        track_y=floor-run["trackHeightMm"]*z
        parts.append(_rect(tx,track_y-7,length*z,7,fill="#e3e8eb"))
        if run["trackExtensionMm"]:
            parts.append(_dim_h(tx,min(track_y-11,top-11),length*z,f"Track {_mm(length)}"))
    right=origin+high*z+12
    parts.append(_line(right,top,right,floor,ink=_AUX)+_line(right-4,top,right+4,top,ink=_AUX)
                 +_line(right-4,floor,right+4,floor,ink=_AUX)+_text(right+5,(top+floor)/2,_mm(h),anchor="start",size=13))
    if len(run["panels"])>1:
        parts.append(_dim_h(origin,480,w*z,f"Total {_mm(w)}"))
    if run["wallHeightMm"]:
        parts.append(_text(320,494,f"Existing wall {_mm(run['wallWidthMm'])} × {_mm(run['wallHeightMm'])}",size=12,ink=_AUX))
    return "".join(parts)


def _plan(q,runs, *, compact=False):
    """Projection: for both handed layouts adjacent sides share the exact same corner."""
    parts=[_text(20,25,"Top view / plan",anchor="start",size=21,bold=True)]
    f=runs[0]
    r=runs[1] if len(runs)>1 else None
    right=q["geometrySettings"]["return_side"]=="right"
    x0=min(f["trackStartMm"],0)
    x1=max(f["trackStartMm"]+f["trackLengthMm"],f["widthMm"])
    max_front_door=max((p["widthMm"] for p in f["panels"] if p["role"]=="openable"),default=0)
    max_return_door=max((p["widthMm"] for p in r["panels"] if p["role"]=="openable"),default=0) if r else 0
    x0-=max_return_door
    x1+=max_return_door
    if r:
        y0=min(0,r["trackStartMm"] if right else r["widthMm"]-(r["trackStartMm"]+r["trackLengthMm"]))
        y1=max(r["widthMm"],r["trackStartMm"]+r["trackLengthMm"] if right else r["widthMm"]-r["trackStartMm"])
    else:
        y0=y1=0
    y0=min(y0,-max_front_door)
    y1=max(y1,max_front_door)
    z=min(450/max(x1-x0,1),325/max(y1-y0,1))
    left=320-(x0+x1)*z/2
    baseline=248-(y0+y1)*z/2
    corner=left+(f["widthMm"] if right else 0)*z
    def xy(first,d,offset=0):
        return (left+d*z,baseline+offset*z) if first else (
            corner+offset*z,baseline+(d if right else (r["widthMm"]-d))*z)
    for k,run in enumerate(runs):
        first=k==0
        if run["trackLengthMm"]:
            a=xy(first,run["trackStartMm"])
            b=xy(first,run["trackStartMm"]+run["trackLengthMm"])
            parts.append(_line(*a,*b,ink="#b6c9d2",t=9))
        if run["wallHeightMm"]:
            a=xy(first,run["wallStartMm"])
            b=xy(first,run["wallStartMm"]+run["wallWidthMm"])
            parts.append(_line(*a,*b,ink="#a48e71",t=11))
        for p in run["panels"]:
            s=p["xMm"]; e=s+p["widthMm"]
            a=xy(first,s)
            b=xy(first,e)
            role=p["role"]
            if p.get("glassOverlapMm"):
                start=s+p["glassXOffsetMm"]
                glass_line=(xy(first,start,-10),xy(first,start+p["glassWidthMm"],-10))
                parts.append(_line(*glass_line[0],*glass_line[1],ink=_ACTION,t=3))
            else:
                parts.append(_line(*a,*b,ink=_INK if role=="fix" else _ACTION,t=3))
            style=str(q.get("handleType") or "").lower()
            towel=style=="towel" or (style not in ("pull","concealed","integrated") and "towel" in str(q.get("handleName") or "").lower())
            if q.get("handle") and towel and role!="fix":
                latch_right=p.get("hingeSide")=="left" if role=="openable" else p.get("direction")=="left"
                near,far,*_=shower_towel_layout(s,0,e-s,2100,"right" if latch_right else "left",1)
                wet=1 if first else (-1 if right else 1)
                # Dry rail spans along the outside face; the wet grip reads as its end in plan.
                offset=max(35,3.5/z)
                joint=xy(first,near,-wet*offset)
                inner=xy(first,near,wet*offset)
                parts.append('<g data-towel-plan-face="outside">'+_line(*joint,*xy(first,far,-wet*offset),ink=_AUX,t=2)+'</g>')
                parts.append(_line(*joint,*inner,ink=_AUX,t=1))
                parts.append('<g data-towel-plan-face="inside">'+_rect(inner[0]-1.6,inner[1]-1.6,3.2,3.2,fill="#e3e8eb")+'</g>')
            if role=="sliding":
                middle=(s+e)/2
                d=p["slideTravelMm"]*(1 if p["direction"]=="right" else -1)
                # Arrow only; don't suggest rails cross the 90° corner.
                parts.append(_arrow(*xy(first,middle,-24),*xy(first,middle+d,-24)))
            if role=="openable":
                hl=p["hingeSide"]=="left"
                hinge=s if hl else e
                w=p["widthMm"]
                wet_step=1 if first else (-1 if right else 1)
                end_offset=w*wet_step*(1 if p["swing"]=="in" else -1)
                hx,hy=xy(first,hinge)
                tip=xy(first,hinge,end_offset)
                # Line-segment approximation of a quarter-circle, so SVG
                # and the native quote-PDF renderer agree even in a return.
                points=[b if hl else a]
                for n in range(1,17):
                    angle=n*pi/32
                    points.append(xy(first,hinge+(w if hl else -w)*cos(angle),
                                     end_offset*sin(angle)))
                points.append(tip)
                for pa,pb in zip(points,points[1:]):
                    parts.append(_line(*pa,*pb,ink=_ACTION,t=0.7))
                parts.append(_line(hx,hy,*tip,ink=_ACTION,dash=True))
    if not compact:
        front_note="Front "+_mm(f["widthMm"])
        if r: front_note+="  /  Return "+_mm(r["widthMm"])
        parts.append(_text(320,458,front_note,bold=True))
        if any(run["trackLengthMm"] for run in runs):
            parts.append(_text(320,481,"Tracks: "+"  /  ".join(f"{run['name']} {run['trackCount']}× {_mm(run['trackLengthMm'])}" for run in runs if run["trackLengthMm"]),size=14))
    return "".join(parts)


def render_shower_runs_svg(q,*,for_pdf=False,cad_preview=False):
    if cad_preview:
        q={**q,"geometrySettings":{**q.get("geometrySettings",{}),"hardware_finish":"silver"}}
    runs=q["showerRuns"]
    if len(runs)>1:
        side=_elevation(q,runs[1],show_glass=False)
    else:
        side=_text(20,25,"Side view",anchor="start",size=21,bold=True)
        side+=_rect(318,69,4,261,fill=_GLASS.get(q["glassColour"],_GLASS["clear"]))
        side+=_text(339,210,_mm(q["heightMm"]),anchor="start")
        side+=_text(320,438,"Straight shower · glazing edge")
    elevation=_elevation(q,runs[0])
    plan=_plan(q,runs,compact=not for_pdf)
    if for_pdf:
        parts=['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1100 520" width="1100" height="520" role="img" aria-label="Shower quote elevation, plan and side view">',
               _rect(0,0,1100,520,fill="white",stroke="none"),_line(700,16,700,503,ink="#d1dee5"),
               _line(711,260,1082,260,ink="#d1dee5")]
        for kind,tx,ty,z,body in (("elevation",1,3,1,elevation),("plan",721,1,.50,plan),("side",721,265,.50,side)):
            parts.append(f'<g data-quote-view="{kind}" transform="translate({tx} {ty}) scale({z})">{body}</g>')
    else:
        parts=['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 765" width="1280" height="765" role="img" data-shower-board="1" aria-label="Shower front, side and top plan">',
               _line(640,16,640,494,ink="#d1dee5"),_line(380,509,900,509,ink="#d1dee5")]
        # Reserve separate viewports for both elevations and the plan. Their
        # dimension labels are part of the views; never overlay their boxes.
        for kind,x,y,w,h,body in (("elevation",10,4,620,492,elevation),("side",650,4,620,492,side),
                                  ("plan",425,520,430,235,plan)):
            parts.append(f'<svg x="{x}" y="{y}" width="{w}" height="{h}" viewBox="0 0 640 508" data-shower-view="{kind}">{body}</svg>')
    return "".join(parts)+"</svg>"
