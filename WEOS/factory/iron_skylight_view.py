"""Quote drawing and public specifications for a planar iron skylight layout."""
from html import escape


def _num(value):
    return f"{float(value):.2f}".rstrip("0").rstrip(".")


def _mm(value):
    # Drawing convention: nearest whole millimetre, halves round up.
    return str(int(float(value) + 0.5000001))


def skylight_mount_quote_row(q):
    """Keep the quote scope distinct from the position markers on the plan."""
    k = q["skylight"]
    if not any(v in ("below", "side") for v in (k.get("wallSupport") or {}).values()):
        return None
    note = ("Wall fixing hardware not priced in this quote." if k.get("wallMountCost") is None
            else "Wall fixing hardware allowance included.")
    return ("FRAME FIXING", f"Bracket and anchor detail shown in the drawing. {note}")


def _wall_section(mode, sides, w, bracket_mm, bracket_profile_mm):
    frame = "fill='#e2e8f0' stroke='#294255'"
    def masonry(x,y,w,h):
        strokes = []
        for row, yy in enumerate(range(y+7,y+h,7)):
            strokes.append(f"M{x} {yy}h{w}")
            for xx in range(x+(6 if row%2 else 12),x+w,13):
                strokes.append(f"M{xx} {yy-7}v7")
        paths = " ".join(strokes)
        return (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="#e9dfd6" stroke="#8c7f73"/>'
                f'<path d="{paths}" stroke="#c3b3a6" stroke-width=".55" fill="none"/>')
    pin = "stroke='#233848' stroke-width='1.7'"
    leader = "fill='none' stroke='#64748b' stroke-width='.8'"
    below = mode == "below"
    title = "A · Wall below frame" if below else "B · Wall beside frame"
    out = [
        f'<rect width="{w:.1f}" height="134" rx="5" fill="#f8fafc" stroke="#cbd5df"/>',
        f'<text x="10" y="16" font-size="11" font-weight="bold">{title}</text>',
        f'<text x="10" y="30" font-size="9">{escape(", ".join(s.title() for s in sides))} edge{"s" if len(sides)>1 else ""} · section, not to scale</text>',
    ]
    if below:
        out.extend([
            masonry(16,90,134,29),
            f'<rect x="33" y="53" width="68" height="37" {frame}/>',
            '<rect x="26" y="47" width="89" height="6" fill="#c6e4f2" stroke="#476577"/>',
            '<rect x="40" y="59" width="54" height="24" fill="#f8fafc" stroke="#9aaab8"/>',
            '<path data-skylight-bracket="below" d="M101 60 H106 V85 H140 V90 H101 Z" fill="#729a90" stroke="#294b45"/>',
            f'<path d="M91 71 H112 M124 78 V108" {pin}/>',
            '<rect x="108" y="67" width="5" height="8" fill="#324d61"/>',
            '<rect x="90" y="67" width="4" height="8" fill="#324d61"/>',
            '<rect x="119" y="78" width="10" height="5" fill="#324d61"/>',
            f'<path d="M112 70 H145 L154 55 H162 M140 88 H154 L160 79 H166 M129 80 L149 102 H162" {leader}/>',
            '<text x="165" y="57" font-size="9">Frame nut &amp; bolt</text>',
            f'<text x="169" y="81" font-size="9">{bracket_mm} × {bracket_mm} mm L-bracket</text>',
            '<text x="165" y="105" font-size="9">Wall anchor head</text>',
            '<text x="17" y="130" font-size="8" fill="#5d5249">Wall below</text>',
            '<text x="165" y="125" font-size="8.5">GI ' + "×".join(str(v) for v in bracket_profile_mm) + ' mm</text>',
        ])
    else:
        out.extend([
            masonry(16,53,66,65),
            f'<rect x="82" y="58" width="67" height="38" {frame}/>',
            '<rect x="76" y="52" width="84" height="6" fill="#c6e4f2" stroke="#476577"/>',
            '<rect x="89" y="65" width="53" height="24" fill="#f8fafc" stroke="#9aaab8"/>',
            f'<path data-skylight-anchor="side" d="M46 76 H88 M46 76 l6 -3 M46 76 l6 3" {pin}/>',
            '<rect x="86" y="72" width="4" height="8" fill="#324d61"/>',
            f'<path d="M91 76 H151 L157 65 H165" {leader}/>',
            '<text x="168" y="67" font-size="9">Anchor into wall</text>',
            '<text x="168" y="86" font-size="9">Bracket concealed</text>',
            '<text x="17" y="130" font-size="8" fill="#5d5249">Wall beside frame</text>',
        ])
    return "".join(out)


def _slope_card(section,w,height=126):
    ref = section["ref"]
    hi, lo = section["highSide"].title(), section["lowSide"].title()
    fall, run = section["fallMm"], section["runMm"]
    xa, xb, level = 27, w-48, 53
    dy = min(27, max(10, (xb-xa)*fall/run))
    reversed_axis=section["highSide"] in ("right","bottom")
    left_label,right_label=(f"Low: {lo}",f"High: {hi}") if reversed_axis else (f"High: {hi}",f"Low: {lo}")
    y_left,y_right=(level+dy,level) if reversed_axis else (level,level+dy)
    fall_x = xa-9 if reversed_axis else xb+9
    grade = _num(section["percent"])
    return (
        f'<rect width="{w:.1f}" height="{height}" rx="5" fill="#f8fafc" stroke="#cbd5df"/>'
        f'<text x="10" y="16" font-size="11" font-weight="bold">Section {ref} · {hi} high → {lo} low</text>'
        f'<text x="{xa}" y="41" font-size="9">{left_label}</text>'
        f'<text x="{xb}" y="41" font-size="9" text-anchor="end">{right_label}</text>'
        f'<path d="M{xa} {level}H{xb}" stroke="#64748b" stroke-dasharray="4 3" fill="none"/>'
        f'<path d="M{xa} {y_left:.2f}L{xb} {y_right:.2f}" stroke="#215f81" stroke-width="2" fill="none"/>'
        f'<path d="M{fall_x} {level}V{level+dy:.2f} m-3 0h6 M{fall_x-3} {level}h6" stroke="#9b4d29" fill="none"/>'
        f'<text x="{(xa+xb)/2:.2f}" y="95" text-anchor="middle" font-size="9">Level run {_mm(run)} mm · Fall {_mm(fall)} mm ({grade}%)</text>'
        f'<text x="{(xa+xb)/2:.2f}" y="110" text-anchor="middle" font-size="9">Sloping length {_mm(section["slopedLengthMm"])} mm · schematic</text>'
        f'<text x="11" y="122" font-size="8" fill="#526c7b">Dashed = level reference · Solid = roof line</text>'
    )


def roof_sketch(q, customer_quote=False, *, pdf_layout=False):
    k = q["skylight"]
    w, h = k["frameWidthMm"], k["frameHeightMm"]
    o = k["overhangMm"]
    l, r, t, b = (o.get(side, 0) for side in ("left", "right", "top", "bottom"))
    scale = min(600 / (w + l + r), 435 / (h + t + b))
    plan_shift = 0
    x = lambda n: 97 + plan_shift + (n + l) * scale
    y = lambda n: 86 + (n + t) * scale
    a, z, m, n = x(-l), x(w+r), y(-t), y(h+b)
    wall_support = k.get("wallSupport") or {}
    modes = [(mode, [s for s in ("top","right","bottom","left") if wall_support.get(s) == mode])
             for mode in ("below","side")]
    modes = [(mode,sides) for mode,sides in modes if sides]
    slopes = k.get("slopeSections") or []
    svg_w, svg_h = z+100, n+112
    card_count = len(modes) + len(slopes)
    shared_row = bool((customer_quote or pdf_layout) and modes and slopes and card_count <= 3)
    if shared_row:
        # Use the full print width without clipping the notes on the third card.
        svg_w = max(svg_w, 40 + card_count * 275 + (card_count - 1) * 12)
        plan_shift = (svg_w - (z + 100)) / 2
        a, z = x(-l), x(w+r)
        svg_h += 173
    else:
        if modes or slopes:
            svg_w = max(svg_w, 675 if max(len(modes),len(slopes)) == 2 else 355)
        if modes:
            svg_h += 171
        if slopes:
            svg_h += 153
    title = "Plan" if customer_quote else (k.get("designName") or "Skylight / pergola · glass plan")
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {svg_w:.2f} {svg_h:.2f}" '
        'data-model-system="gate" data-iron-skylight="1" role="img" aria-label="Skylight glass plan in millimetres">',
        '<g font-family="Arial, sans-serif" fill="#152838">',
        f'<text x="19" y="21" font-size="15" font-weight="bold">{escape(title)}</text>',
    ]

    def line(x1, y1, x2, y2, style=""):
        parts.append(f'<line x1="{x1:.3f}" y1="{y1:.3f}" x2="{x2:.3f}" y2="{y2:.3f}" {style}/>')

    def label(px, py, content, style=""):
        style = style or 'font-size="11"'
        parts.append(f'<text x="{px:.3f}" y="{py:.3f}" {style}>{escape(content)}</text>')

    for p in k["panes"]:
        px, py = x(p["xMm"]), y(p["yMm"])
        pw, ph = p["widthMm"] * scale, p["heightMm"] * scale
        ident = f'R{p["row"]}C{p["col"]}'
        access = p["kind"] == "access"
        glass_size = f'{_mm(p["widthMm"])} × {_mm(p["heightMm"])} mm'
        clear_size = f'{_mm(p["openingWidthMm"])} × {_mm(p["openingHeightMm"])} mm'
        title = ident + (" access" if access else " glass") if customer_quote else (
            f'{ident} {"provisional access glass" if access else "glass"}: {glass_size}; clear grid: {clear_size}')
        parts.append(f'<g data-skylight-pane="{ident}"><title>{escape(title)}</title>'
                     f'<rect x="{px:.3f}" y="{py:.3f}" width="{pw:.3f}" height="{ph:.3f}" '
                     f'fill="{"#e6c987" if access else "#d8eef8"}" stroke="#476577" stroke-width="0.7"/>')
        if pw >= 22 and ph >= 19:
            fs = min(11, pw / (len(glass_size) * .6 + 1), ph / 3)
            if fs >= 5.5:
                style = f'text-anchor="middle" font-size="{fs:.2f}"'
                label(px+pw/2, py+ph/2-2, ident + (" Access" if access and pw >= 85 else ""), style)
                if not customer_quote:
                    label(px+pw/2, py+ph/2+fs, glass_size, style)
            else:
                label(px+pw/2, py+ph/2, ident, 'text-anchor="middle" font-size="7"')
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
                if profile.get("yMm") is not None and profile.get("heightMm") is not None:
                    y0, y1 = profile["yMm"], profile["yMm"] + profile["heightMm"]
                frame(inner+x0,inner+y0,x1-x0,y1-y0,.45)
    for o_x in k.get("xDividersMm", ()):
        line(x(o_x), y(0), x(o_x), y(h), 'stroke="#1d4359" stroke-dasharray="3 2"')
    for o_y in k.get("yDividersMm", ()):
        line(x(0), y(o_y), x(w), y(o_y), 'stroke="#1d4359" stroke-dasharray="3 2"')

    def dim(start, end, offset, horizontal, title, side=None, grid=None):
        style = 'stroke="#904416" stroke-width="1.15"' if side else 'stroke="#426270" stroke-width=".8"'
        if grid:
            style = 'stroke="#356b62" stroke-width=".8"'
            parts.append(f'<g data-clear-grid="{grid}" aria-label="{escape(title, quote=True)}">')
        size = 11 if not grid else min(10, (end-start)/(len(title)*.56+1))
        if side:
            parts.append(f'<g data-glass-overhang-side="{side}" aria-label="{escape(title, quote=True)}">')
        if horizontal:
            line(start, offset, end, offset, style)
            for v in (start,end):
                line(v, offset-4, v, offset+4, style)
            if size >= 5.5:
                label((start+end)/2, offset-6, title, f'text-anchor="middle" font-size="{size:.2f}"')
        else:
            line(offset, start, offset, end, style)
            for v in (start,end):
                line(offset-4, v, offset+4, v, style)
            center=(start+end)/2
            if size >= 5.5:
                label(offset-7, center, title,
                      f'text-anchor="middle" font-size="{size:.2f}" transform="rotate(-90 {offset-7:.3f} {center:.3f})"')
        if side or grid:
            parts.append('</g>')

    label((x(0)+x(w))/2,m-43,"CLEAR GRID WIDTH (mm)",'text-anchor="middle" font-size="10"')
    for i,(start,end) in enumerate(k.get("clearColumnSpansMm", ()),1):
        dim(x(start),x(end),m-18,True,_mm(end-start),grid=f"column-{i}")
        for v in (start,end):
            line(x(v),m-14,x(v),y(inner),'stroke="#356b62" stroke-opacity=".35" stroke-dasharray="2 2"')
    for i,(start,end) in enumerate(k.get("clearRowSpansMm", ()),1):
        dim(y(start),y(end),a-56,False,_mm(end-start),grid=f"row-{i}")
        for v in (start,end):
            line(a-52,y(v),x(inner),y(v),'stroke="#356b62" stroke-opacity=".35" stroke-dasharray="2 2"')
    label(a-75,(y(0)+y(h))/2,"CLEAR GRID DEPTH (mm)",
          f'text-anchor="middle" font-size="10" transform="rotate(-90 {a-75:.3f} {(y(0)+y(h))/2:.3f})"')
    dim(x(0),x(w),n+43,True,f'Frame W {_mm(w)} mm')
    dim(y(0),y(h),z+76,False,f'Frame D {_mm(h)} mm')
    if l:
        dim(x(-l),x(0),n+20,True,f'L {_mm(l)} mm','left')
    if r:
        dim(x(w),x(w+r),n+20,True,f'R {_mm(r)} mm','right')
    if t:
        dim(y(-t),y(0),a-23,False,f'Top {_mm(t)} mm','top')
    if b:
        dim(y(h),y(h+b),a-23,False,f'Bottom {_mm(b)} mm','bottom')
    for section in slopes:
        axis, high = section["axis"],section["highSide"]
        ref=section["ref"]
        style='stroke="#215f81" stroke-width="1.2"'
        if axis == "width":
            hx,lx = (x(0),x(w)) if high=="left" else (x(w),x(0))
            off=n+57
            line(hx,off,lx,off,style)
            d=1 if lx>hx else -1
            line(lx,off,lx-7*d,off-3,style)
            line(lx,off,lx-7*d,off+3,style)
            label((hx+lx)/2,off-3,f'{ref} · {high.title()} → {section["lowSide"].title()}',
                  'text-anchor="middle" font-size="9" fill="#215f81"')
        else:
            hy,ly = (y(0),y(h)) if high=="top" else (y(h),y(0))
            off=z+29
            line(off,hy,off,ly,style)
            d=1 if ly>hy else -1
            line(off,ly,off-3,ly-7*d,style)
            line(off,ly,off+3,ly-7*d,style)
            mid=(hy+ly)/2
            label(off-4,mid,f'{ref} · {high.title()} → {section["lowSide"].title()}',
                  f'text-anchor="middle" font-size="9" fill="#215f81" transform="rotate(-90 {off-4:.2f} {mid:.2f})"')
    weight = k.get("designWeight")
    if weight:
        lead = "Total product weight (est.)" if weight["complete"] else "Total product weight (known partial)"
        label(19,n+88,f'{lead}: {weight["unitKg"]:.2f} kg/opening', 'font-size="11" font-weight="bold"')
        label(19,n+102,f'Glass only: {weight["glassKg"]:.2f} kg/opening', 'font-size="10"')
    elif k.get("glassWeightKg"):
        label(19,n+102,f'Glass only: {k["glassWeightKg"]:.2f} kg/opening', 'font-size="10"')
    if not customer_quote:
        label(19,n+74,f'{k["rows"]} × {k["cols"]} grid · {_num(k["grooveMm"])} mm internal groove · Pane labels = glass sizes', 'font-size="11"')
    if modes:
        mark_xy = {
            "top":(x(w*.68), y(0)+8), "bottom":(x(w*.68), y(h)-8),
            "left":(x(0)+8, y(h*.68)), "right":(x(w)-8, y(h*.68)),
        }
        for mode,sides in modes:
            for side in sides:
                px,py=mark_xy[side]
                letter = "A" if mode == "below" else "B"
                parts.append(f'<g data-wall-support-side="{side}" data-wall-support-mode="{mode}"><title>{side.title()} wall · Detail {letter}</title>'
                             f'<circle cx="{px:.2f}" cy="{py:.2f}" r="8" fill="#fff" stroke="#285f57"/>')
                label(px,py+3.1,letter,'text-anchor="middle" font-size="9" font-weight="bold"')
                parts.append('</g>')
        if not shared_row:
            panel_w = min(365,(svg_w-40-14*(len(modes)-1))/len(modes))
            start = (svg_w-(panel_w*len(modes)+14*(len(modes)-1)))/2
            for i,(mode,sides) in enumerate(modes):
                parts.append(f'<g data-wall-section="{mode}" transform="translate({start+i*(panel_w+14):.2f} {n+113:.2f})">')
                parts.append(_wall_section(mode,sides,panel_w,k.get("wallBracketMm",75),k.get("wallBracketProfileMm",(100,75,75,10))))
                parts.append('</g>')
            label(svg_w/2,n+260,"Schematic only. Confirm wall, anchor type, spacing and embedment before fabrication.",
                  'text-anchor="middle" font-size="10"')

    if slopes and not shared_row:
        slope_y = n+113 + (171 if modes else 0)
        panel_w = min(365,(svg_w-40-14*(len(slopes)-1))/len(slopes))
        start=(svg_w-(panel_w*len(slopes)+14*(len(slopes)-1)))/2
        for i,sec in enumerate(slopes):
            parts.append(f'<g data-slope-section="{sec["axis"]}" transform="translate({start+i*(panel_w+14):.2f} {slope_y:.2f})">')
            parts.append(_slope_card(sec,panel_w))
            parts.append('</g>')
        label(svg_w/2,slope_y+143,"Slope reference only · Takeoff and pricing use horizontal plan dimensions.",
              'text-anchor="middle" font-size="9"')
    if shared_row:
        gap = 12
        panel_w = min(365, (svg_w-40-gap*(card_count-1))/card_count)
        start = (svg_w-(panel_w*card_count+gap*(card_count-1)))/2
        row_y = n+113
        for i,(mode,sides) in enumerate(modes):
            parts.append(f'<g data-wall-section="{mode}" transform="translate({start+i*(panel_w+gap):.2f} {row_y:.2f})">')
            parts.append(_wall_section(mode,sides,panel_w,k.get("wallBracketMm",75),k.get("wallBracketProfileMm",(100,75,75,10))))
            parts.append('</g>')
        for i,sec in enumerate(slopes,len(modes)):
            parts.append(f'<g data-slope-section="{sec["axis"]}" transform="translate({start+i*(panel_w+gap):.2f} {row_y:.2f})">')
            parts.append(_slope_card(sec,panel_w,height=134))
            parts.append('</g>')
        label(svg_w/2,row_y+148,"Schematic only. Confirm wall, anchor type, spacing and embedment before fabrication.",
              'text-anchor="middle" font-size="10"')
        label(svg_w/2,row_y+160,"Slope reference only · Takeoff and pricing use horizontal plan dimensions.",
              'text-anchor="middle" font-size="9"')
    parts.append('</g></svg>')
    return "".join(parts)


def skylight_spec_rows(q):
    k = q["skylight"]
    o = k["overhangMm"]
    overhang = " · ".join(f'{side.title()} {_mm(o[side])} mm' for side in ("top","right","bottom","left") if o.get(side))
    spec = k.get("glassSpec") or k.get("glassType")
    if isinstance(spec, dict):
        spec = spec.get("label") or k.get("glassType")
    fixing = {"adhesive":"Silicone / tape / adhesive","mechanical":"Mechanical fitting",
              "pressure_plate":"Aluminium pressure plate + cover + EPDM"}.get(k["fixing"],k["fixing"])
    frame = k.get("frameSection")
    profiles = q.get("fabricationProfiles") or {}
    sizes = {}
    for fill in q.get("fillMetas") or ():
        for blade in (fill.get("layout") or {}).get("blades", ()):
            axis = blade.get("axis") or blade.get("orientation")
            face, depth = blade.get("sizeMm"), blade.get("depthMm")
            if axis not in ("vertical", "horizontal") or not face or not depth:
                continue
            profile = profiles.get(blade.get("sectionId"), {})
            sizes.setdefault(axis, {})[(face, depth, profile.get("thicknessMm"))] = None
    grid_sections = [
        (f"{axis.upper()} GRID SECTIONS", " · ".join(
            f"{_num(face)} face × {_num(depth)} depth mm" + (f", {_num(wall)} mm wall" if wall else "")
            for face,depth,wall in group))
        for axis,group in sizes.items()
    ]
    return [
        *([("OUTER SECTION", f'{frame["name"]} · {_num(frame["faceMm"])} mm face × {_num(frame["depthMm"])} mm depth')]
           if frame else []),
        *grid_sections,
        ("MS HOLLOW PIPE BRAND", k.get("msBrand") or "APL Apollo / Tata"),
        *((f'SLOPE {sec["ref"]}', f'{sec["highSide"].title()} high to {sec["lowSide"].title()} low · {_mm(sec["fallMm"])} mm fall over {_mm(sec["runMm"])} mm horizontal run · {_num(sec["percent"])}%')
          for sec in k.get("slopeSections") or ()),
        *([skylight_mount_quote_row(q)] if skylight_mount_quote_row(q) else []),
        ("GLASS", (k["glassBrand"] + " specified · " if k.get("glassBrand") else "") + str(spec)),
        ("GLASS ENVELOPE", f'{_mm(k["glassWidthMm"])} × {_mm(k["glassHeightMm"])} mm'),
        ("GLASS OVERHANG", overhang or "None; flush with the frame"),
        ("GRID / GROOVE", f'{k["rows"]} × {k["cols"]} cells · {_num(k["grooveMm"])} mm gap · {_num(k["grooveLengthMm"]/1000)} m of internal joints'),
        ("GLASS AREA / WT.", f'{k["glassAreaSft"]:.2f} sq ft · {k["glassWeightKg"]:.2f} kg per opening (estimated)'),
        ("GLASS FIXING", fixing + (" · " + k["fixingNotes"] if k.get("fixingNotes") else "")),
        *([("PRESSURE PLATE", f'{_num(k["grooveLengthMm"]/304.8)} rft pressure plate + same cover length · {_num(2*k["grooveLengthMm"]/1000)} m EPDM')]
           if k["fixing"] == "pressure_plate" else []),
    ]


def skylight_design_weight_rows(q):
    k = q["skylight"]
    w = k.get("designWeight")
    if not w:
        return []
    qty = q.get("qty") or 1
    rows = [
        ("METAL / GLASS WEIGHT", f'{w["metalKg"]:.2f} kg frame and grid + {w["glassKg"]:.2f} kg glass per opening'),
        ("SILICONE WEIGHT", f'{w["siliconeLengthRft"]:.2f} rft × 0.020 kg/rft = {w["siliconeKg"]:.2f} kg per opening'),
    ]
    if any(v in ("below","side") for v in (k.get("wallSupport") or {}).values()):
        qty_b = w["bracketQty"]
        rows += [("GI BRACKETS + ANCHORS", f'{qty_b} pc × 0.700 kg = {w["bracketKg"]:.2f} kg per opening'
                  if qty_b is not None else "Enter bracket quantity to include this weight.")]
    if w["extraKg"]:
        rows.append(("OTHER WEIGHT", f'{w["extraKg"]:.2f} kg per opening'))
    tag = "ESTIMATED DESIGN WEIGHT" if w["complete"] else "KNOWN DESIGN WEIGHT"
    rows.append((tag, f'{w["unitKg"]:.2f} kg per opening · {qty:g} opening(s): {w["unitKg"]*qty:.2f} kg total'))
    return rows


def skylight_pane_rows(q):
    k = q["skylight"]
    return [(f'R{p["row"]}C{p["col"]}' + (" ACCESS" if p["kind"] == "access" else ""),
             f'{_mm(p["widthMm"])} × {_mm(p["heightMm"])} mm {"budget glass, confirm sash deduction" if p["kind"] == "access" else "glass"} · {p["areaSft"]:.2f} sq ft · {p["weightKg"]:.2f} kg'
             + f' · clear grid {_mm(p["openingWidthMm"])} × {_mm(p["openingHeightMm"])} mm'
             + (f' · {p["hardwareLabel"]}' if p.get("hardwareLabel") and p["kind"] == "access" else ""))
            for p in k["panes"]]
