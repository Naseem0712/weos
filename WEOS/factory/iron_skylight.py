"""Rectangular overhead glass takeoff for a generated fabrication frame.

Geometry and costing only, not structural approval or fabrication release.
All money and measurements returned here are per opening, before markup/tax.
"""
from collections import defaultdict
from collections.abc import Mapping
from math import atan, degrees, hypot, isfinite
from decimal import Decimal, ROUND_HALF_UP

MM_PER_FT = 304.8
MM2_PER_SFT = MM_PER_FT ** 2
GLASS = {
    "12T": ("12 mm single toughened", 12.0, (12,), 0.0),
    "11.52L": ("11.52 mm toughened laminated (5 + 1.52 + 5)", 11.52, (5, 5), 1.52),
    "12.52L": ("12.52 mm toughened laminated (5 + 1.52 + 6)", 12.52, (5, 6), 1.52),
    "14.52L": ("14.52 mm toughened laminated (5 + 1.52 + 8)", 14.52, (5, 8), 1.52),
    "13.52L": ("13.52 mm toughened laminated (6 + 1.52 + 6)", 13.52, (6, 6), 1.52),
}
FIXING = {"adhesive", "mechanical", "pressure_plate"}
SIDES = ("top", "right", "bottom", "left")
EPS = 0.001


def _number(value, name, low=0, high=1_000_000, optional=False):
    if optional and value in (None, ""):
        return None
    try:
        n = float(value) if not isinstance(value, bool) else float("nan")
    except (ValueError, TypeError, OverflowError):
        n = float("nan")
    if not isfinite(n) or not low <= n <= high:
        raise ValueError(f"{name} must be a number from {low:g} to {high:g}.")
    return n


def _label(value, name, cap):
    if value is None:
        return ""
    if not isinstance(value, str) or len(value) > cap:
        raise ValueError(f"{name} must be text of at most {cap} characters.")
    return value.strip()


def _money(amount):
    return float(Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _grid(gate, w, h, frame_face, groove, unbroken=False):
    """Return (centre, face) for each actual internal divider, in frame coordinates."""
    if gate.get("patternFits") is False:
        raise ValueError("The fabrication grid does not fit. Fix blade count or spacing first.")
    bays = gate.get("fixedBays") or []
    if len(bays) > 1:
        raise ValueError("Use one continuous fabrication frame for a skylight.")
    if bays and abs(float(bays[0].get("x0Mm") or 0)) > EPS:
        raise ValueError("Remove edge masonry from the skylight frame.")
    if unbroken:
        return [], []
    fills = gate.get("fillMetas") or []
    if not fills:
        return [], []
    if len(fills) > 1:
        raise ValueError("Use one continuous fabrication grid for a skylight.")
    fill = fills[0]
    layout = fill.get("layout") or {}
    if gate.get("grillStyle") == "diagonal" or fill.get("grillStyle") == "diagonal":
        raise ValueError("Use straight full-length supported grid lines for glazing.")
    groups = {"vertical": defaultdict(list), "horizontal": defaultdict(list)}
    for b in layout.get("blades") or []:
        direction = b.get("axis") or b.get("orientation") or layout.get("orientation") or fill.get("orientation")
        if direction not in groups:
            raise ValueError("A glazing grid profile has no supported straight orientation.")
        section = (gate.get("fabricationProfiles") or {}).get(b.get("sectionId"), {})
        if any(token in str(b.get("shape") or section.get("shape") or "").lower() for token in ("round", "oval")):
            raise ValueError("Use a flat-faced section for the glazing dividers.")
        try:
            x0, y0, x1, y1 = (float(b[k]) for k in ("x0", "y0", "x1", "y1"))
        except (ValueError, TypeError, KeyError):
            raise ValueError("A fabrication grid profile has no usable geometry.") from None
        if b.get("yMm") is not None and b.get("heightMm") is not None:
            y0 = float(b["yMm"])
            y1 = y0 + float(b["heightMm"])
        if not all(isfinite(n) for n in (x0,y0,x1,y1)) or x1 <= x0 or y1 <= y0:
            raise ValueError("A fabrication grid profile has invalid dimensions.")
        if direction == "vertical":
            centre, face, start, end = (x0+x1)/2, x1-x0, y0, y1
        else:
            centre, face, start, end = (y0+y1)/2, y1-y0, x0, x1
        groups[direction][round(centre, 6)].append((face, start, end))

    limits = {"vertical": (w-2*frame_face, h-2*frame_face),
              "horizontal": (h-2*frame_face, w-2*frame_face)}
    full_bands = {"vertical": [], "horizontal": []}
    for axis, bands in groups.items():
        _, run = limits[axis]
        for centre, segments in bands.items():
            face = max(r[0] for r in segments)
            if any(abs(r[0]-face)>EPS for r in segments):
                raise ValueError("A glazing divider changes face width along the groove.")
            if any(lo <= EPS and hi >= run-EPS for _,lo,hi in segments):
                full_bands[axis].append((centre-face/2,centre+face/2))

    result = []
    for axis, other in (("vertical","horizontal"), ("horizontal","vertical")):
        span, run = limits[axis]
        dividers = []
        for centre, segments in sorted(groups[axis].items()):
            face = segments[0][0]
            if centre-face/2 < -EPS or centre+face/2 > span+EPS:
                raise ValueError("A glazing divider is outside the clear frame.")
            if face <= groove + EPS:
                raise ValueError(f"A {face:g} mm divider face cannot leave glass bearing with a {groove:g} mm groove.")
            end = 0.0
            for lo, hi in sorted([(a,b) for _,a,b in segments] + full_bands[other]):
                if lo > end + EPS:
                    break
                end = max(end, hi)
            if end < run-EPS:
                raise ValueError("Glazing requires a continuous supported grid line from frame to frame.")
            dividers.append((centre+frame_face,face))
        result.append(dividers)
    return tuple(result)


def _opening_edges(index, span, dividers, frame_face):
    lo = frame_face if index == 0 else dividers[index-1][0] + dividers[index-1][1]/2
    hi = span-frame_face if index == len(dividers) else dividers[index][0] - dividers[index][1]/2
    return lo, max(lo, hi)


def _slope_sections(raw,w,h):
    if not isinstance(raw, Mapping) or any(k not in ("width", "depth") for k in raw):
        raise ValueError("Choose slope across width or depth.")
    sections=[]
    for axis, span, sides, ref in (("width",w,("left","right"),"S1"),("depth",h,("top","bottom"),"S2")):
        row=raw.get(axis) or {}
        if not isinstance(row, Mapping):
            raise ValueError("Choose slope direction and enter the vertical fall in mm.")
        high=row.get("highSide")
        if high in (None,"","none"):
            continue
        if high not in sides:
            raise ValueError(f"Slope across {axis}: choose one of the two opposite edges.")
        fall=_number(row.get("fallMm"), f"{axis.title()} slope fall", 0, 1e6, True)
        if not fall:
            continue
        grade=fall/span
        low=sides[1-sides.index(high)]
        sections.append({"axis":axis,"ref":ref,"highSide":high,"lowSide":low,
                         "runMm":round(span,6),"fallMm":round(fall,6),"slopedLengthMm":round(hypot(span,fall),6),
                         "percent":round(100*grade,4),"angleDeg":round(degrees(atan(grade)),4)})
    return sections


def compute_iron_skylight(gate_quote, cfg):
    """Use actual metal member positions for glass cut estimates and costing.

    Coordinates use frame top-left as (0,0), +x right, +y down. Groove lines
    run the supported frame width/height (no extra overhang or perimeter)
    and are counted once, even where two groove lines intersect.
    """
    opts = cfg.get("skylight", {})
    if not isinstance(opts, Mapping):
        raise ValueError("Skylight options must be an object.")
    if gate_quote.get("bayType") not in (None, "fixed_grill", "fixed_louvers"):
        raise ValueError("Select a fixed fabrication frame for glazing.")
    w = _number(gate_quote.get("widthMm"), "Frame width", 1)
    h = _number(gate_quote.get("heightMm"), "Frame height", 1)
    slopes = _slope_sections(opts.get("roofSlope", {}),w,h)
    design_name = _label(opts.get("designName"), "Skylight drawing name", 100)
    f = _number(gate_quote.get("frameFaceMm"), "Outer frame face", 1, min(w,h)/2)
    if w <= 2*f or h <= 2*f:
        raise ValueError("Outer frame leaves no clear area.")
    glass = opts.get("glassType", "12T")
    if not isinstance(glass,str) or glass not in GLASS:
        raise ValueError("Select a supported single or laminated skylight glazing.")
    spec, thickness, layers, interlayer = GLASS[glass]
    kg_m2 = sum(layers)*2.5 + interlayer*1.07  # estimate; excludes hardware and waste
    rate = _number(opts.get("glassRatePerSft"), "Glass rate per sq ft", 0.01, optional=True)
    groove = _number(opts.get("grooveMm", 6), "Glass-to-glass groove", 1, 100)
    fixing = opts.get("fixing", "adhesive")
    if not isinstance(fixing,str) or fixing not in FIXING:
        raise ValueError("Select adhesive, mechanical fixing, or pressure plate.")
    notes = _label(opts.get("fixingNotes"), "Fixing notes", 1000)
    fixing_extra = _number(opts.get("fixingExtraCost"), "Additional fixing cost", 0, 1e8, True)
    supports = opts.get("wallSupport", {})
    if not isinstance(supports, Mapping) or any(key not in SIDES or value not in ("none", "below", "side") for key,value in supports.items()):
        raise ValueError("Choose no wall, wall below or wall alongside for each edge.")
    wall_support = {side: supports.get(side, "none") for side in SIDES}
    has_wall = any(value != "none" for value in wall_support.values())
    support_qty = _number(opts.get("wallBracketQty"), "Bracket and anchor quantity per opening", 0, 10000, True) if has_wall else None
    if support_qty is not None and int(support_qty) != support_qty:
        raise ValueError("Bracket and anchor quantity must be a whole number.")
    silicone_run = _number(opts.get("siliconeLengthRft"), "Silicone length per opening (rft)", 0, 1e6, True)
    extra_kg = _number(opts.get("extraWeightKg"), "Other weight per opening (kg)", 0, 1e6, True) or 0
    wall_mount_cost = _number(opts.get("wallMountCost"), "Wall fixing allowance per opening", 0, 1e8, True) if has_wall else None
    ms_brand = _label(cfg.get("msBrand"), "MS hollow section brand", 60) or "APL Apollo / Tata"
    raw = opts.get("overhangMm", {})
    if not isinstance(raw, Mapping):
        raise ValueError("Overhang must specify independent frame sides.")
    over = {side: _number(raw.get(side, 0), f"{side.title()} overhang", 0, 500) for side in SIDES}
    if any(0 < n < 100 for n in over.values()):
        raise ValueError("Use zero or 100–500 mm overhang on each side.")
    dx, dy = _grid(gate_quote,w,h,f,groove,opts.get("singlePane") is True)
    nx, ny = len(dx)+1, len(dy)+1
    if nx*ny > 1024:
        raise ValueError("Use fewer than 1025 panes per opening.")
    clear_columns = [_opening_edges(c,w,dx,f) for c in range(nx)]
    clear_rows = [_opening_edges(r,h,dy,f) for r in range(ny)]
    xb = [-over["left"], *[n for n,_ in dx], w+over["right"]]
    yb = [-over["top"], *[n for n,_ in dy], h+over["bottom"]]

    raw_panels = opts.get("panels", [])
    if not isinstance(raw_panels,list) or len(raw_panels) > nx*ny:
        raise ValueError("Enter one access record per selected grid cell.")
    access = {}
    for p in raw_panels:
        if not isinstance(p,Mapping) or p.get("kind") != "access":
            raise ValueError("An access record must mark an existing grid cell.")
        row = _number(p.get("row"), "Access row", 1, ny)
        col = _number(p.get("col"), "Access column", 1, nx)
        if row != int(row) or col != int(col):
            raise ValueError("An access row and column must be whole numbers.")
        rc = (int(row), int(col))
        if rc in access:
            raise ValueError(f"Access cell {rc[0]},{rc[1]} is marked more than once.")
        access[rc] = p

    lines, missing = [], []
    def line(key, label, qty, unit, unit_rate):
        lines.append({"key":key, "label":label, "qty":round(qty,6), "unit":unit,
                      "rate":unit_rate, "amount":None if unit_rate is None else _money(qty*unit_rate)})

    panes = []
    total_mm2 = 0.0
    for r in range(ny):
        for c in range(nx):
            x0 = xb[c] + (groove/2 if c else 0)
            x1 = xb[c+1] - (groove/2 if c+1 < nx else 0)
            y0 = yb[r] + (groove/2 if r else 0)
            y1 = yb[r+1] - (groove/2 if r+1 < ny else 0)
            if x1-x0 <= EPS or y1-y0 <= EPS:
                raise ValueError("The selected groove leaves a zero-sized glass panel.")
            area = (x1-x0)*(y1-y0)
            total_mm2 += area
            ax, bx = clear_columns[c]
            ay, by = clear_rows[r]
            ow, oh = bx-ax, by-ay
            p = access.get((r+1,c+1))
            item = {"row":r+1, "col":c+1, "kind":"access" if p is not None else "fixed",
                    "xMm":round(x0,6), "yMm":round(y0,6), "widthMm":round(x1-x0,6),
                    "heightMm":round(y1-y0,6), "areaSft":round(area/MM2_PER_SFT,6),
                    "weightKg":round(area/1e6*kg_m2,4), "openingWidthMm":round(ow,6),
                    "openingHeightMm":round(oh,6)}
            if p is not None:
                if min(ow,oh) <= EPS:
                    raise ValueError(f"Access cell {r+1},{c+1} has no clear opening.")
                for k, clear in (("widthMm",ow), ("heightMm",oh)):
                    requested = _number(p.get(k), f"Access {k[:-2]}", 1, optional=True)
                    if requested is not None and abs(requested-clear) > 0.1:
                        raise ValueError(f"Access cell {r+1},{c+1} clear opening is {ow:.1f} × {oh:.1f} mm. Adjust the frame grid to change it.")
                label = _label(p.get("hardwareLabel"), "Access hardware description", 200)
                cost = _number(p.get("hardwareCost"), "Access hardware cost", 0, 1e8, True)
                # An access sash needs its own glazing allowances and attachment detail;
                # do not treat the enclosing cell takeoff as a fabrication cut for it.
                item.update(hardwareLabel=label, hardwareCost=cost, requiresDoorDetail=True,
                            glassSizeProvisional=True)
                if not label or cost is None:
                    missing.append(f"Access cell {r+1},{c+1}: enter hardware description and cost.")
                line(f"access_{r+1}_{c+1}", label or f"Access hardware {r+1},{c+1}",1,"set",cost)
            panes.append(item)

    sa = total_mm2/MM2_PER_SFT
    if rate is None:
        missing.insert(0,"Enter a current supplier rate for the selected glass.")
    line("glass",spec,sa,"sft",rate)
    groove_len = len(dx)*h+len(dy)*w
    plate = None
    if fixing == "pressure_plate":
        plate = {"grooveLengthMm":round(groove_len,6),
                 "pressurePlateRft":round(groove_len/MM_PER_FT,6),
                 "coverPlateRft":round(groove_len/MM_PER_FT,6),
                 "epdmRmt":round(groove_len/500,6)}
        line("pressure_plate","Aluminium pressure plate",groove_len/MM_PER_FT,"rft",180)
        line("cover_plate","Aluminium cover plate",groove_len/MM_PER_FT,"rft",70)
        line("epdm","EPDM gasket (two runs)",groove_len/500,"rmt",16)
        plate.update(pressurePlateCost=lines[-3]["amount"], coverPlateCost=lines[-2]["amount"],
                     epdmCost=lines[-1]["amount"])
    if fixing_extra is not None or fixing != "pressure_plate":
        line("fixing_extra","Adhesive / fitting supplies and labour",1,"opening",fixing_extra)
    if fixing != "pressure_plate" and fixing_extra is None:
        missing.append("Enter fixing cost, or explicitly enter zero if not charged.")

    if wall_mount_cost is not None:
        line("wall_mount", "Wall brackets, bolts and anchors allowance", 1, "opening", wall_mount_cost)
    silicone_auto = silicone_run is None
    if silicone_run is None:
        silicone_run = groove_len/MM_PER_FT if fixing == "adhesive" else 0
    weight = gate_quote.get("weight") or {}
    metal_kg = float(weight.get("unitKg") or 0)
    glass_kg = total_mm2/1e6*kg_m2
    silicone_kg, bracket_kg = silicone_run*.020, (support_qty or 0)*.700
    design_weight = {"metalKg":round(metal_kg,5), "glassKg":round(glass_kg,5),
                     "siliconeLengthRft":round(silicone_run,5), "siliconeKg":round(silicone_kg,5),
                     "siliconeAuto":silicone_auto, "bracketQty":None if support_qty is None else int(support_qty),
                     "bracketKg":round(bracket_kg,5), "extraKg":round(extra_kg,5),
                     "unitKg":round(metal_kg+glass_kg+silicone_kg+bracket_kg+extra_kg,5),
                     "complete":bool(weight.get("complete")) and (not has_wall or support_qty is not None)}
    gross_w, gross_h = xb[-1]-xb[0], yb[-1]-yb[0]
    return {"glassType":glass, "glassSpec":spec, "glassThicknessMm":thickness,
            "glassRatePerSft":rate, "grooveMm":groove, "overhangMm":over,
            "fixing":fixing, "fixingNotes":notes, "frameWidthMm":w, "frameHeightMm":h,
            "wallSupport":wall_support, "wallBracketMm":75, "wallMountCost":wall_mount_cost,
            "wallBracketProfileMm":[100,75,75,10], "wallBracketMaterial":"GI steel",
            "msBrand":ms_brand, "designWeight":design_weight,
            "designName":design_name, "slopeSections":slopes, "dimensionsBasis":"horizontal_plan",
            "glassWidthMm":round(gross_w,6), "glassHeightMm":round(gross_h,6),
            "rows":ny, "cols":nx, "panes":panes, "panelCount":len(panes),
            "glassAreaSft":round(sa,6), "glassAreaSqm":round(total_mm2/1e6,6),
            "glassWeightKg":round(total_mm2/1e6*kg_m2,4),
            "clearColumnSpansMm":clear_columns, "clearRowSpansMm":clear_rows,
            "xDividersMm":[round(n,6) for n,_ in dx], "yDividersMm":[round(n,6) for n,_ in dy],
            "grooveLengthMm":round(groove_len,6), "pressurePlate":plate, "costLines":lines,
            "pricedCost":_money(sum(i["amount"] for i in lines if i["amount"] is not None)),
            "costReady":not missing, "missingRates":missing,
            "operationReady":False, "designReviewRequired":True, "accessCount":len(access),
            "designNotice":"Estimate only. Verify overhead glazing, support, drainage, fixing and access sash details before fabrication.",
            "grooveLengthBasis":"Internal centre lines across the supported frame only; no perimeter or unsupported overhang."}
