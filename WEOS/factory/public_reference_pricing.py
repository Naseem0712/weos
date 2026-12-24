"""Public commercial tariffs, not manufacturing costing.

Snapshot of existing public seller catalogue/visible price bands. No tenant
purchase costs, private quotes or markup inputs consulted. Source evidence:
Naseem0712/woodenmaxwebsite@4bbc64882160ec2baf0b4e1c584836a3b41079fc
data/products.json and the named public product buying summaries (23 Dec 2026).
The public catalogue, not legacy calculator hardcoded values, is authoritative.
These are indicative budget estimates, never engineering or order approval.
"""
from decimal import Decimal, ROUND_HALF_UP
from math import hypot, isfinite

SQFT=Decimal("92903.04")
FT=Decimal("304.8")
# Published package selling tariffs only. No cost-derived multiplier.
SHOWER_TARIFFS = {
    "shower16x45": {
        "glass":"8mm_toughened",
        "hinged":("826.1", {"matt_black":"5203"}),
        "sliding":("826.1", {"matt_black":"7513"}),
    },
    "shower_frameless": {
        "glass":"10mm_toughened",
        "hinged":("445.5", {"matt_black":"6358","mill_finish":"5203","gold":"6358","rose_gold":"8668"}),
        "sliding":("572", {"matt_black":"7513","mill_finish":"6358","gold":"7513"}),
    },
}
# Visible public category planning bands. These are ranges, not a calculated
# sale for a particular structural configuration. Actual fitting scope stated.
BANDS = {
    "railing": ("1850","2850","rft","Balcony glass railing category, Telangana fitted planning rate."),
    "staircase": ("2450","3350","slope_rft","Staircase glass railing category, Telangana fitted planning rate along slope."),
    "aluminium_louver": ("450","950","sqft","Fixed aluminium facade louver category, Telangana installed planning rate."),
    "iron_grill": ("220","330","sqft","Standard MS security grill category, Telangana fitted planning rate."),
    "pergola": ("1400","2500","sqft","Fixed profile pergola category, Telangana supply and fitting planning rate."),
}
MISSING = {
    "folding":"Published folding-door packages refer to 50/52 mm systems, not this 29 mm / 5 mm native design. Confirm the selling tariff for the actual series and hardware.",
    "iron_gate":"The published sliding gate budget covers different reference construction and size. The exact MS section, track, wheels, coating and fabrication selling tariff must be confirmed.",
    "cladding":"Only sheet material prices are published for this cladding family. Confirm the selected panel thickness, support frame, cutting and fitting tariff for a complete estimate.",
    "skylight":"The published planning example uses laminated overhead glazing. Confirm the required safety glazing and structural/fitting schedule for this native preview before estimating.",
    "ventilator":"The read-only split ventilator design has no verified combined fixed/top-hung frame, glass and hardware selling tariff.",
}

def _money(value):
    return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def shower_options(product):
    t=SHOWER_TARIFFS[product]
    by_layout={kind:list(t[kind][1]) for kind in ("hinged","sliding")}
    return {"layouts":["hinged","sliding"], "glass":[t["glass"]], "defaultGlass":t["glass"],
            "finishes":list(dict.fromkeys(by_layout["hinged"]+by_layout["sliding"])),
            "finishesByLayout":by_layout, "defaultFinish":"matt_black",
            "limits":{"maximumHeightMm":2438.4, "hingedWidthMm":[700,2400],"slidingWidthMm":[1200,1828.8]},
            "priceBasis":"public_selling_tariff", "priceScope":"Supply only, before GST, delivery and fitting"}


def shower_preview(product,w,h,qty,layout,glass,finish):
    """Validated straight-opening design, with exact package tariff separated from native config."""
    if product not in SHOWER_TARIFFS or layout not in ("hinged","sliding"):
        raise ValueError("Unsupported shower layout")
    t=SHOWER_TARIFFS[product]
    if glass!=t["glass"] or finish not in t[layout][1]:
        raise ValueError("No verified selling tariff for this shower glass/finish/layout")
    if not (1000<=h<=2438.4 and (700<=w<=2400 if layout=="hinged" else 1200<=w<=1828.8)):
        raise ValueError("Outside standard straight shower tariff dimensions; check design and clearance")
    profile = product=="shower16x45"
    cfg={"widthMm":w,"heightMm":h,"operation":layout,"shape":"straight",
         "frameKind":"profile" if profile else "frameless","glassThicknessMm":8 if profile else 10,
         "glassKind":"plain","glassColour":"clear","glassToughened":True,"colour":finish,
         "hardwareFinish":finish,"handleName":"Towel handle" if profile else "Round knob handle",
         "hingesPerDoor":3,"hingeType":"butterfly" if not profile else "casement"}
    # Subject to site verification; choose explicit door width rather than silently
    # letting a wide shower have an oversized hinged leaf. Published area tariff
    # applies to the full opening and one door package.
    if layout=="hinged": cfg["doorWidthMm"]=min(max(w*.55,600),900,w-80)
    if profile and layout=="sliding": cfg["handleName"]="Towel handle"
    from WEOS.factory.shower_engine import compute_shower
    q=compute_shower(cfg)
    if q.get("doorCount")!=1 or q.get("fixCount")!=1 or q.get("slideCount")!=(1 if layout=="sliding" else 0):
        raise ValueError("Native shower layout differs from the published one-door package")
    rate,package=t[layout]
    area=Decimal(str(w))*Decimal(str(h))/SQFT
    unit=(area*Decimal(rate)+Decimal(package[finish])).quantize(Decimal("0.01"),rounding=ROUND_HALF_UP)
    total=_money(unit*qty)
    price={"unitPrice":float(unit),"lineTotal":total,"currency":"INR"}
    return cfg,q,price


def category_budget(product,w,h,qty):
    """Only published category ranges; no extrapolation of fixed-size package prices."""
    band=BANDS.get(product)
    if not band:return None
    lo,hi,measure,scope=band
    if measure=="sqft": basis=Decimal(str(w))*Decimal(str(h))/SQFT
    elif measure=="rft": basis=Decimal(str(w))/FT
    else: basis=Decimal(str(hypot(w,h)))/FT
    if not basis.is_finite() or basis<=0:return None
    billable=basis*qty
    return {"budget_min_before_gst":_money(billable*Decimal(lo)),
            "budget_max_before_gst":_money(billable*Decimal(hi)),
            "budget_basis":scope+" This is a category-level budget, not an exact price for the displayed sections or hardware. GST, transport and special site work extra; outside Telangana supply only, confirm separately.",
            "budget_measure":measure,"budget_quantity":float(billable.quantize(Decimal("0.001"),rounding=ROUND_HALF_UP)),
            "currency":"INR"}

GATE_LAYOUTS = [f"{movement}:{orient}:{pattern}"
                for movement in ("sliding","swing","folding","fold-slide")
                for orient in ("v","h") for pattern in ("uniform","mixed")]

def gate_options():
    return {"layouts":GATE_LAYOUTS,"glass":[],"defaultGlass":None,
            "finishes":["matt_black"],"defaultFinish":"matt_black",
            "layoutMeaning":"movement:v(vertical)/h(horizontal):uniform/mixed; folding uses 2+2 leaves",
            "priceBasis":"existing_public_louver_gate_estimator",
            "limits":{"widthMm":[900,6500],"heightMm":[900,3200],"swingWidthMaxMm":3048},
            "priceScope":"Standard coated supply package; GST, lock, delivery, concrete and fitting excluded; folding guides excluded."}

def gate_preview(w,h,qty,layout):
    from WEOS.factory.woodenmax_louver_gate_estimate import WoodenMaxLouverGateEstimateBody,woodenmax_louver_gate_estimate
    from WEOS.factory.woodenmax_cnc_louver_estimate import CNCRatesUnavailable
    if layout not in GATE_LAYOUTS or not (900<=w<=6500 and 900<=h<=3200) or int(w)!=w or int(h)!=h:
        raise ValueError("Unsupported gate configuration")
    movement,orient,pattern=layout.split(":")
    if movement=="fold-slide": movement="folding-sliding"
    try:
        q=woodenmax_louver_gate_estimate(WoodenMaxLouverGateEstimateBody(
            widthMm=int(w),heightMm=int(h),movement=movement,orientation="vertical" if orient=="v" else "horizontal",
            pattern=pattern,clearGapMm=25,outerWallMm=3,coated=True,installationRegion="none",hardwarePolicy="20261216-heavy",handle="standard"))
    except CNCRatesUnavailable:
        return None,None
    subtotal=q.get("supplyTotal")
    price={"unitPrice":subtotal,"lineTotal":_money(Decimal(str(subtotal))*qty)} if isinstance(subtotal,(int,float)) and isfinite(subtotal) and subtotal>0 else None
    return q,price

def gate_public_geometry(q):
    """Expose only commercial configuration details; no internal costing components."""
    geo=q["geometry"]
    sizes=sorted({(b["faceMm"],b["depthMm"],b["wallMm"]) for leaf in geo["leaves"] for b in leaf["bars"]})
    return {"frame_mm":[geo["outerFaceMm"],geo["outerFaceMm"],geo["outerWallMm"]],
            "infill_sections_mm":[list(x) for x in sizes],"clear_gap_mm":geo["clearGapMm"],
            "orientation":geo["orientation"],"leaf_count":len(geo["leaves"])}

def gate_svg(q):
    # Render the exact section geometry of the public website estimator.
    g=q["geometry"];w=q["widthMm"];h=q["heightMm"];f=g["outerFaceMm"]
    pad=max(w,h)*.055
    parts=[f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{-pad} {-pad} {w+2*pad} {h+3*pad}">']
    for leaf in g["leaves"]:
        x=leaf["xMm"];lw=leaf["widthMm"];lh=leaf["heightMm"]
        parts.append(f'<rect x="{x}" y="0" width="{lw}" height="{lh}" fill="#272727" stroke="#111" stroke-width="2"/>')
        parts.append(f'<rect x="{x+f}" y="{f}" width="{leaf["innerWidthMm"]}" height="{leaf["innerHeightMm"]}" fill="#edf1f4"/>')
        for b in leaf["bars"]:
            if g["orientation"]=="vertical":
                bx=x+f+b["offsetMm"];by=f;bw=b["faceMm"];bh=b["lengthMm"]
            else:
                bx=x+f;by=f+b["offsetMm"];bw=b["lengthMm"];bh=b["faceMm"]
            parts.append(f'<rect x="{bx}" y="{by}" width="{bw}" height="{bh}" fill="#343434"/>')
    parts.append(f'<text x="{w/2}" y="{h+pad*.65}" text-anchor="middle" font-size="{pad*.4}" fill="#333">{w} × {h} mm | {g["orientation"]} | {g["clearGapMm"]} mm clear gap</text></svg>')
    return "".join(parts)
