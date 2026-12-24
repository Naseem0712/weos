"""Opt-in fixed horizontal shared-post screen; no moving-gate assumptions."""
from __future__ import annotations

import math
from xml.sax.saxutils import escape

from WEOS.factory.fmt import money_n
from WEOS.factory.structural_catalogue import get_structural_section


def compute_shared_privacy_screen(cfg):
    from WEOS.factory.gate_engine import _cut_row, _nest_by_section, SQMM_PER_SQFT
    s = cfg["sharedPrivacyScreen"]
    w, h = float(cfg["widthMm"]), float(cfg["heightMm"])
    qty = int(cfg.get("qty") or 1)
    bays = int(s["bayCount"])
    if not 1 <= bays <= 100 or not 1 <= qty <= 500:
        raise ValueError("Enter between 1 and 100 bays and a valid quantity")
    missing = []
    framework_finish = str(s.get("frameworkFinish") or "Black").strip()
    louver_finish = str(s.get("louverFinish") or "Exterior Teak Wood").strip()
    if not framework_finish or not louver_finish or max(len(framework_finish),len(louver_finish)) > 80:
        raise ValueError("Enter framework and louver finish names")
    def positive(key, default, integer=False):
        value = float(s.get(key,default))
        if not math.isfinite(value) or value <= 0 or (integer and (value != int(value) or value > 100)):
            raise ValueError(f"Enter valid {key}")
        return int(value) if integer else value
    plate_w,plate_h,plate_t = [positive(k,v) for k,v in (("plateWidthMm",200),("plateHeightMm",200),("plateThicknessMm",12))]
    anchor_dia,anchor_len = [positive(k,v) for k,v in (("anchorDiameterMm",10),("anchorLengthMm",100))]
    anchors_per_post = positive("anchorsPerPost",4,True)
    def section(role, finish):
        sid = s.get(role + "SectionId")
        p = get_structural_section(sid) if sid else None
        if not p or p.get("material") != "aluminium" or p.get("shape") != "hollow_rect" or sid not in (p.get("sectionId"),p.get("id"),p.get("code")):
            raise ValueError(f"Select exact aluminium {role} section")
        p = dict(p, finish=finish)
        # Quote-only rate (including finish as explicitly confirmed).
        rate = s.get(role + "RatePerKg")
        if rate is not None and rate != "":
            rate = float(rate)
            if not math.isfinite(rate) or rate <= 0:
                raise ValueError(f"Enter a positive {role} rate")
            p.update(purchaseRate=rate, purchaseRateUnit="kg")
        elif not s.get(role+"CatalogueRateIncludesFinish"):
            base = s.get("baseAluminiumRatePerKg")
            if base in (None, "") and p.get("purchaseRateUnit") == "kg":
                base = p.get("purchaseRate")
            coat = s.get("louverCoatingRatePerKg" if role == "louver" else "frameworkCoatingRatePerKg", s.get("teakCoatingRatePerKg" if role == "louver" else "blackCoatingRatePerKg"))
            if base not in (None,"") and coat not in (None,"") and float(base)>0 and float(coat)>=0 and math.isfinite(float(base)+float(coat)):
                p.update(purchaseRate=float(base)+float(coat), purchaseRateUnit="kg")
            else:
                p["purchaseRate"] = None
                missing.append(f"Missing {role} finished profile purchase rate")
        elif not p.get("purchaseRate"):
            missing.append(f"Missing {role} finished profile purchase rate")
        return p
    post = section("post", framework_finish)
    blade = section("louver", louver_finish)
    rail = section("rail", framework_finish)
    if blade["sectionId"] == post["sectionId"] or blade["sectionId"] == rail["sectionId"]:
        raise ValueError("Select distinct louver SKU from framework members")
    if rail["sectionId"] == post["sectionId"] and rail.get("purchaseRate") != post.get("purchaseRate"):
        raise ValueError("Identical framework profile SKUs must have the same rate")
    pf, bf, rf = [float(p.get("faceWidthMm") or p["widthMm"]) for p in (post, blade, rail)]
    gap = float(s["targetGapMm"])
    clear_w = (w - (bays + 1)*pf)/bays
    clear_h = h - 2*rf
    if min(clear_w, clear_h, gap) <= 0 or bf > clear_h:
        raise ValueError("Shared posts, rails and louvers do not fit this opening")
    count = max(1, math.floor((clear_h + gap)/(bf + gap)))
    # Preserve the specified gap rather than implying opacity; equal edge margins.
    margin = (clear_h - count*bf - (count-1)*gap)/2
    if margin < -1e-7:
        raise ValueError("Louver pattern does not fit")
    cuts = [
        _cut_row(design_id="shared-post", bay_id=None, leaf_id=None, role="shared_post", section=post, cut_mm=h, pcs=bays+1, angles=(90,90)),
        _cut_row(design_id="top-bottom-rail", bay_id=None, leaf_id=None, role="horizontal_rail", section=rail, cut_mm=clear_w, pcs=2*bays, angles=(90,90)),
        _cut_row(design_id="horizontal-louver", bay_id=None, leaf_id=None, role="horizontal_louver", section=blade, cut_mm=clear_w, pcs=count*bays, angles=(90,90)),
    ]
    profiles = {p["sectionId"]:p for p in (post, rail, blade)}
    nests = _nest_by_section(cuts, sections=profiles, kerf_mm=3, trim_mm=5, qty=qty)
    for sid, n in nests.items():
        n["finish"] = profiles[sid]["finish"]
        # Finished full stock cost; user purchases complete bars.
        if n.get("purchaseAmount") is not None and not n.get("incomplete"):
            n["purchase"]["amount"] = n["purchaseAmount"]
            n["costAmount"] = n["purchaseAmount"]
        if n.get("incomplete"):
            missing.extend(n.get("missing") or [])
    hardware = []
    plate_label = f"MS base plate {plate_w:g}×{plate_h:g}×{plate_t:g} mm"
    anchor_label = f"Anchor Ø{anchor_dia:g} × {anchor_len:g} mm"
    for kind, label, pcs in (
        ("plate", plate_label, bays+1),
        ("anchor", anchor_label, anchors_per_post*(bays+1)),
    ):
        rate = s.get(kind + "RatePerPc")
        rate = float(rate) if rate not in (None,"") else None
        if rate is None:
            missing.append(f"Missing {label} purchase rate")
        elif not math.isfinite(rate) or rate <= 0:
            raise ValueError(f"Enter positive {label} rate")
        hardware.append({"name":label,"catalogueId":"screen_"+kind,"qty":pcs,"unitRate":rate,"amount":money_n(rate*pcs) if rate is not None else None,"qtyBasis":"Per opening"})
    area = w*h/SQMM_PER_SQFT
    labour = float(s["labourRatePerSft"])
    install = float(s["installationRatePerSft"])
    if not all(math.isfinite(x) and x >= 0 for x in (labour,install)):
        raise ValueError("Enter valid labour and installation rates")
    parts = {"aluminium":money_n(sum(n.get("costAmount") or 0 for n in nests.values())),
             "hardware":money_n(sum(x["amount"] or 0 for x in hardware)*qty),
             "labour":money_n(area*qty*labour),"installation":money_n(area*qty*install)}
    total = money_n(sum(parts.values()))
    # Commercial geometry is nominal only; the actual anchorage and span are site-engineered.
    warning = "HOLD before manufacturing: verify site dimensions, post/rail spans and base/anchor suitability, welds and louver fixing with responsible engineer."
    return {"ok":not missing,"incomplete":list(dict.fromkeys(missing)), "geometryVerified":False,
            "procurementWarnings":[warning], "sharedPrivacyScreen":True,"bayType":"fixed_louvers",
            "description":f"Fixed aluminium horizontal louver screen · {framework_finish} shared posts/rails · {louver_finish} louvers · Partial screening (open gaps)",
            "screenSpec":{"frameworkFinish":framework_finish,"louverFinish":louver_finish,"postProfile":post["name"],"railProfile":rail["name"],"louverProfile":blade["name"],"plate":plate_label,"anchor":anchor_label,"anchorsPerPost":anchors_per_post},
            "widthMm":w,"heightMm":h,"areaSft":area,"qty":qty,"visualWidthMm":w,
            "louverGapMm":gap,"wallPostCount":bays+1,"leafCount":0,"fixedBays":[],"sharedBayCount":bays,"bladeCountTotal":count*bays,
            "frameSectionId":post["sectionId"],"louverSectionId":blade["sectionId"],"cuts":cuts,"cutList":cuts,"nests":nests,
            "hardware":hardware,"fabricationProfiles":profiles,
            "screenLayout":{"bayCount":bays,"postFaceMm":pf,"louverFaceMm":bf,"railFaceMm":rf,"clearBayWidthMm":clear_w,"clearHeightMm":clear_h,"louverCountPerBay":count,"gapMm":gap,"edgeGapMm":margin},
            "weight":{"totalKg":money_n(sum(n["usedKg"] for n in nests.values())),"aluminiumKg":money_n(sum(n["usedKg"] for n in nests.values())),"complete":False},
            "cost":{"total":total,"perSft":money_n(total/(area*qty)),"breakdown":parts,"factoryReady":not missing,"incomplete":missing},
            "sellingTotal":total,"sellingPerSft":money_n(total/(area*qty)),
            "costPerSft":money_n(total/(area*qty)),"warnings":[warning]}


def shared_screen_svg(q):
    w,h = q["widthMm"],q["heightMm"]
    d = q["screenLayout"]
    p,r,b,c = [d[k] for k in ("postFaceMm","railFaceMm","louverFaceMm","clearBayWidthMm")]
    def rect(x,y,u,v,colour):
        return f'<rect x="{x}" y="{y}" width="{u}" height="{v}" fill="{colour}" stroke="#555" stroke-width="2"/>'
    a=[]
    def swatch(name):
        name=name.casefold()
        return ("#1f1f1f" if "black" in name else "#ad7547" if any(x in name for x in ("teak","wood")) else "#ddd" if "white" in name else "#999")
    frame_colour=swatch(q["screenSpec"]["frameworkFinish"])
    louver_colour=swatch(q["screenSpec"]["louverFinish"])
    for i in range(d["bayCount"]+1):
        a.append(rect(i*(p+c),0,p,h,frame_colour))
    for i in range(d["bayCount"]):
        x=p+i*(p+c)
        a.extend([rect(x,0,c,r,frame_colour),rect(x,h-r,c,r,frame_colour)])
        for j in range(d["louverCountPerBay"]):
            a.append(rect(x,r+d["edgeGapMm"]+j*(b+d["gapMm"]),c,b,louver_colour))
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-20 -70 {w+40} {h+140}"><text x="{w/2}" y="-20" text-anchor="middle" font-size="38">{escape(str(w))} × {escape(str(h))} mm · {d["bayCount"]} bays</text>{"".join(a)}</svg>'
