"""Quote drawing and public specifications for a planar iron skylight layout."""
from html import escape


def _num(value):
    return f"{float(value):.2f}".rstrip("0").rstrip(".")


def roof_sketch(q):
    k = q["skylight"]
    w, h = k["frameWidthMm"], k["frameHeightMm"]
    o = k["overhangMm"]
    l, r, t, b = (o.get(side, 0) for side in ("left", "right", "top", "bottom"))
    scale = min(600 / (w + l + r), 435 / (h + t + b))
    x = lambda n: 97 + (n + l) * scale
    y = lambda n: 86 + (n + t) * scale
    a, z, m, n = x(-l), x(w+r), y(-t), y(h+b)
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {z + 100:.2f} {n + 95:.2f}" '
        'data-model-system="gate" data-iron-skylight="1" role="img" aria-label="Skylight glass plan in millimetres">',
        '<g font-family="Arial, sans-serif" fill="#152838">',
        '<text x="19" y="21" font-size="15" font-weight="bold">Skylight / pergola · glass plan</text>',
    ]

    def line(x1, y1, x2, y2, style=""):
        parts.append(f'<line x1="{x1:.3f}" y1="{y1:.3f}" x2="{x2:.3f}" y2="{y2:.3f}" {style}/>')

    def label(px, py, content, style=""):
        parts.append(f'<text x="{px:.3f}" y="{py:.3f}" font-size="11" {style}>{escape(content)}</text>')

    for p in k["panes"]:
        px, py = x(p["xMm"]), y(p["yMm"])
        pw, ph = p["widthMm"] * scale, p["heightMm"] * scale
        ident = f'R{p["row"]}C{p["col"]}'
        access = p["kind"] == "access"
        title = f'{ident} {"access / door" if access else "glass"}: {_num(p["widthMm"])} × {_num(p["heightMm"])} mm'
        parts.append(f'<g data-skylight-pane="{ident}"><title>{escape(title)}</title>'
                     f'<rect x="{px:.3f}" y="{py:.3f}" width="{pw:.3f}" height="{ph:.3f}" '
                     f'fill="{"#e6c987" if access else "#d8eef8"}" stroke="#476577" stroke-width="0.7"/>')
        if pw >= 32 and ph >= 19:
            label(px+pw/2, py+ph/2, ident + (" Access" if access and pw >= 85 else ""), 'text-anchor="middle"')
        if pw >= 105 and ph >= 40:
            label(px+pw/2, py+ph/2+14, f'{_num(p["widthMm"])} × {_num(p["heightMm"])}', 'text-anchor="middle"')
        parts.append('</g>')
    face = float(q.get("frameFaceMm") or 0)
    inner = min(face, w/2, h/2)
    def frame(xx, yy, ww, hh, stroke):
        parts.append(f'<rect x="{x(xx):.3f}" y="{y(yy):.3f}" width="{ww*scale:.3f}" height="{hh*scale:.3f}" '
                     f'fill="none" stroke="#233848" stroke-width="{stroke}"/>')
    frame(0, 0, w, h, 1.6)
    if inner and w > 2*inner and h > 2*inner:
        frame(inner, inner, w-2*inner, h-2*inner, .65)
    for meta in q.get("fillMetas") or ():
        for profile in (meta.get("layout") or {}).get("blades", ()):
            if all(key in profile for key in ("x0","y0","x1","y1")):
                x0,y0,x1,y1=(profile[key] for key in ("x0","y0","x1","y1"))
                frame(inner+x0,inner+y0,x1-x0,y1-y0,.45)
    for o_x in k.get("xDividersMm", ()):
        line(x(o_x), y(0), x(o_x), y(h), 'stroke="#1d4359" stroke-dasharray="3 2"')
    for o_y in k.get("yDividersMm", ()):
        line(x(0), y(o_y), x(w), y(o_y), 'stroke="#1d4359" stroke-dasharray="3 2"')

    def dim(start, end, offset, horizontal, title, side=None):
        style = 'stroke="#904416" stroke-width="1.15"' if side else 'stroke="#426270" stroke-width=".8"'
        if side:
            parts.append(f'<g data-glass-overhang-side="{side}" aria-label="{escape(title, quote=True)}">')
        if horizontal:
            line(start, offset, end, offset, style)
            for v in (start,end):
                line(v, offset-4, v, offset+4, style)
            label((start+end)/2, offset-6, title, 'text-anchor="middle"')
        else:
            line(offset, start, offset, end, style)
            for v in (start,end):
                line(offset-4, v, offset+4, v, style)
            center=(start+end)/2
            label(offset-7, center, title,
                  f'text-anchor="middle" transform="rotate(-90 {offset-7:.3f} {center:.3f})"')
        if side:
            parts.append('</g>')

    dim(x(0),x(w),n+43,True,f'Frame W {_num(w)} mm')
    dim(y(0),y(h),z+76,False,f'Frame D {_num(h)} mm')
    if l:
        dim(x(-l),x(0),n+20,True,f'L {_num(l)} mm','left')
    if r:
        dim(x(w),x(w+r),n+20,True,f'R {_num(r)} mm','right')
    if t:
        dim(y(-t),y(0),a-23,False,f'Top {_num(t)} mm','top')
    if b:
        dim(y(h),y(h+b),a-23,False,f'Bottom {_num(b)} mm','bottom')
    label(19,n+78,f'{k["rows"]} × {k["cols"]} grid · {_num(k["grooveMm"])} mm internal groove · Solid line = outer frame')
    parts.append('</g></svg>')
    return "".join(parts)


def skylight_spec_rows(q):
    k = q["skylight"]
    o = k["overhangMm"]
    overhang = " · ".join(f'{side.title()} {_num(o[side])} mm' for side in ("top","right","bottom","left") if o.get(side))
    spec = k.get("glassSpec") or k.get("glassType")
    if isinstance(spec, dict):
        spec = spec.get("label") or k.get("glassType")
    fixing = {"adhesive":"Silicone / tape / adhesive","mechanical":"Mechanical fitting",
              "pressure_plate":"Aluminium pressure plate + cover + EPDM"}.get(k["fixing"],k["fixing"])
    return [
        ("GLASS", (k["glassBrand"] + " specified · " if k.get("glassBrand") else "") + str(spec)),
        ("GLASS ENVELOPE", f'{_num(k["glassWidthMm"])} × {_num(k["glassHeightMm"])} mm'),
        ("GLASS OVERHANG", overhang or "None; flush with the frame"),
        ("GRID / GROOVE", f'{k["rows"]} × {k["cols"]} cells · {_num(k["grooveMm"])} mm gap · {_num(k["grooveLengthMm"]/1000)} m of internal joints'),
        ("GLASS AREA / WT.", f'{k["glassAreaSft"]:.2f} sq ft · {k["glassWeightKg"]:.2f} kg per opening (estimated)'),
        ("GLASS FIXING", fixing + (" · " + k["fixingNotes"] if k.get("fixingNotes") else "")),
        *([("PRESSURE PLATE", f'{_num(k["grooveLengthMm"]/304.8)} rft pressure plate + same cover length · {_num(2*k["grooveLengthMm"]/1000)} m EPDM')]
           if k["fixing"] == "pressure_plate" else []),
    ]


def skylight_pane_rows(q):
    k = q["skylight"]
    return [(f'R{p["row"]}C{p["col"]}' + (" ACCESS" if p["kind"] == "access" else ""),
             f'{_num(p["widthMm"])} × {_num(p["heightMm"])} mm {"budget glass, confirm sash deduction" if p["kind"] == "access" else "glass"} · {p["areaSft"]:.2f} sq ft · {p["weightKg"]:.2f} kg'
             + (f' · opening {_num(p["openingWidthMm"])} × {_num(p["openingHeightMm"])} mm'
                + (f' · {p["hardwareLabel"]}' if p.get("hardwareLabel") else "") if p["kind"] == "access" else ""))
            for p in k["panes"]]
