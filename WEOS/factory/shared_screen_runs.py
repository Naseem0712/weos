"""Nominal multi-side privacy screen planning. Never a verified fabrication geometry."""
from __future__ import annotations

import math
from xml.sax.saxutils import escape

from WEOS.factory.fmt import money_n


def build_runs(s, post, section, cut_row, framework_finish, louver_finish):
    runs=s["runs"]
    if not isinstance(runs,list) or not 1<=len(runs)<=30:
        raise ValueError("Enter 1–30 plot runs")
    pf=float(post.get("faceWidthMm") or post["widthMm"])
    groups=[]
    members=[]
    posts=[]
    hardware=[]
    extra=0
    missing=[]
    panel_count=blade_count=0
    area_mm2=total_length=max_height=0
    angle=x=y=0.0
    def num(v, label, *, minimum=0):
        try: n=float(v)
        except (TypeError,ValueError): raise ValueError(f"Enter {label}")
        if not math.isfinite(n) or n<minimum: raise ValueError(f"Enter valid {label}")
        return n
    def add(role,p,length,pieces,tag,run):
        row=cut_row(design_id=tag,bay_id=run,leaf_id=None,role=role,section=p,cut_mm=length,pcs=pieces,angles=(90,90),note="Nominal planning only; verify all deductions, joints, hardware and site dimensions before cutting")
        members.append((row,p))
    def items(rows,where,is_charge=False):
        nonlocal extra
        if not isinstance(rows,list) or len(rows)>100: raise ValueError("Limit hardware/charge rows to 100")
        for item in rows:
            name=str(item.get("name") or "").strip()
            if not name or len(name)>120: raise ValueError(f"Enter named item for {where}")
            count=num(item.get("qty"),"quantity",minimum=0.0001)
            rate=num(item.get("rate"),"rate")
            amount=money_n(count*rate)
            if is_charge: extra+=amount
            # Use existing hardware export table, including named project-specific charges.
            hardware.append({"name":name,"catalogueId":"screen_custom_"+str(len(hardware)+1),"qty":count,"unitRate":rate,"amount":amount,"qtyBasis":where,"panelId":where,"isCharge":is_charge})
    for i,r in enumerate(runs):
        length=num(r.get("lengthMm"),f"run {i+1} length",minimum=1)
        turn=num(abs(float(r.get("turnDeg") or 0)),"turn angle")
        if turn>180: raise ValueError("Turn must be between −180° and +180°")
        turn=float(r.get("turnDeg") or 0) if i<len(runs)-1 else 0
        panels=r.get("panels")
        if not isinstance(panels,list) or not 1<=len(panels)<=25 or panel_count+len(panels)>100: raise ValueError("Enter 1–25 panels per run (maximum 100 total)")
        clear=length-pf*(len(panels)+1)
        if clear<=0: raise ValueError(f"Run {i+1}: posts consume entire length")
        widths=[num(p["widthMm"],"clear panel width",minimum=1) if p.get("widthMm") not in (None,"") else None for p in panels]
        empty=widths.count(None); remainder=clear-sum(a for a in widths if a is not None)
        if empty:
            if remainder<=0: raise ValueError(f"Run {i+1}: panel widths exceed clear length")
            widths=[remainder/empty if a is None else a for a in widths]
        elif abs(remainder)>0.05: raise ValueError(f"Run {i+1}: panel clear widths must total {clear:g} mm")
        hts=[num(p.get("heightMm"),"panel height",minimum=1) for p in panels]
        # One shared nominal corner support; taller adjacent panels determine nominal height.
        if posts: posts[-1]=max(posts[-1],hts[0])
        else: posts.append(hts[0])
        posts.extend(max(hts[j],hts[j+1]) for j in range(len(hts)-1))
        posts.append(hts[-1])
        runid=f"R{i+1}"
        end_x=x+length*math.cos(math.radians(angle)); end_y=y+length*math.sin(math.radians(angle))
        group={"id":runid,"lengthMm":length,"turnDeg":turn,"start":[x,y],"end":[end_x,end_y],"panels":[]}
        px=pf
        for j,(p,pw,ph) in enumerate(zip(panels,widths,hts)):
            panelid=f"{runid}-P{j+1}"
            kind=p.get("type","fixed")
            if kind not in ("fixed","sliding"): raise ValueError("Panel must be fixed or sliding")
            gap=num(p.get("gapMm",s.get("targetGapMm",50)),"clear gap",minimum=0.0001)
            blade=section("louver",str(p.get("louverFinish") or louver_finish),p.get("louverSectionId"))
            rail=section("rail",framework_finish,p.get("railSectionId")) if p.get("includeRails",s.get("includeRails",True)) else None
            bf=float(blade.get("faceWidthMm") or blade["widthMm"])
            rf=float(rail.get("faceWidthMm") or rail["widthMm"]) if rail else 0
            ch=ph-2*rf
            if ch<bf: raise ValueError(f"{panelid}: rails and louvers do not fit height")
            count=max(1,math.floor((ch+gap)/(bf+gap)))
            margin=(ch-count*bf-(count-1)*gap)/2
            if margin < -1e-7: raise ValueError(f"{panelid}: infill does not fit")
            if rail: add("horizontal_rail",rail,pw,2,panelid,runid)
            add("horizontal_louver",blade,pw,count,panelid,runid)
            custom=p.get("hardware") or []
            if kind=="sliding":
                # Exact moving frame/track/roller scope is not inferred from a fixed screen.
                if not p.get("slidingScopeConfirmed") or not custom:
                    missing.append(f"{panelid}: enter and confirm complete sliding frame, track, rollers, guides, stops and related material/hardware costs")
            items(custom,panelid)
            items(p.get("charges") or [],panelid,True)
            # Nominal commercial area: half adjacent posts, full outside end posts.
            nominal_w=pw+pf+(pf/2 if j==0 else 0)+(pf/2 if j==len(panels)-1 else 0)
            area_mm2+=nominal_w*ph
            max_height=max(max_height,ph); panel_count+=1;blade_count+=count
            group["panels"].append({"id":panelid,"type":kind,"widthMm":pw,"heightMm":ph,"xMm":px,"gapMm":gap,"edgeGapMm":margin,"bladeCount":count,"louverFaceMm":bf,"railFaceMm":rf,"louverProfile":blade["name"],"railProfile":rail["name"] if rail else "No separate rails","louverFinish":blade["finish"],"hardware":[{k:a[k] for k in ("name","qty")} for a in custom],"charges":[{k:a[k] for k in ("name","qty")} for a in p.get("charges") or []]})
            px+=pw+pf
        groups.append(group)
        x,y=end_x,end_y; angle+=turn;total_length+=length
    closed=len(runs)>2 and math.hypot(x,y)<=0.1
    if closed:
        posts[0]=max(posts[0],posts[-1]);posts.pop()
    for i,ph in enumerate(posts): add("shared_post",post,ph,1,f"Post {i+1}",None)
    items(s.get("plotCharges") or [],"Plot",True)
    return {"runs":groups,"closedPlot":closed,"members":members,"postCount":len(posts),"panelCount":panel_count,"bladeCount":blade_count,"widthMm":total_length,"heightMm":max_height,"areaMm2":area_mm2,"hardware":hardware,"extra":money_n(extra),"missing":missing,"postFaceMm":pf}


def plot_svg(q):
    layout=q["screenLayout"]
    runs=layout["runs"]; pf=layout["postFaceMm"]
    coords=[r["start"] for r in runs]+[runs[-1]["end"]]
    minx=min(z[0] for z in coords);maxx=max(z[0] for z in coords)
    miny=min(z[1] for z in coords);maxy=max(z[1] for z in coords)
    # Plan is a separate scaled strip above independently labelled elevations.
    scale=min(620/max(maxx-minx,1),240/max(maxy-miny,1))
    def point(z): return (100+(z[0]-minx)*scale,90+(maxy-z[1])*scale)
    def txt(x,y,v,size=17):return f'<text x="{x}" y="{y}" font-size="{size}" fill="#333">{escape(str(v))}</text>'
    parts=[txt(25,30,"PLAN · nominal plot, verify corner joints")]
    for r in runs:
        x1,y1=point(r["start"]);x2,y2=point(r["end"])
        parts.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="#222" stroke-width="7"/>')
        parts.append(txt((x1+x2)/2,(y1+y2)/2-10,f'{r["id"]}: {r["lengthMm"]:g} mm / {r["turnDeg"]:+g}°'))
    top=400
    for r in runs:
        parts.append(txt(25,top,f'{r["id"]} ELEVATION · {r["lengthMm"]:g} mm'))
        ph=max(p["heightMm"] for p in r["panels"])
        escale=min(700/r["lengthMm"],170/ph)
        base=top+65+ph*escale
        for p in r["panels"]:
            x=25+p["xMm"]*escale; y=base-p["heightMm"]*escale; w=p["widthMm"]*escale; h=p["heightMm"]*escale
            parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="none" stroke="#555" stroke-width="2"/>')
            for j in range(p["bladeCount"]):
                by=y+(p["railFaceMm"]+p["edgeGapMm"]+j*(p["louverFaceMm"]+p["gapMm"]))*escale
                parts.append(f'<rect x="{x}" y="{by}" width="{w}" height="{p["louverFaceMm"]*escale}" fill="#aa966e"/>')
            parts.append(txt(x,y-8,p["id"]+" "+p["type"],14))
            parts.append(txt(x,base+20,f'{p["widthMm"]:g} × {p["heightMm"]:g} mm',12))
        top=base+60
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="820" height="{top}" viewBox="0 0 820 {top}">{"".join(parts)}</svg>'


def plot_rl_drawing(q):
    """Exact native vector projection of our authored (rect/line/text) plot SVG."""
    from xml.etree import ElementTree as ET
    from reportlab.graphics.shapes import Drawing, Rect, Line, String
    from reportlab.lib.colors import HexColor
    root=ET.fromstring(plot_svg(q))
    width,height=map(float,(root.attrib["width"],root.attrib["height"]))
    drawing=Drawing(width,height)
    def colour(v):return None if v in (None,"none") else HexColor(v)
    for e in root:
        a=e.attrib; t=e.tag.rsplit("}",1)[-1]
        if t=="rect":
            x,y,w,h=map(float,(a["x"],a["y"],a["width"],a["height"]))
            drawing.add(Rect(x,height-y-h,w,h,fillColor=colour(a.get("fill")),strokeColor=colour(a.get("stroke")),strokeWidth=float(a.get("stroke-width",0))))
        elif t=="line":
            drawing.add(Line(float(a["x1"]),height-float(a["y1"]),float(a["x2"]),height-float(a["y2"]),strokeColor=colour(a.get("stroke")),strokeWidth=float(a.get("stroke-width",1))))
        elif t=="text":
            drawing.add(String(float(a["x"]),height-float(a["y"]),e.text or "",fontSize=float(a.get("font-size",12)),fillColor=colour(a.get("fill"))))
    return drawing
