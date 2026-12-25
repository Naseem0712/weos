"""Shared screen CAD sheets: one vector scene for live SVG and native PDF.

Nominal outside geometry only. No cutting/fixing dimensions beyond verified
inputs. Detail insets are schematic, not a structural drawing.
"""
from __future__ import annotations

from html import escape
import math

INK="#173044"
DIM="#256078"
FRAME="#303b41"
WOOD="#ad8056"
PAPER="#ffffff"
HOLD="#8a2d22"
WIDTH=1000
HEIGHT=720

def fmt(v):
    return f"{float(v):.2f}".rstrip("0").rstrip(".")

class Scene:
    def __init__(self,title):
        self.title=title
        self.items=[]
        self.rect(0,0,WIDTH,HEIGHT,PAPER,PAPER,0)
        self.text(28,35,title,24,INK)
        self.text(28,59,"NOMINAL DESIGN · dimensions mm · fabrication/site verification HOLD",16,HOLD)
    def line(self,x,y,x2,y2,colour=INK,sw=1.6):
        self.items.append(("line",dict(x1=x,y1=y,x2=x2,y2=y2,stroke=colour,**{"stroke-width":sw})))
    def rect(self,x,y,w,h,fill="none",stroke=INK,sw=1.5):
        if w<=0 or h<=0:return
        self.items.append(("rect",dict(x=x,y=y,width=w,height=h,fill=fill,stroke=stroke,**{"stroke-width":sw})))
    def text(self,x,y,value,size=16,colour=INK,anchor="start"):
        self.items.append(("text",dict(x=x,y=y,fill=colour,**{"font-size":size,"text-anchor":anchor}),str(value)))
    def hdim(self,x1,x2,y,feature_y,label,size=16):
        for x in (x1,x2):
            self.line(x,feature_y,x,y+7,DIM,1)
            self.line(x-5,y+5,x+5,y-5,DIM,1.5)
        self.line(x1,y,x2,y,DIM,1)
        self.text((x1+x2)/2,y-6,label,size,DIM,"middle")
    def vdim(self,y1,y2,x,feature_x,label,size=16):
        for y in (y1,y2):
            self.line(feature_x,y,x-7,y,DIM,1)
            self.line(x-5,y+5,x+5,y-5,DIM,1.5)
        self.line(x,y1,x,y2,DIM,1)
        self.text(x-8,(y1+y2)/2,label,size,DIM,"end")
    def svg_fragment(self,dy=0):
        out=[]
        for tag,a,*tail in self.items:
            attrs=dict(a)
            for k in ("y","y1","y2"):
                if k in attrs:attrs[k]+=dy
            line=" ".join(f'{key}="{escape(str(v),quote=True)}"' for key,v in attrs.items())
            out.append(f"<{tag} {line}>{escape(tail[0])}</{tag}>" if tail else f"<{tag} {line}/>")
        return "".join(out)


def _panel_data(q):
    d=q["screenLayout"];spec=q["screenSpec"]
    if d.get("runs"): return d["runs"]
    p=d["postFaceMm"];w=d["clearBayWidthMm"]
    return [{"id":"R1","lengthMm":q["widthMm"],"turnDeg":0,"start":[0,0],"end":[q["widthMm"],0],
             "panels":[{"id":f"R1-P{i+1}","type":"fixed","widthMm":w,"heightMm":q["heightMm"],"xMm":p+i*(p+w),
                        "gapMm":d["gapMm"],"edgeGapMm":d["edgeGapMm"],"bladeCount":d["louverCountPerBay"],
                        "louverFaceMm":d["louverFaceMm"],"railFaceMm":d["railFaceMm"],
                        "louverProfile":spec["louverProfile"],"railProfile":spec["railProfile"],"louverFinish":spec["louverFinish"]}
                       for i in range(d["bayCount"])]}]

def _section_label(q,name):
    # Snapshot from the same actual structural SKU selected in the saved design.
    # No catalogue lookup/fuzzy substitution or invented thickness.
    for p in (q.get("fabricationProfiles") or {}).values():
        if p.get("name") != name: continue
        face=p.get("faceWidthMm") or p.get("widthMm")
        depth=p.get("depthMm") or p.get("heightMm")
        wall=p.get("thicknessMm") or p.get("wallThicknessMm")
        if face and depth and wall:
            return f"{fmt(face)} face × {fmt(depth)} depth × {fmt(wall)} wall mm"
    return name
def _swatch(name):
    low=str(name).casefold()
    return FRAME if "black" in low else WOOD if any(t in low for t in ("teak","wood")) else "#d5d5d5" if "white" in low else "#75838b"

def _elevation(s,run,q,*,top=145,base=360):
    pf=q["screenLayout"]["postFaceMm"]
    panels=run["panels"];maxh=max(p["heightMm"] for p in panels)
    scale=min(790/run["lengthMm"],(base-top)/maxh)
    left=155;right=left+run["lengthMm"]*scale
    highest=base-maxh*scale
    frame="#f4f4f4" if q.get("cadPreview") else _swatch(q["screenSpec"]["frameworkFinish"])
    edge=INK if q.get("cadPreview") else frame
    s.hdim(left,right,highest-43,highest,f"Overall {fmt(run['lengthMm'])}",21)
    s.vdim(highest,base,left-14,left,f"H {fmt(maxh)}",16)
    for i,p in enumerate(panels):
        x=left+p["xMm"]*scale;y=base-p["heightMm"]*scale
        ww=p["widthMm"]*scale;hh=p["heightMm"]*scale
        ph=max(p["heightMm"],panels[i-1]["heightMm"] if i else 0)
        s.rect(x-pf*scale,base-ph*scale,pf*scale,ph*scale,frame,edge)
        r=p["railFaceMm"]*scale;b=p["louverFaceMm"]*scale
        if r:s.rect(x,y,ww,r,frame,edge);s.rect(x,base-r,ww,r,frame,edge)
        for j in range(p["bladeCount"]):
            yy=y+(p["railFaceMm"]+p["edgeGapMm"]+j*(p["louverFaceMm"]+p["gapMm"]))*scale
            s.rect(x,yy,ww,b,("#f4f4f4" if q.get("cadPreview") else _swatch(p["louverFinish"])),INK,0.65)
        if ww>=80:
            s.hdim(x,x+ww,base+37,base,fmt(p["widthMm"]),15)
            s.text(x+ww/2,base+59,p["id"],15,INK,"middle")
        # Tiny tightly packed bays are numbered by the separate detail sheets.
        if ww>=125 and p["heightMm"]!=maxh:
            s.text(x+ww/2,y-6,f"H {fmt(p['heightMm'])}",14,INK,"middle")
    last=panels[-1];s.rect(right-pf*scale,base-last["heightMm"]*scale,pf*scale,last["heightMm"]*scale,frame,edge)
    if len(panels)>0:s.text(28,base+84,"Clear widths are between adjacent post faces. Individual panel sheets include size, gap and profile callouts.",15)
    return base+105

def _fixing(s,q,y):
    spec=q["screenSpec"]
    s.text(28,y,"FIXING SECTION · schematic only",19)
    # Symbolic supporting member, flange plate and anchor lines; deliberately
    # no hole positions or anchor spacing dimension.
    x=48; yy=y+28
    s.rect(x+39,yy,58,84,"#d8e0e3",INK)
    s.rect(x,yy+84,136,10,"#b2b9bd",INK)
    s.line(x-10,yy+108,x+150,yy+108,INK,2)
    s.line(x+17,yy+94,x+17,yy+134,DIM,2);s.line(x+119,yy+94,x+119,yy+134,DIM,2)
    s.line(x+97,yy+40,222,yy+15,DIM)
    s.text(226,yy+19,f"Post: {_section_label(q,spec['postProfile'])}",17)
    s.line(x+136,yy+89,222,yy+62,DIM)
    s.text(226,yy+65,spec["plate"],17)
    s.line(x+119,yy+128,222,yy+109,DIM)
    s.text(226,yy+113,f"{spec['anchorsPerPost']} × {spec['anchor']} per support",17)
    s.text(226,yy+139,"Hole spacing / welds / anchorage not specified; verify structurally.",15,HOLD)

def _detail(s,p,q,x,y,w):
    s.text(x,y,p["id"]+" — "+p["type"].upper(),19)
    # Enlarged elevation of same bay, aspect-preserving.
    ph=p["heightMm"];pw=p["widthMm"];scale=min((w-115)/pw,160/ph)
    x0=x+100;y0=y+44;ww=pw*scale;hh=ph*scale
    s.rect(x0,y0,ww,hh,"none",INK)
    r=p["railFaceMm"]*scale
    if r:
        frame,edge=("#f4f4f4",INK) if q.get("cadPreview") else (FRAME,FRAME)
        s.rect(x0,y0,ww,r,frame,edge);s.rect(x0,y0+hh-r,ww,r,frame,edge)
    for j in range(p["bladeCount"]):
        by=y0+(p["railFaceMm"]+p["edgeGapMm"]+j*(p["louverFaceMm"]+p["gapMm"]))*scale
        s.rect(x0,by,ww,p["louverFaceMm"]*scale,("#f4f4f4" if q.get("cadPreview") else _swatch(p["louverFinish"])),INK,0.6)
    s.hdim(x0,x0+ww,y0+hh+25,y0+hh,f"Clear W {fmt(pw)}",16)
    s.vdim(y0,y0+hh,x0-10,x0,f"H {fmt(ph)}",15)
    yy=y+248
    s.text(x,yy,"LOUVER DETAIL · enlarged",17)
    # Two actual faces and one actual open gap, relative scaling preserved.
    bf=p["louverFaceMm"];gap=p["gapMm"];eg=p["edgeGapMm"];scale=min(1.2,100/max(2*bf+gap,1))
    bx=x+95;by=yy+15;bw=120;bh=bf*scale;gh=gap*scale
    s.rect(bx,by,bw,bh,("#f4f4f4" if q.get("cadPreview") else _swatch(p["louverFinish"])),INK)
    s.rect(bx,by+bh+gh,bw,bh,("#f4f4f4" if q.get("cadPreview") else _swatch(p["louverFinish"])),INK)
    s.vdim(by,by+bh,bx-7,bx,f"Face {fmt(bf)}",15)
    s.vdim(by+bh,by+bh+gh,bx+bw+18,bx+bw,f"Gap {fmt(gap)}",15)
    s.text(x,yy+135,f"Edge clearance (each): {fmt(eg)} mm",15)
    s.text(x,yy+156,f"Louver: {_section_label(q,p['louverProfile'])}",15)
    s.text(x,yy+177,f"Rail: {_section_label(q,p['railProfile'])}",15)
    s.text(x,yy+198,f"Finish: {p['louverFinish']}",15)
    if p["type"]=="sliding":s.text(x,yy+220,"Slide frame / overlap / movement / hardware HOLD",14,HOLD)

def cad_scenes(q):
    runs=_panel_data(q);spec=q["screenSpec"];plot=bool(q["screenLayout"].get("runs"))
    out=[]
    if plot:
        sheet=Scene("MULTI-SIDE SCREEN — PLAN")
        coords=[r["start"] for r in runs]+[runs[-1]["end"]]
        minx=min(z[0] for z in coords);maxx=max(z[0] for z in coords)
        miny=min(z[1] for z in coords);maxy=max(z[1] for z in coords)
        scale=min(690/max(maxx-minx,1),360/max(maxy-miny,1))
        def point(z):return 150+(z[0]-minx)*scale,120+(maxy-z[1])*scale
        for r in runs:
            x1,y1=point(r["start"]);x2,y2=point(r["end"])
            sheet.line(x1,y1,x2,y2,FRAME,6)
            sheet.rect(x1-5,y1-5,10,10,INK,INK,0);sheet.rect(x2-5,y2-5,10,10,INK,INK,0)
            dx,dy=x2-x1,y2-y1
            length=max(math.hypot(dx,dy),1)
            nx,ny=dy/length,-dx/length
            # Pull text off the run line; vertical and diagonal turns use
            # an outside anchored label, avoiding line/label crossings.
            ax=(x1+x2)/2+nx*23;ay=(y1+y2)/2+ny*23
            anchor="end" if nx<-.3 else "start" if nx>.3 else "middle"
            label=f"{r['id']} {fmt(r['lengthMm'])} / {r['turnDeg']:+g}°" if length>=90 else r["id"]
            sheet.text(ax,ay,label,16,DIM,anchor)
        sheet.text(28,515,"Run dimensions / signed turns to next segment (+ left, − right)",18)
        for i,r in enumerate(runs):
            col=i//7;row=i%7
            if col>=3:break
            sheet.text(30+col*320,545+row*20,f"{r['id']}: {fmt(r['lengthMm'])} mm · {r['turnDeg']:+g}°",16)
        out.append(sheet)
        if len(runs)>21:
            schedule=Scene("PLOT RUN SCHEDULE — continuation")
            schedule.text(28,95,"Run dimensions / signed turns (+ left, − right)",20)
            for i,r in enumerate(runs[21:]):
                schedule.text(28,130+27*i,f"{r['id']}: {fmt(r['lengthMm'])} mm · {r['turnDeg']:+g}°",19)
            out.append(schedule)
    for run in runs:
        sheet=Scene(f"{run['id']} ELEVATION — {'MULTI-SIDE' if plot else 'STRAIGHT'} SCREEN")
        _elevation(sheet,run,q)
        # Explicit full section dimensions are read from approved catalogue names.
        sheet.text(28,484,f"Shared post: {_section_label(q,spec['postProfile'])} · {spec['frameworkFinish']}",18)
        if not plot:
            p=run["panels"][0]
            sheet.text(28,510,f"Louver: {_section_label(q,p['louverProfile'])} · Clear gap {fmt(p['gapMm'])} mm",18)
            sheet.text(28,537,f"Rail: {_section_label(q,p['railProfile'])} · Edge clearance {fmt(p['edgeGapMm'])} mm",17)
            sheet.text(28,570,f"Representative bay: {fmt(p['widthMm'])} × {fmt(p['heightMm'])} mm · {len(run['panels'])} equal bays",18)
            sheet.text(28,601,f"{q['wallPostCount']} shared posts; {spec['plate']}; {spec['anchorsPerPost']} × {spec['anchor']} per support",16)
            sheet.text(28,630,"See enlarged louver and schematic fixing detail on following sheet.",16)
        else:
            sheet.text(28,510,f"{run['id']}: {fmt(run['lengthMm'])} mm · signed turn {run['turnDeg']:+g}° · {len(run['panels'])} panels",17)
            sheet.text(28,540,"See individual panel sheets for clear gaps, dimensions and profile sizes.",16)
        out.append(sheet)
        panels=run["panels"] if plot else run["panels"][:1]
        for i in range(0,len(panels),2):
            sheet=Scene(f"{run['id']} PANEL DETAIL — nominal dimensions")
            for j,p in enumerate(panels[i:i+2]):_detail(sheet,p,q,28+j*490,94,465)
            if not plot:sheet.text(28,590,"All equal bays share this detail.",16)
            sheet.text(28,628,f"Shared post: {_section_label(q,spec['postProfile'])} · {spec['frameworkFinish']}",17)
            sheet.text(28,654,"Verify joint, fixing, overlap and site dimensions before fabrication.",16,HOLD)
            out.append(sheet)
    sheet=Scene("SCHEMATIC SUPPORT & BASE FIXING")
    _fixing(sheet,q,110)
    sheet.text(28,356,"Design scope: nominal section sizes and fixing quantities only.",18)
    sheet.text(28,388,"Structural loading, anchors, welds, mounting surface, hole locations and exact site tolerances",16)
    sheet.text(28,415,"require responsible engineer verification. No fabricated hole spacing or miter angle assumed.",16,HOLD)
    out.append(sheet)
    return out

def named_svg_sheets(q):
    return [{"title":s.title,"svg":f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}" data-model-system="gate">{s.svg_fragment()}</svg>'} for s in cad_scenes(q)]

def svg_sheets(q):
    return [row["svg"] for row in named_svg_sheets(q)]

def cad_svg(q):
    return named_svg_sheets(q)[0]["svg"]

def rl_scenes(q):
    from reportlab.graphics.shapes import Drawing, Rect, Line, String
    from reportlab.lib.colors import HexColor
    def colour(c):return None if c=="none" else HexColor(c)
    result=[]
    for s in cad_scenes(q):
        d=Drawing(WIDTH,HEIGHT)
        for tag,a,*tail in s.items:
            if tag=="rect":
                d.add(Rect(a["x"],HEIGHT-a["y"]-a["height"],a["width"],a["height"],fillColor=colour(a["fill"]),strokeColor=colour(a["stroke"]),strokeWidth=a["stroke-width"]))
            elif tag=="line":
                d.add(Line(a["x1"],HEIGHT-a["y1"],a["x2"],HEIGHT-a["y2"],strokeColor=colour(a["stroke"]),strokeWidth=a["stroke-width"]))
            elif tag=="text":
                d.add(String(a["x"],HEIGHT-a["y"],tail[0],fontName="Helvetica",fontSize=a["font-size"],fillColor=colour(a["fill"]),textAnchor=a["text-anchor"]))
        result.append(d)
    return result


def draw_pdf_sheet(c, drawing, q, pw, ph, margin, *, commercial=None, reserve_header=0, font_setter=None):
    """Render a crisp native CAD sheet with a reserved bottom specification band.

    Currency/business metrics are supplied by the customer PDF's existing
    authoritative display path. A standalone workshop drawing is price-free.
    """
    from reportlab.graphics import renderPDF
    from reportlab.lib.colors import HexColor
    spec = q["screenSpec"]
    left, right = margin, pw-margin
    division = ph * .20
    top = ph-margin-reserve_header
    box_h = top-division-8
    scale = min((right-left)/drawing.width, box_h/drawing.height)
    c.saveState()
    try:
        c.translate(left+(right-left-drawing.width*scale)/2,
                    division+8+(box_h-drawing.height*scale)/2)
        c.scale(scale,scale)
        renderPDF.draw(drawing,c,0,0)
    finally:
        c.restoreState()
    c.setStrokeColor(HexColor(DIM))
    c.line(left, division, right, division)
    c.setFont("Helvetica-Bold", 9)
    c.setFillColor(HexColor(INK))
    c.drawString(left,division-12,"PRODUCT / SECTION DETAILS")
    def fit(x,y,value,max_width,bold=False,size=9):
        name="Helvetica-Bold" if bold else "Helvetica"
        value=str(value)
        if font_setter:
            name=font_setter(c,size,bold=bold)
        while c.stringWidth(value,name,size)>max_width and size>6:
            size-=.25
        if font_setter:
            font_setter(c,size,bold=bold)
        else:
            c.setFont(name,size)
        c.drawString(x,y,value)
    width=right-left
    col=width/3
    qn=q.get("qty",1)
    fit(left,division-26,"Horizontal aluminium louver privacy screen",width)
    fit(left,division-40,"Post: "+_section_label(q,spec["postProfile"]),col-6)
    fit(left+col,division-40,"Rail: "+_section_label(q,spec["railProfile"]),col-6)
    fit(left+col*2,division-40,"Louver: "+_section_label(q,spec["louverProfile"]),col-6)
    fit(left,division-54,"Framework: "+str(spec["frameworkFinish"]),col-6)
    fit(left+col,division-54,"Louvers: "+str(spec["louverFinish"]),col-6)
    fit(left+col*2,division-54,"Fixing: "+spec["plate"],col-6)
    fit(left,division-68,f"Overall: {fmt(q['widthMm'])} × {fmt(q['heightMm'])} mm",col-6)
    fit(left+col,division-68,f"Supports: {q['wallPostCount']} per opening",col-6)
    fit(left+col*2,division-68,f"{spec['anchorsPerPost']} × {spec['anchor']} / support",col-6)
    metrics = commercial if commercial is not None else [
        ("Qty", f"{qn} pc"), ("Area (total)", f"{float(q.get('areaSft') or 0)*float(qn):.2f} sq ft")]
    if metrics:
        metric_width=width/len(metrics)
        for i,(label,value) in enumerate(metrics):
            xx=left+i*metric_width
            fit(xx,division-85,label,metric_width-8,True,8)
            fit(xx,division-97,value,metric_width-8)
    c.setFillColor(HexColor(INK))
