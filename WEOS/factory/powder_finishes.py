"""Curated finish references for CutList. Chip RGBs are catalogue approximations."""
import re
from collections.abc import Mapping

# Interpon D1036 RTS India, June 2022, Solid Shades, p. 4. RALs are close
# matches, not substitutes for the original supplier code.
_CATALOGUE = (
    ("SC18AN", "RAL 9016", "Traffic White", "#fffef7", "Satin"),
    ("SN25AN", "RAL 9005", "Jet Black", "#00181b", "Matt"),
    ("SDA53N", "Champagne", "Champagne Beige", "#aca27d", "Matt"),
    ("SP12AN", "RAL 7035", "Light Grey", "#cdd3d1", "Satin"),
    ("SP100N", "RAL 7037", "Dusty Grey", "#868a8c", "Satin"),
    ("SP18AN", "RAL 7016", "Anthracite Grey", "#3f4648", "Satin"),
)

_MORE = (
    ("SWC39N", "Metro Gold", "Muted Gold", "#989084", "Matt", "D1036"),
    ("SW10AN", "RAL 9006", "Metallic Silver", "#a7a2a0", "Satin", "D1036"),
    ("SW28BN", "Anodic Bronze III", "Dark Bronze", "#41362f", "Matt", "D1036"),
    ("SP12CN", "RAL 7032", "Pebble Beige", "#c0beac", "Satin", "D1036"),
    ("SM13AN", "RAL 8003", "Clay Brown", "#7b4d28", "Satin", "D1036"),
    ("SM226N", "RAL 8016", "Mahogany Brown", "#56382d", "Matt", "D1036"),
    ("Y2208N", "Soft Silver", "Muted Silver", "#b0b2a1", "Matt", "D2525"),
    ("Y2220N", "Steel Blue Platinum", "Steel Blue", "#5b6162", "Matt", "D2525"),
    ("Y2206N", "Gold Splendor", "Rich Gold", "#b28637", "Matt", "D2525"),
    ("Y2218N", "Steel Bronze-1", "Olive Bronze", "#7b6540", "Matt", "D2525"),
    ("Y2103N", "Golden Bronze", "Warm Bronze", "#977145", "Satin", "D2525"),
)


def palette():
    rows = [
        dict(id="interpon_" + code.lower(), code=code, catalogueName=original, marketName=market,
             label=f"{code} · {original} ({market})", hex=rgb, sheen=sheen,
             brand="Interpon", collection="D1036", family="plain")
        for code, original, market, rgb, sheen in _CATALOGUE
    ]
    # A typical teak look only. It is deliberately not an Interpon/RAL code.
    rows.append(dict(id="wood_teak", catalogueName=None, marketName="Teak woodgrain",
                     label="Teak woodgrain (Sample reference)", hex="#976339", sheen="Woodgrain", family="wooden"))
    rows.extend(dict(id="interpon_"+code.lower(), code=code, catalogueName=original, marketName=market,
                     label=f"{code} · {original} ({market})", hex=rgb, sheen=sheen, brand="Interpon",
                     collection=collection, family="plain", more=True)
                for code, original, market, rgb, sheen, collection in _MORE)
    return rows


def powder_finish(value):
    if not isinstance(value, str):
        return None
    key = value.strip().lower()
    base, sep, variant = key.partition("__")
    row = next((row for row in palette() if row["id"] == base), None)
    if not row or (sep and variant not in {"s0", "s1", "t0", "t1"}):
        return None
    finish = "Texture Matt" if variant.startswith("t") else "Smooth Matt"
    return {**row, "baseId": base, "id": key, "texture": variant.startswith("t"),
            "apply": not sep or variant.endswith("1"),
            "shadeLabel": row["label"], "label": row["label"] + (" · " + finish if sep else ""),
            "finish": finish}


def visual_finish(value):
    """Indicative legacy menu shades, for drawing only (never a rate lookup)."""
    row = powder_finish(value)
    if row or not isinstance(value, str):
        return row
    key = value.strip().lower().replace(" ", "_").replace("-", "_")
    shade = {
        "white":"#f2f2f1", "white_plain":"#f2f2f1",
        "black":"#202628","black_texture":"#202628","texture_black":"#202628",
        "matt_black":"#202628","matte_black":"#202628","brown":"#634333",
        "bronze":"#695246","wood_oak":"#956539","wood_grain":"#956539","wood_finish":"#956539",
        "brush_gold":"#b0a06b","brushed_gold":"#b0a06b","gold":"#ba9655",
        "grey":"#777d82","gray":"#777d82","dark_grey":"#535a61","dark_gray":"#535a61"
    }.get(key)
    if shade:
        return dict(id=key,baseId=key,hex=shade,apply=True,texture=key in ("black_texture","texture_black"))
    return None


def powder_name(value):
    row = powder_finish(value)
    return row["label"] if row else None


def line_powder(line):
    opts = line.get("options") or {}
    if not isinstance(opts, Mapping):
        opts = {}
    if str(line.get("frameMaterial") or opts.get("frameMaterial") or "").lower() in {"upvc", "pvc"}:
        return None
    if any("hpl" in str(line.get(k) or "").lower() for k in ("productType", "product", "productId")):
        return None
    gate = opts.get("gate")
    quote = line.get("gate") or opts.get("gateQuote")
    if isinstance(gate, Mapping) or isinstance(quote, Mapping):
        from WEOS.factory.gate_engine import gate_coating_disabled

        if isinstance(gate, Mapping) and gate_coating_disabled(gate):
            return None
        coating = quote.get("coating") if isinstance(quote, Mapping) else None
        if isinstance(coating, Mapping) and coating.get("enabled") is False:
            return None
        if isinstance(gate, Mapping) and (gate.get("coatingFinish") or gate.get("finish")):
            return powder_finish(gate.get("coatingFinish") or gate.get("finish"))
    for cfg in (line, opts, opts.get("shower"), opts.get("railing"), opts.get("gate")):
        if not isinstance(cfg, Mapping):
            continue
        for key in ("powderCoatId", "colour", "finish"):
            row = powder_finish(cfg.get(key))
            if row:
                return row
    return None


def frame_ink(hex_colour):
    # Preserve white-on-white CAD readability; the swatch preserves the hue.
    rgb = tuple(int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))
    if min(rgb) > 150:
        return "#" + "".join(f"{round(v*.77):02x}" for v in rgb)
    return hex_colour


def joint_ink(hex_colour):
    """Subtle light seam on dark powder, subtle dark seam on light powder."""
    rgb = tuple(int(hex_colour[i:i+2], 16) for i in (1,3,5))
    lightness = (.2126*rgb[0] + .7152*rgb[1] + .0722*rgb[2])
    target = (171, 181, 184) if lightness < 100 else (35, 45, 49)
    strength = .53 if lightness < 100 else .45
    return "#" + "".join(f"{round(a+(b-a)*strength):02x}" for a,b in zip(rgb,target))


def draft_tag(svg, row):
    if row and 'data-powder-coat="' not in svg:
        return svg.replace("<svg ", f'<svg data-powder-coat="{row["id"]}" '
                           f'data-coat-applied="{int(row["apply"])}" ', 1)
    return svg


_SHAPES = re.compile(r'<(?:rect|polygon|polyline|line|path|circle|ellipse)\b[^>]*>')
_FILL = re.compile(r'(?<![\w-])fill="([^"]*)"')
_STROKE = re.compile(r'(?<![\w-])stroke="([^"]*)"')
_ROLE = re.compile(r'data-role="([^"]+)"')


def powder_dots(count=83):
    """Fixed irregular flecks, consistent across regenerations and outputs."""
    seed = 37193
    for _ in range(count):
        vals = []
        for j in range(4):
            seed = (1664525 * seed + 1013904223) & 0xffffffff
            vals.append(seed / 4294967296)
        yield (.025 + .95 * vals[0], .025 + .95 * vals[1], .004 + vals[2] * .008, vals[3] < .35)


def texture_pattern(name, step):
    dots = "".join(f'<circle cx="{x*step:.3f}" cy="{y*step:.3f}" r="{r*step:.3f}" '
                   f'fill="{"#fff" if light else "#121c18"}" fill-opacity=".22"/>'
                   for x,y,r,light in powder_dots())
    return f'<defs><pattern id="{name}" width="{step:g}" height="{step:g}" patternUnits="userSpaceOnUse">{dots}</pattern></defs>'


def window_grain(svg, row):
    if not row or not row["apply"] or not row["texture"]:
        return svg
    ink = frame_ink(row["hex"])
    def grains(match):
        tag = match[0]
        dash = re.search(r'stroke-dasharray="([^"]*)"', tag)
        if f'stroke="{ink}"' not in tag or 'data-cad-dimension' in tag or 'data-frame-joint=' in tag or (dash and dash[1] != "none"):
            return tag
        # A narrow translucent stipple over the still-readable frame stroke.
        overlay = tag.replace(f'stroke="{ink}"', 'stroke="#fff"')
        overlay = _FILL.sub('fill="none"', overlay, count=1)
        overlay = re.sub(r'\sstroke-(?:width|dasharray|opacity)="[^"]*"', '', overlay)
        return tag + overlay.replace("/>", ' stroke-width="1.45" stroke-opacity=".25" '
                                     'stroke-dasharray="1 6" data-coat-grain="1"/>')
    return _SHAPES.sub(grains, svg)


def is_rose_gold(value):
    return isinstance(value, str) and value.strip().casefold().replace("-", "_").replace(" ", "_") == "rose_gold"


def gloss_rose_gold(svg, *, hardware_only=False):
    """Gloss painted metal only, using an SVG-local paint that also prints."""
    if not svg or 'data-metal-sheen="glossy-rose-gold"' in svg:
        return svg
    paint = 'url(#weosRoseGoldGloss)'
    edge = '#75483e'
    matches = False

    def recolour(match):
        nonlocal matches
        tag = match[0]
        # These divider paths have zero height or width when straight, so
        # object-bounding-box gradient strokes can vanish. Keep the measured
        # metal-width body and add a narrow glint along the same path.
        if not hardware_only and 'data-divider-metal="1"' in tag:
            width = re.search(r'stroke-width="([0-9.]+)"', tag)
            if width and 'stroke="#ececef"' in tag:
                matches = True
                body = tag.replace('stroke="#ececef"', 'stroke="#ad6e60"', 1)
                glint = tag.replace('stroke="#ececef"', 'stroke="#f9dbc8"', 1)
                glint = glint.replace(width[0], f'stroke-width="{float(width[1])*.32:.2f}"', 1)
                glint = glint.replace('data-divider-metal="1"', 'data-divider-glint="1" stroke-opacity=".8"', 1)
                return body + glint
        metal_hardware = any(k in tag for k in ('data-hinge=', 'data-roller=', 'data-wheel-bracket=',
            'data-shower-handle-', 'data-hanger=', 'data-floor-connector=', 'data-fixed-top-connector='))
        metal_profile = not hardware_only and any(k in tag for k in ('data-profile-coat=',
            'data-chokhat="1"', 'data-track="cover"', 'data-track="top"', 'data-collar-angle=',
            'data-powder-face='))
        if not (metal_hardware or metal_profile):
            return tag
        def fill(value):
            nonlocal matches
            if value[1] == "none":
                return value[0]
            matches = True
            return f'fill="{paint}"'
        tag = _FILL.sub(fill, tag, count=1)
        return _STROKE.sub(lambda m: f'stroke="{edge}"' if m[1] != "none" else m[0], tag, count=1)

    painted = _SHAPES.sub(recolour, svg)
    if not matches:
        return svg
    # A narrow high-contrast specular band surrounded by warm rose-metal tones.
    # No filters, external references, or embedded images.
    band = ('<defs><linearGradient id="weosRoseGoldGloss" x1="0%" y1="8%" x2="100%" y2="92%">'
            '<stop offset="0%" stop-color="#805046"/><stop offset="30%" stop-color="#bd8071"/>'
            '<stop offset="44%" stop-color="#e5b1a0"/><stop offset="49%" stop-color="#fff4e7"/>'
            '<stop offset="55%" stop-color="#e8b4a0"/><stop offset="68%" stop-color="#bf8070"/>'
            '<stop offset="100%" stop-color="#875044"/></linearGradient></defs>')
    return painted.replace("<svg ", '<svg data-metal-sheen="glossy-rose-gold" ', 1).replace(">", ">" + band, 1)


def colour_structure(svg, selected, product):
    """Tint only known profile shapes. Never tint glazing, dimensions or photos."""
    row = visual_finish(selected)
    if not row or not svg:
        return svg
    if not row["apply"]:
        return draft_tag(svg, row)
    base, edge = row["hex"], frame_ink(row["hex"])
    grain = "coatGrain_" + row["baseId"]
    seam = joint_ink(base)

    def replace(match):
        tag = match[0]
        attr = _ROLE.search(tag)
        role = attr[1] if attr else ""
        if product == "gate":
            body = role in {"handle","handle_foot","handle_stub","wheel"} or 'data-gate-hinge=' in tag
            detail = role == "wheel_hub" or 'data-hinge-bar=' in tag
            if body or detail:
                tag = _STROKE.sub(f'stroke="{seam}"', tag, count=1)
                if body:
                    tag = _FILL.sub(f'fill="{base}"', tag, count=1)
                return tag.replace('/>', ' data-coated-hardware="1"/>')
        if product == "shower":
            detail = 'data-hinge-bar=' in tag or 'data-roller-hub=' in tag
            joins = any(k in tag for k in ('data-hanger=', 'data-floor-connector=', 'data-fixed-top-connector='))
            body = any(k in tag for k in ('data-hinge="1"', 'data-roller=', 'data-wheel-bracket=', 'data-shower-handle-'))
            if body or detail or joins:
                if _STROKE.search(tag):
                    tag = _STROKE.sub(f'stroke="{seam}"', tag, count=1)
                else:
                    tag = tag.replace('/>', f' stroke="{seam}"/>')
                if body:
                    tag = _FILL.sub(f'fill="{base}"', tag, count=1)
                if joins:
                    tag = tag.replace('/>', f' data-hardware-shade="{base}"/>')
                return tag.replace('/>', ' data-coated-hardware="1"/>')
        area = False
        stroke = False
        if product == "gate":
            frame = role.startswith(("moving_leaf_frame", "outer_frame", "wall_post"))
            stroke = frame or role in {"chokhat", "grill_diagonal"} or 'data-mitre-line=' in tag
            area = (frame and tag.startswith("<path ")) or role in {"chokhat","grill_bar","louver_blade"}
        elif product == "marking":
            stroke = 'data-coated-outline="1"' in tag or role == "chokhat" or 'data-mitre-line=' in tag
            area = role == "chokhat" or 'data-coated-infill="1"' in tag
        elif product == "shower":
            area = any(key in tag for key in ('data-profile-coat=', 'data-chokhat="1"', 'data-track="cover"', 'data-track="top"', 'data-collar-angle='))
            stroke = 'data-chokhat="1"' in tag or 'data-plan-track=' in tag
        elif product == "railing":
            stroke = any(key in tag for key in ('data-handrail=', 'data-bottom-rail='))
            area = stroke and tag.startswith("<rect ")
        elif product == "pergola":
            # Coat structural members only, not glass, walls, floor or hardware.
            stroke = role in {"beam","front-beam","side-beam","post","rafter","support","perimeter-frame","inner-frame","rear-beam","roof-louver","roof-cross","louver","support-post","post-frame","side-member"}
            area = stroke and tag.startswith("<rect ") and role not in {"perimeter-frame","inner-frame"}
        elif product == "louver":
            area = 'data-louver=' in tag
            stroke = area or 'data-coated-outline=' in tag
        elif product == "ventilator":
            stroke = any(k in tag for k in ('data-outer-frame=', 'data-sash=', 'data-mullion=', 'data-frame-miter=','data-coated-outline=','data-louver='))
            area = stroke and (tag.startswith("<rect ") or tag.startswith("<path ")) and 'fill="none"' not in tag
        corner = any(k in tag for k in ('data-mitre-line=', 'data-frame-joint=', 'data-chokhat-mitre=',
            'data-chokhat-miter=', 'data-collar-angle=', 'data-mullion-joint=')) or (
            product in {"shower", "ventilator"} and 'data-miter=' in tag)
        if corner:
            tag = _STROKE.sub(lambda m: f'stroke="{seam}"' if m[1] != "none" else m[0], tag, count=1)
            stroke = False
        if area:
            tag = _FILL.sub(f'fill="{base}"', tag, count=1)
        if stroke:
            tag = _STROKE.sub(lambda m: f'stroke="{edge}"' if m[1] != "none" else m[0], tag, count=1)
        if area and product in {'gate', 'pergola'} and not corner:
            tag = _STROKE.sub(f'stroke="{seam}"', tag, count=1)
        if area and row["texture"]:
            flecks = _FILL.sub(f'fill="url(#{grain})"', tag, count=1)
            flecks = _STROKE.sub('stroke="none"', flecks, count=1)
            return tag + flecks.replace("/>", ' data-coat-grain="1"/>')
        return tag

    coloured = _SHAPES.sub(replace, svg)
    if row["texture"] and 'data-coat-grain=' in coloured:
        defs = texture_pattern(grain, 16)
        start = coloured.find(">")
        coloured = coloured[:start+1] + defs + coloured[start+1:]
    if product in {"gate","shower"}:
        coloured = coloured.replace("<svg ", '<svg data-coated-linework="v2" ', 1)
    return draft_tag(coloured, row)


def slim_shower_linework(svg):
    """Slim the display strokes only; leave every section and fixing position intact."""
    if not svg or 'data-shower-linework=' in svg:
        return svg
    def reduce(match):
        tag = match[0]
        if any(k in tag for k in ('data-shower-dimension=', 'data-cad-dimension=', 'stroke="#8b1e1a"')):
            return tag
        return re.sub(r'stroke-width="([0-9.]+)"',
                      lambda m: f'stroke-width="{min(float(m[1]), max(.38, float(m[1])*.78)):.3f}"', tag)
    return re.sub(r'<(?:rect|path|line|polyline|polygon|circle|ellipse|g)\b[^>]*>', reduce, svg).replace(
        "<svg ", '<svg data-shower-linework="slim-v2" ', 1)


def stale_coated_linework(svg):
    if 'data-model-system="shower"' in svg and 'data-shower-linework="slim-v2"' not in svg:
        return True
    return 'data-coat-applied="1"' in svg and 'data-coated-linework="v2"' not in svg and bool(re.search(
        r'data-model-system="(?:sliding|casement|openable|opening|bifold|telescopic|shower|gate)"', svg))


def draw_pdf_chip(canvas, row, x, y, size):
    """A print-safe vector swatch, including subtle grain on textured finishes."""
    from reportlab.lib.colors import HexColor
    canvas.saveState()
    canvas.setStrokeColor(HexColor("#4b534f"))
    canvas.setFillColor(HexColor(row["hex"]))
    canvas.setLineWidth(.45)
    canvas.rect(x, y, size, size, fill=1, stroke=1)
    if row["texture"]:
        r, g, b = (int(row["hex"][i:i+2], 16)/255 for i in (1,3,5))
        for px, py, radius, light in powder_dots():
            mix = .18 if light else -.14
            canvas.setFillColorRGB(*(c+(1-c)*mix if mix>0 else c*(1+mix) for c in (r,g,b)))
            canvas.circle(x+size*px, y+size*py, size*radius, fill=1, stroke=0)
    canvas.restoreState()
