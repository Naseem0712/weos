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
    bays = int(s.get("bayCount",1))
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
    def section(role, finish, override=None):
        sid = override or s.get(role + "SectionId")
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
            group = "louver" if role == "louver" else "framework"
            unit = s.get(group+"CoatingUnit","kg")
            if unit not in ("kg","rft"):
                raise ValueError("Choose coating /kg or /RFT")
            coat = s.get(group+"CoatingRate", s.get(group+"CoatingRatePerKg", s.get("teakCoatingRatePerKg" if role == "louver" else "blackCoatingRatePerKg")))
            if base not in (None,"") and coat not in (None,"") and float(base)>0 and float(coat)>=0 and math.isfinite(float(base)+float(coat)):
                p.update(purchaseRate=float(base), purchaseRateUnit="kg",screenCoatingRate=float(coat),screenCoatingUnit=unit)
            else:
                p["purchaseRate"] = None
                missing.append(f"Missing {role} finished profile purchase rate")
        elif not p.get("purchaseRate"):
            missing.append(f"Missing {role} finished profile purchase rate")
        return p
    post = section("post", framework_finish)
    plot = None
    if s.get("runs") is not None:
        from WEOS.factory.shared_screen_runs import build_runs
        plot=build_runs(s,post,section,_cut_row,framework_finish,louver_finish)
        members=plot["members"];cuts=[c for c,_ in members]
        bays=plot["panelCount"];post_count=plot["postCount"];blade_count=plot["bladeCount"]
        w,h=plot["widthMm"],plot["heightMm"]
        screen_layout={"runs":plot["runs"],"closedPlot":plot["closedPlot"],"postFaceMm":plot["postFaceMm"],"bayCount":bays}
        blade_name="Per panel"; rail_name="Per panel"; blade_sid=None;gap=None
        missing.extend(plot["missing"])
    else:
        blade = section("louver", louver_finish)
        rail = None if s.get("includeRails") is False else section("rail", framework_finish)
        pf,bf = [float(p.get("faceWidthMm") or p["widthMm"]) for p in (post,blade)]
        rf = float(rail.get("faceWidthMm") or rail["widthMm"]) if rail else 0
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
        ]
        members = [(cuts[0],post)]
        if rail:
            cut = _cut_row(design_id="top-bottom-rail", bay_id=None, leaf_id=None, role="horizontal_rail", section=rail, cut_mm=clear_w, pcs=2*bays, angles=(90,90))
            cuts.append(cut); members.append((cut,rail))
        cut = _cut_row(design_id="horizontal-louver", bay_id=None, leaf_id=None, role="horizontal_louver", section=blade, cut_mm=clear_w, pcs=count*bays, angles=(90,90))
        cuts.append(cut); members.append((cut,blade))
        post_count=bays+1;blade_count=count*bays
        blade_name=blade["name"];rail_name=rail["name"] if rail else "No separate rails";blade_sid=blade["sectionId"]
        screen_layout={"bayCount":bays,"postFaceMm":pf,"louverFaceMm":bf,"railFaceMm":rf,"clearBayWidthMm":clear_w,"clearHeightMm":clear_h,"louverCountPerBay":count,"gapMm":gap,"edgeGapMm":margin}
    # A material SKU with another finish is a distinct purchased stock group.
    # Keep the actual catalogue identity on every cut and nest, not a fake SKU.
    groups = {}
    profiles = {}
    for cut,p in members:
        sid=p["sectionId"]
        key=(sid,p["finish"])
        profiles[sid]=p
        if key not in groups:
            groups[key]=(p,[])
        prior,batch=groups[key]
        if any(prior.get(k)!=p.get(k) for k in ("purchaseRate","purchaseRateUnit","screenCoatingRate","screenCoatingUnit")):
            raise ValueError("Identical SKU and finish must use the same rate and coating basis")
        batch.append(cut)
    nests = {}
    for (sid,finish),(p,batch) in groups.items():
        # unique group key separate from actual Section ID
        key = sid if sum(k[0]==sid for k in groups)==1 else sid+"|"+finish
        for cut in batch:
            cut["nestKey"]=key
        from WEOS.factory.shared_screen_stock import mixed_screen_nest
        n = mixed_screen_nest(batch,p,qty)
        n["finish"]=finish
        nests[key]=n
        if n.get("purchaseAmount") is not None and not n.get("incomplete"):
            base_amount=n["purchaseAmount"]
            rate=p.get("screenCoatingRate")
            unit=p.get("screenCoatingUnit")
            basis=n["purchaseM"]/0.3048 if unit=="rft" else n.get("purchaseKg")
            # Exact ft dimensions from mm; avoid rounding purchaseM or per-ft stock labels.
            if unit=="rft":
                basis=n["purchaseM"]/0.3048
            coat_amount=money_n(basis*rate) if rate is not None and basis is not None else 0
            n.update(baseMaterialAmount=base_amount,coatingAmount=coat_amount,coatingRate=rate,coatingUnit=unit,coatingBasisQty=basis if rate is not None else None)
            n["purchase"]["amount"] = money_n(base_amount+coat_amount)
            n["costAmount"] = n["purchase"]["amount"]
            for group in n.get("stockBreakdown",[]):
                group_basis=group["purchaseM"]/0.3048 if unit=="rft" else group.get("purchaseKg")
                group.update(coatingBasisQty=group_basis if rate is not None else None,coatingAmount=money_n(group_basis*rate) if rate is not None else 0,coatingRate=rate,coatingUnit=unit)
        if n.get("incomplete"):
            missing.extend(n.get("missing") or [])
    hardware = []
    plate_label = f"MS base plate {plate_w:g}×{plate_h:g}×{plate_t:g} mm"
    anchor_label = f"Anchor Ø{anchor_dia:g} × {anchor_len:g} mm"
    for kind, label, pcs in (
        ("plate", plate_label, post_count),
        ("anchor", anchor_label, anchors_per_post*post_count),
    ):
        rate = s.get(kind + "RatePerPc")
        rate = float(rate) if rate not in (None,"") else None
        if rate is None:
            missing.append(f"Missing {label} purchase rate")
        elif not math.isfinite(rate) or rate <= 0:
            raise ValueError(f"Enter positive {label} rate")
        hardware.append({"name":label,"catalogueId":"screen_"+kind,"qty":pcs,"unitRate":rate,"amount":money_n(rate*pcs) if rate is not None else None,"qtyBasis":"Per opening"})
    if plot: hardware.extend(plot["hardware"])
    area = (plot["areaMm2"] if plot else w*h)/SQMM_PER_SQFT
    labour = float(s["labourRatePerSft"])
    install = float(s["installationRatePerSft"])
    if not all(math.isfinite(x) and x >= 0 for x in (labour,install)):
        raise ValueError("Enter valid labour and installation rates")
    parts = {"aluminium":money_n(sum(n.get("baseMaterialAmount") or 0 for n in nests.values())),
             "coating":money_n(sum(n.get("coatingAmount") or 0 for n in nests.values())),
             "hardware":money_n(sum(x["amount"] or 0 for x in hardware if not x.get("isCharge"))*qty),
             "labour":money_n(area*qty*labour),"installation":money_n(area*qty*install)}
    if plot: parts["additionalCharges"]=money_n(plot["extra"]*qty)
    total = money_n(sum(parts.values()))
    # Commercial geometry is nominal only; the actual anchorage and span are site-engineered.
    warning = "HOLD before manufacturing: verify site dimensions, post/rail spans and base/anchor suitability, welds and louver fixing with responsible engineer."
    if plot: warning += " Multi-side plan is nominal; verify corner post orientation, angles and sliding leaf/frame, track, overlaps, hardware capacity and fixing before manufacturing. No final fabrication cut dimensions are certified."
    return {"ok":not missing,"incomplete":list(dict.fromkeys(missing)), "geometryVerified":False,
            "procurementWarnings":[warning], "sharedPrivacyScreen":True,"bayType":"fixed_louvers",
            "description":f"Fixed aluminium horizontal louver screen · {framework_finish} shared posts/rails · {louver_finish} louvers · Partial screening (open gaps)",
            "screenSpec":{"frameworkFinish":framework_finish,"louverFinish":louver_finish,"postProfile":post["name"],"railProfile":rail_name,"louverProfile":blade_name,"plate":plate_label,"anchor":anchor_label,"anchorsPerPost":anchors_per_post},
            "widthMm":w,"heightMm":h,"areaSft":area,"qty":qty,"visualWidthMm":w,
            "louverGapMm":gap,"wallPostCount":post_count,"leafCount":0,"fixedBays":[],"sharedBayCount":bays,"bladeCountTotal":blade_count,
            "frameSectionId":post["sectionId"],"louverSectionId":blade_sid,"cuts":cuts,"cutList":cuts,"nests":nests,
            "hardware":hardware,"fabricationProfiles":profiles,
            "screenLayout":screen_layout,
            "weight":{"totalKg":money_n(sum(n.get("usedKg") or 0 for n in nests.values())),"aluminiumKg":money_n(sum(n.get("usedKg") or 0 for n in nests.values())),"complete":False},
            "cost":{"total":total,"perSft":money_n(total/(area*qty)),"breakdown":parts,"factoryReady":not missing,"incomplete":missing},
            "sellingTotal":total,"sellingPerSft":money_n(total/(area*qty)),
            "costPerSft":money_n(total/(area*qty)),"warnings":[warning]}


def shared_screen_svg(q):
    w,h = q["widthMm"],q["heightMm"]
    d = q["screenLayout"]
    if d.get("runs"):
        from WEOS.factory.shared_screen_runs import plot_svg
        return plot_svg(q)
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
        if r:
            a.extend([rect(x,0,c,r,frame_colour),rect(x,h-r,c,r,frame_colour)])
        for j in range(d["louverCountPerBay"]):
            a.append(rect(x,r+d["edgeGapMm"]+j*(b+d["gapMm"]),c,b,louver_colour))
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-20 -70 {w+40} {h+140}"><text x="{w/2}" y="-20" text-anchor="middle" font-size="38">{escape(str(w))} × {escape(str(h))} mm · {d["bayCount"]} bays</text>{"".join(a)}</svg>'
