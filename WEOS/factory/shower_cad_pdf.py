"""Vector fallback for the generated Shower quote board, not arbitrary SVG imports."""
from __future__ import annotations

import re
from xml.etree import ElementTree

from reportlab.lib.colors import HexColor

_TOKEN = re.compile(r"[MLHVZA]|[-+]?(?:\d*\.\d+|\d+)")
_ROTATE_TEXT = re.compile(r"rotate\((-?90) ([-.\d]+) ([-.\d]+)\)")
_GROUP = re.compile(r"translate\(([-.\d]+) ([-.\d]+)\) scale\(([-.\d]+)\)")


def draw_shower_cad_board(c, svg, x, y, box_w, box_h):
    board = ElementTree.fromstring(svg)
    if board.get("aria-label") != "Shower quote elevation, plan and side view":
        return False
    _, _, width, height = map(float, board.get("viewBox").split())
    scale = min(box_w / width, box_h / height)
    left, top = x+(box_w-width*scale)/2, y+(box_h+height*scale)/2

    def element(node, m=1, tx=0, ty=0):
        kind = node.tag.rsplit("}", 1)[-1]
        if kind in ("g", "svg"):
            if transform := _GROUP.fullmatch(node.get("transform", "")):
                dx, dy, group_scale = map(float, transform.groups())
                tx, ty, m = tx+m*dx, ty+m*dy, m*group_scale
            for child in node:
                element(child,m,tx,ty)
            return
        n=lambda p, default=0: float(node.get(p, str(default)))
        X=lambda px: left+(tx+px*m)*scale
        Y=lambda py: top-(ty+py*m)*scale
        units=m*scale
        fill, stroke = node.get("fill","none"), node.get("stroke","none")
        c.saveState()
        try:
            if fill.startswith("#"):
                c.setFillColor(HexColor(fill))
            if stroke.startswith("#"):
                c.setStrokeColor(HexColor(stroke))
                c.setLineWidth(n("stroke-width",1)*units)
                if node.get("stroke-opacity"):
                    c.setStrokeAlpha(n("stroke-opacity",1))
                dash=node.get("stroke-dasharray","")
                if dash and dash!="none":
                    c.setDash([float(v)*units for v in dash.split()])
            fi, st = int(fill.startswith("#") or fill=="white"), int(stroke.startswith("#"))
            if fill=="white":
                c.setFillColor(HexColor("#ffffff"))
            if kind=="line":
                c.line(X(n("x1")),Y(n("y1")),X(n("x2")),Y(n("y2")))
            elif kind=="rect":
                w,h=n("width"),n("height")
                radius=min(n("rx"),min(w,h)/2)
                if radius > 0:
                    c.roundRect(X(n("x")),Y(n("y")+h),w*units,h*units,radius*units,stroke=st,fill=fi)
                else:
                    c.rect(X(n("x")),Y(n("y")+h),w*units,h*units,stroke=st,fill=fi)
            elif kind=="text":
                c.setFont("Helvetica-Bold" if node.get("font-weight")=="700" else "Helvetica",n("font-size",16)*units)
                label=node.text or ""
                draw={"middle":c.drawCentredString,"end":c.drawRightString}.get(node.get("text-anchor"),c.drawString)
                if rotate := _ROTATE_TEXT.fullmatch(node.get("transform", "")):
                    angle, px, py = map(float, rotate.groups())
                    c.translate(X(px), Y(py))
                    c.rotate(-angle)
                    draw(0, 0, label)
                else:
                    draw(X(n("x")),Y(n("y")),label)
            elif kind=="path":
                path=c.beginPath()
                tokens=iter(_TOKEN.findall(node.get("d","")))
                val=lambda:float(next(tokens))
                px=py=0
                for cmd in tokens:
                    if cmd in ("M","L"):
                        px,py=val(),val()
                        (path.moveTo if cmd=="M" else path.lineTo)(X(px),Y(py))
                    elif cmd=="H":
                        px=val();path.lineTo(X(px),Y(py))
                    elif cmd=="V":
                        py=val();path.lineTo(X(px),Y(py))
                    elif cmd=="Z":
                        path.close()
                    elif cmd=="A":
                        # Shower plan uses a quarter circle about the hinge (end x, start y).
                        for _ in range(5):
                            val()
                        ex,ey=val(),val()
                        k=.55228475
                        path.curveTo(X(px),Y(py+k*(ey-py)),X(ex+k*(px-ex)),Y(ey),X(ex),Y(ey))
                        px,py=ex,ey
                c.drawPath(path,stroke=st,fill=fi)
        finally:
            c.restoreState()

    element(board)
    return True
