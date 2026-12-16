"""Explanatory export-only cross-section for a sliding gate floor track."""

import re
from xml.sax.saxutils import escape

DETAIL_W = 820
DETAIL_H = 236
FLOOR_STONE_MM = 20.0
BEAM_MIN_MM = 304.8  # 12 inches on each side; not a structural design


def track_profile_shape(section):
    shape = str(section.get("shape") or "c_channel").lower()
    name = (str(section.get("sectionId") or "") + " " + str(section.get("name") or "")).lower()
    # Some older catalogue standards imported I CHANNEL rows under C-channel.
    if shape == "i_beam" or re.search(r"\bi[ _-](?:channel|beam|section)\b", name.replace("_", " ")):
        return "i_beam"
    return shape


def normalized_track_detail(track):
    if not track or track.get("channelShape"):
        return track
    from WEOS.factory.structural_catalogue import get_structural_section

    section = get_structural_section(str(track.get("channelSectionId") or "")) or {}
    shape = track_profile_shape(section)
    return {**track, "channelShape": shape,
            "channelLabel": "I-channel" if shape == "i_beam" else "C-channel" if shape == "c_channel" else section.get("name"),
            "channelThicknessMm": section.get("thicknessMm") or section.get("wallThicknessMm")}


def gate_fixing_section_group(track, *, y=0, hidden=False, dimension_keys=False):
    track = normalized_track_detail(track)
    face = max(1, float(track.get("channelFaceMm") or 38))
    depth = max(1, float(track.get("channelDepthMm") or 75))
    dia = max(1, float(track.get("barDiaMm") or 20))
    shape = str(track.get("channelShape") or "c_channel")
    label = escape(str(track.get("channelLabel") or ("I-channel" if shape == "i_beam" else "C-channel")))
    wall = float(track.get("channelThicknessMm") or min(face, depth) * .12)
    wall = min(max(wall, .6), min(face, depth) * .42)
    beam_w, beam_d = max(BEAM_MIN_MM, face * 1.12), max(BEAM_MIN_MM, depth * 1.10)
    k = min(146 / (beam_d + FLOOR_STONE_MM), 174 / beam_w, 35 / dia)
    cx, grade = 162, 56
    x0, x1 = cx-beam_w*k/2, cx+beam_w*k/2
    concrete_top = grade + FLOOR_STONE_MM*k
    y1 = concrete_top + beam_d*k
    l, r, b = cx-face*k/2, cx+face*k/2, grade+depth*k
    t = wall*k
    rad = dia*k/2
    hidden_attr = ' visibility="hidden" display="none"' if hidden else ""
    out = [
        f'<g data-gate-fixing-section="v2" data-detail-viewbox="0 {y:g} {DETAIL_W} {DETAIL_H}" '
        f'transform="translate(0 {y:g})"{hidden_attr}>',
        '<rect x="35" y="5" width="750" height="220" rx="9" fill="#f8faf9" stroke="#b8c8c1"/>',
        f'<rect x="{x0:.3f}" y="{concrete_top:.3f}" width="{beam_w*k:.3f}" height="{beam_d*k:.3f}" '
        'fill="#e1e8e4" stroke="#789089" stroke-width="1.6" data-fixing-concrete="1" '
        f'data-min-beam-mm="{BEAM_MIN_MM:g}"/>',
    ]
    for iy in range(1, 9):
        for ix in range(1, 9):
            x = x0+(x1-x0)*(ix-.25*(iy%2))/9
            yy = concrete_top+(y1-concrete_top)*iy/9
            out.append(f'<path d="M{x:.2f},{yy:.2f} l3,-2.5" stroke="#aab9b3" fill="none" stroke-width="1"/>')
    for left, right in ((x0, l), (r, x1)):
        out.append(
            f'<rect x="{left:.3f}" y="{grade}" width="{right-left:.3f}" height="{FLOOR_STONE_MM*k:.3f}" '
            f'fill="#c5b49b" stroke="#716859" stroke-width=".9" data-fixing-floor-stone="{FLOOR_STONE_MM:g}"/>'
        )
    out.append(f'<path d="M{x0-22:.3f},{grade} H{x1+24:.3f}" fill="none" stroke="#51665f" stroke-width="1.8" data-fixing-grade="{grade}"/>')
    if shape == "i_beam":
        points = ((l,grade),(r,grade),(r,grade+t),(cx+t/2,grade+t),(cx+t/2,b-t),(r,b-t),(r,b),(l,b),
                  (l,b-t),(cx-t/2,b-t),(cx-t/2,grade+t),(l,grade+t))
    elif shape == "c_channel":
        points = ((l,grade),(r,grade),(r,grade+t),(l+t,grade+t),(l+t,b-t),(r,b-t),(r,b),(l,b))
    else:
        points = ((l,grade),(r,grade),(r,b),(l,b))
    poly = " ".join(f"{x:.3f},{z:.3f}" for x,z in points)
    out.extend([
        f'<polygon points="{poly}" fill="#587584" stroke="#233b47" stroke-width=".75" '
        f'data-fixing-channel="{shape}" data-depth-mm="{depth:g}" data-face-mm="{face:g}"/>',
        f'<circle cx="{cx}" cy="{grade-rad:.3f}" r="{rad:.3f}" fill="#587584" stroke="#203c48" '
        f'stroke-width="1.1" data-fixing-round-bar="{dia:g}"/>',
        f'<path d="M{cx+rad:.3f},{grade-rad:.3f} H246 L280,77 H316 '
        f'M{r:.3f},{(grade+b)/2:.3f} H254 L285,115 H316 '
        f'M{x1:.3f},{y1-20:.3f} H255 L284,152 H316" fill="none" stroke="#607a70" stroke-width="1.25"/>',
        '<text x="330" y="41" font-family="Helvetica,Arial,sans-serif" font-size="26" font-weight="bold" fill="#17382e">Track fixing section</text>',
        f'<text x="330" y="84" font-family="Helvetica,Arial,sans-serif" font-size="22" fill="#263d35">Ø{dia:g} mm round bar centred above floor</text>',
        f'<text x="330" y="122" font-family="Helvetica,Arial,sans-serif" font-size="22" fill="#263d35">{label} {depth:g} × {face:g} mm, recessed</text>',
        '<text x="330" y="159" font-family="Helvetica,Arial,sans-serif" font-size="22" font-weight="bold" fill="#17382e">Concrete beam: min. 12 × 12 in</text>',
        '<text x="330" y="187" font-family="Helvetica,Arial,sans-serif" font-size="17" fill="#445c54">20 mm floor stone, flush with channel.</text>',
        '<text x="330" y="208" font-family="Helvetica,Arial,sans-serif" font-size="17" fill="#445c54">Verify beam and reinforcement for vehicle loads.</text>',
        "</g>",
    ])
    if dimension_keys:
        leader_specs = ((cx+rad, grade-rad, 268, 35),
                        (r, grade + depth*k*.6, 274, 116),
                        (x1-12, grade + FLOOR_STONE_MM*k/2, 260, 73),
                        (x1-12, y1-20, 274, 178))
        leaders = []
        for i, (tx, ty, ax, ay) in enumerate(leader_specs, 1):
            leaders.extend([
                f'<path d="M{tx:.2f},{ty:.2f} H{ax-23} L{ax-8},{ay}" stroke="#2b5047" stroke-width="1.3" fill="none"/>',
                f'<circle cx="{tx:.2f}" cy="{ty:.2f}" r="2" fill="#2b5047"/>',
                f'<circle cx="{ax}" cy="{ay}" r="8" fill="#f7faf8" stroke="#2b5047" stroke-width="1.3"/>',
                f'<text x="{ax}" y="{ay+4}" text-anchor="middle" fill="#203f36" font-family="Helvetica" font-size="11">{i}</text>',
            ])
        out = [out[0], *out[2:-8], *leaders, "</g>"]  # omit the wide legacy background
    return "".join(out)


def gate_fixing_section_svg(track, *, dimension_keys=False):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {DETAIL_W} {DETAIL_H}" '
            f'width="{DETAIL_W}" height="{DETAIL_H}">' + gate_fixing_section_group(track, dimension_keys=dimension_keys) + "</svg>")


def gate_svg_with_fixing_section(svg):
    """Reveal the embedded section when drawing the quote image, not on canvas."""
    mark = 'data-gate-fixing-section="v2"'
    if mark not in svg:
        return svg
    root = re.search(r'<svg\b[^>]*>', svg)
    if not root:
        return svg
    root_tag = re.sub(r'viewBox="0 0 820 540"', f'viewBox="0 0 {DETAIL_W} {540+DETAIL_H}"', root[0], count=1)
    if root_tag == root[0]:
        return svg
    full = svg[:root.start()] + root_tag + svg[root.end():]
    return re.sub(r'(<g\b[^>]*data-gate-fixing-section="v2"[^>]*?) visibility="hidden" display="none"', r'\1', full, count=1)


def gate_svg_without_fixing_section(svg):
    # The SVG has no groups inside this self-contained inset. Remove it for
    # drawing-only renderers that do not respect the SVG visibility attribute.
    return re.sub(r'<g\b[^>]*data-gate-fixing-section="v2"[^>]*>[\s\S]*?</g>', '', svg, count=1)


def gate_quote_elevation_assets(svg):
    """Trim only unused viewport space. The authored elevation stays unchanged."""
    from WEOS.factory.image_engine import svg_to_rl_drawing

    clean = gate_svg_without_fixing_section(svg)
    clean = re.sub(r'<text\b[^>]*data-gate-canvas-(?:caption="(?:summary|opening)"|title="true")[^>]*>[^<]*</text>', '', clean)
    clean = re.sub(r'<rect width="100%" height="100%" fill="#fff"\s*/>', '', clean, count=1)
    root = re.search(r'<svg\b[^>]*>', clean)
    if root is None or 'viewBox="0 0 820 540"' not in root[0]:
        return clean, None
    drawing = svg_to_rl_drawing(clean)
    bounds = drawing.getBounds() if drawing is not None else None
    if not bounds:
        return clean, None
    x0, y0, x1, y1 = bounds
    if x1 <= x0 or y1 <= y0 or not drawing.width or not drawing.height:
        return clean, None
    sx, sy = 820 / drawing.width, 540 / drawing.height
    pad = 14
    viewport = f'{x0*sx-pad:.2f} {540-y1*sy-pad:.2f} {(x1-x0)*sx+2*pad:.2f} {(y1-y0)*sy+2*pad:.2f}'
    tag = root[0].replace('viewBox="0 0 820 540"', f'viewBox="{viewport}"')
    compact = clean[:root.start()] + tag + clean[root.end():]
    # Reuse the already-parsed vector drawing for standard elevations.
    # Rasterize textured/complex SVGs so unsupported filters or paint do not disappear.
    if re.search(r'<(?:pattern|linearGradient|radialGradient|image|mask|filter|use)\b|url\(', clean, re.I):
        return compact, None
    drawing.translate(-x0 + pad / sx, -y0 + pad / sy)
    drawing.width = x1 - x0 + 2 * pad / sx
    drawing.height = y1 - y0 + 2 * pad / sy
    return compact, drawing


def gate_quote_elevation_svg(svg):
    return gate_quote_elevation_assets(svg)[0]
