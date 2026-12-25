"""Versioned ventilator presets made from the existing C40/C50 workshop rules."""
from math import isfinite
from xml.sax.saxutils import escape

from WEOS.factory.fmt import mm_n, money_n

PRESETS = ("split", "fixed", "fixed_full", "full_cutout", "side_louver", "top_hung_fan_bottom_fixed")
SERIES = ("40mm_casement_standard", "50mm_casement_prestige")
FAN_PLACEMENTS = ("below_louvers", "above_louvers", "left_of_louvers", "right_of_louvers", "glass_cutout")
SQMM = 92903.04
FT = 304.8


def preset_plan(cfg):
    from WEOS.factory.c50_workshop import _rules, _sizes, _num, build_casement_workshop_plan
    from WEOS.factory.ventilator_catalogue import section_config
    preset = cfg.get("layoutPreset")
    series = cfg["sectionSeries"]
    if preset not in PRESETS or series not in SERIES:
        raise ValueError("Select a supported C40/C50 ventilator preset.")
    w, h = float(cfg["widthMm"]), float(cfg["heightMm"])
    if not all(isfinite(x) and x > 0 for x in (w, h)):
        raise ValueError("Enter valid ventilator dimensions.")
    rules = _rules(series)
    edge = _num(rules["frame"]["faceMm"]); face = _num(rules["mullion"]["faceMm"])
    clear_w, clear_h = _num(w)-2*edge, _num(h)-2*edge
    if min(clear_w,clear_h)<=0:
        raise ValueError("Ventilator is too small for the real casement frame.")
    left = float(cfg.get("leftWidthMm") or w*float(cfg.get("splitRatio") or .5))
    if not 0<left<w:
        raise ValueError("Invalid split width.")
    side = cfg.get("louversSide") or "left"
    if side not in ("left","right"):
        raise ValueError("Choose left or right louver side.")
    def rw(role,width):
        return {"role":role,"widthMm":width}
    diameter=float(cfg["fanDiameterMm"] if cfg.get("fanDiameterMm") is not None else 200)
    fan_placement = str(cfg.get("fanPlacement") or "below_louvers")
    if not isfinite(diameter) or diameter <= 0:
        raise ValueError("Enter a positive fan opening diameter.")
    if preset == "side_louver" and cfg.get("exhaust"):
        if fan_placement not in FAN_PLACEMENTS:
            raise ValueError("Choose a supported separate fan bay or direct glass cutout.")
        if fan_placement=="glass_cutout" and cfg.get("fanBayMm") not in (None,""):
            raise ValueError("A direct glass cutout does not use a separate fan bay dimension.")
    fan_bay_mm = None
    if preset in ("fixed_full","full_cutout"):
        rows = [(h,[rw("fan_glass" if preset=="full_cutout" else "glass",w)])]
    elif preset=="top_hung_fan_bottom_fixed":
        top=float(cfg.get("topHeightMm") or h*.5)
        if not 0<top<h:
            raise ValueError("Invalid top row height.")
        top_roles=["top_hung","fan_glass"] if side=="left" else ["fan_glass","top_hung"]
        rows=[(top,[rw(top_roles[0],left),rw(top_roles[1],w-left)]),(h-top,[rw("glass",w)])]
    else:
        roles=["glass","top_hung" if preset=="split" else "glass"]
        if preset=="side_louver":
            roles[0]="louvers"
            if cfg.get("exhaust") and fan_placement == "glass_cutout":
                roles[1]="fan_glass"
        if side=="right": roles.reverse()
        rows=[(h,[rw(roles[0],left),rw(roles[1],w-left)])]
    bands=[]; panels=[]; dividers=[]
    hs=_sizes([{"heightMm":r[0]} for r in rows],"heightMm",clear_h,face)
    y=edge
    for i,((_,raw),rh) in enumerate(zip(rows,hs),1):
        if i>1:
            dividers.append({"axis":"horizontal","x":float(edge),"y":float(y-face),"width":float(clear_w),"height":float(face)})
        ws=_sizes(raw,"widthMm",clear_w,face)
        x=edge; rr=[]
        for j,(p,pw) in enumerate(zip(raw,ws),1):
            role=p["role"]
            if j>1:
                dividers.append({"axis":"vertical","x":float(x-face),"y":float(y),"width":float(face),"height":float(rh)})
            label=f"R{i}P{j}"
            base={"role":"top_hung" if role=="top_hung" else "fix","widthMm":p["widthMm"]}
            separate = preset=="side_louver" and role=="louvers" and cfg.get("exhaust") and fan_placement!="glass_cutout"
            if separate:
                vertical=fan_placement in ("left_of_louvers","right_of_louvers")
                axis="vertical" if vertical else "horizontal"
                available=(pw if vertical else rh)-face
                cross=rh if vertical else pw
                if min(available,cross)<=_num(diameter):
                    raise ValueError("Fan opening does not fit a separately framed clear bay; enlarge the selected bay or use a glass cutout.")
                explicit=cfg.get("fanBayMm")
                # Without a measured bay size, reserve a proportional clear
                # space greater than the hole diameter. Not a manufacturer
                # housing allowance; this schematic fit is always HOLD.
                fan_size=(_num(explicit) if explicit not in (None,"") else
                          max(available/2,_num(diameter)+(available-_num(diameter))/4))
                if not _num(diameter)<fan_size<available:
                    raise ValueError("Fan opening does not fit the requested separate clear bay.")
                fan_bay_mm=float(fan_size)
                first_fan=fan_placement in ("above_louvers","left_of_louvers")
                first=fan_size if first_fan else available-fan_size
                second=available-first
                roles2=("fan_bay","louvers") if first_fan else ("louvers","fan_bay")
                base["subdivision"]={"axis":axis,"firstRatio":float(first/available),
                                     "children":[{"role":"fix"},{"role":"fix"}]}
                for k,(child_role,child_span) in enumerate(zip(roles2,(first,second)),1):
                    advance=(first+face) if k==2 else _num(0)
                    panels.append({"id":f"{label}.{k}","role":child_role,
                                   "x":float(x+advance) if vertical else float(x),
                                   "y":float(y) if vertical else float(y+advance),
                                   "widthMm":float(child_span if vertical else pw),
                                   "heightMm":float(rh if vertical else child_span)})
                dividers.append({"axis":axis,"x":float(x+first) if vertical else float(x),
                                 "y":float(y) if vertical else float(y+first),
                                 "width":float(face if vertical else pw),"height":float(rh if vertical else face)})
            else:
                panels.append({"id":label,"role":role,"x":float(x),"y":float(y),"widthMm":float(pw),"heightMm":float(rh)})
            rr.append(base)
            x+=pw+face
        bands.append({"heightMm":rows[i-1][0],"panels":rr}); y+=rh+face
    # Native plan uses the original nominal ratios and exact workshop profile set.
    layout={"bands":bands}
    plan=build_casement_workshop_plan({"width":w,"height":h,"sectionSeries":series,
             "glass":cfg.get("glassId") or cfg.get("glassLabel") or "5mm clear toughened",
             "casementLayout":layout})
    if not plan or not plan.get("cuts") or plan.get("state")=="hold":
        raise ValueError("Native casement workshop geometry cannot size this preset.")
    louver_ids={p["id"] for p in panels if p["role"]=="louvers"}
    dedicated_fan_ids={p["id"] for p in panels if p["role"]=="fan_bay"}
    non_glass=louver_ids|dedicated_fan_ids
    # Neither louvers nor a separate fan mounting bay is a glass pane.
    cuts=[c for c in plan["cuts"] if not (c["use"]=="glass_clip" and any(c["sides"].startswith(k+" ") for k in non_glass))]
    panes=[p for p in plan["panes"] if not any(p["position"].startswith(k+" ") for k in non_glass)]
    for panel in panels:
        if panel["role"]=="top_hung":
            matching=[c for c in cuts if c["use"]=="door" and c["sides"].startswith(panel["id"]+" ")]
            vertical=next((c for c in matching if "vertical" in c["sides"]),None)
            horizontal=next((c for c in matching if "horizontal" in c["sides"]),None)
            if not vertical or not horizontal:
                raise ValueError("Native sash lengths are unavailable.")
            sw,sh=horizontal["lengthM"]*1000,vertical["lengthM"]*1000
            panel["sash"]={"x":panel["x"]+(panel["widthMm"]-sw)/2,
                           "y":panel["y"]+(panel["heightMm"]-sh)/2,
                           "widthMm":sw,"heightMm":sh,"faceMm":(rules.get("dguLeaf",rules["leaf"]) if plan.get("glazingUnit")=="DGU" else rules["leaf"])["faceMm"]}
        if panel["role"].startswith("louvers"):
            # Schematic display only: the spacing and blade geometry are not
            # issued as cuts and retain mandatory fabrication review.
            panel["illustrativeSlats"]=max(1,min(7,int(panel["heightMm"]/28)))
    fan_panels=[p for p in panels if "fan" in p["role"]]
    if fan_panels and (not isfinite(diameter) or diameter<=0 or any(diameter>=min(p["widthMm"],p["heightMm"]) for p in fan_panels)):
        raise ValueError("Fan opening does not fit the selected clear bay.")
    checks=list(plan.get("checks") or [])
    for panel in fan_panels:
        panel["fan"]={"diameterMm":diameter,"centreXFromBayLeftMm":panel["widthMm"]/2,
                      "centreYFromBayTopMm":panel["heightMm"]/2,"fabricationStatus":"HOLD"}
        for pane in panes:
            if panel["role"]=="fan_glass" and pane["position"].startswith(panel["id"]+" "):
                pane["fabricationStatus"]="HOLD"
                pane["cutout"]={"shape":"circle","diameterMm":diameter,
                    "centreXFromPaneLeftMm":pane["widthMm"]/2,
                    "centreYFromPaneTopMm":pane["heightMm"]/2,
                    "verifyBeforeToughening":True}
                if diameter>=min(pane["widthMm"],pane["heightMm"]):
                    raise ValueError("Fan opening does not fit the actual glass pane.")
    if any(p["role"]=="fan_glass" for p in fan_panels):
        checks.append("Fan cutout fabrication, glass edge clearance, housing outside diameter and equipment specification require verification before glass toughening.")
    if dedicated_fan_ids:
        checks.append("Separate fan bay: confirm housing outer dimensions, mounting/infill material, support and clearance; no glass/clip or louver runs through this bay.")
    if louver_ids: checks.append("Louver blade fabrication and retention detail require vendor verification.")
    if len(dividers)!=sum(c["qty"] for c in cuts if c["use"]=="mullion"):
        raise ValueError("Ventilator geometry and native mullion count disagree.")
    return {"preset":preset,"panels":panels,"dividers":dividers,"cuts":cuts,"panes":panes,
            "checks":checks,"geometryState":"HOLD" if checks else "sized",
            "layout":layout,"glazingUnit":plan.get("glazingUnit"),"frameFaceMm":float(edge),"mullionFaceMm":float(face),"fanDiameterMm":diameter,
            **({"fanPlacement":fan_placement,"fanBayMm":fan_bay_mm} if preset=="side_louver" and cfg.get("exhaust") else {})}


def apply_preset(cfg, q):
    from WEOS.factory.design_cost import derive_casement_profile_cuts
    from WEOS.factory.product_loader import load_product
    from WEOS.factory.product_setup import derive_casement_hardware_lines,normalize_setup
    plan=preset_plan(cfg)
    p=load_product(cfg["sectionSeries"],strict=True)
    setup=normalize_setup(p["setup"])
    profile=derive_casement_profile_cuts(setup,width_mm=q["widthMm"],height_mm=q["heightMm"],
                casement_layout=plan["layout"],series_id=cfg["sectionSeries"],glass_kind=plan.get("glazingUnit") or "SGU",
                colour=q["colour"],workshop_plan={"cuts":plan["cuts"],"panes":plan["panes"]})
    if profile.get("missingClip"):
        plan["checks"].append("Exact glazing bead/clip section and matching rate are missing.")
        plan["geometryState"]="HOLD"
    rates=cfg["rates"]
    items=[]
    def add(key,label,qty,unit,rate,**extra):
        if qty>0: items.append({"key":key,"label":label,"qty":round(qty,4),"unit":unit,"rate":money_n(rate),
                               "amount":money_n(qty*rate),"color":q["colour"],**extra})
    for r in profile["lines"]:
        use=r["use"]; alias={"outer_frame":"outer","mullion":"mullion","door":"sash","glass_clip":"glass_clip"}[use]
        rate=r["unitRate"]*0.3048
        # Same vendor linear rate overrides for the original setup fields.
        override=rates.get(alias+"PerRft")
        if override is not None: rate=float(override)
        add(alias,r["name"],r["metres"]/0.3048,"rft",rate,sectionId=r["sectionId"],sides=r["sides"],pieces=r["qty"],lengthM=r["lengthM"],stock=r["stock"],weightKg=r["weightKg"])
    # Glass is gross actual pane area, not billable minimum; fan hole does not reduce procurement.
    ga=sum(p["widthMm"]*p["heightMm"] for p in plan["panes"])/SQMM
    add("glass",q["glassLabel"],ga,"sqft",float(rates.get("glassPerSqft") or 0))
    hung=sum(p["role"]=="top_hung" for p in plan["panels"])
    div=len(plan["dividers"])
    # Reuse the exact native casement hardware expansion; its mullion connector
    # rate is resolved through the existing catalogue, not a new guessed SKU.
    door_perimeter=sum(c["lengthM"]*c["qty"] for c in plan["cuts"] if c["use"]=="door")
    glazing_perimeter=sum(2*(p["widthMm"]+p["heightMm"])/1000 for p in plan["panes"])
    hardware=derive_casement_hardware_lines(setup,width_mm=q["widthMm"],height_mm=q["heightMm"],
                     door_count=hung,side_swing_doors=0,top_hung_doors=hung,mullion_count=div,
                     door_perimeter_m=door_perimeter,glazing_perimeter_m=glazing_perimeter)
    connectors=[r for r in hardware if r["name"]=="Mullion connectors"]
    if div and (len(connectors)!=1 or connectors[0]["qty"]!=2*div):
        raise ValueError("Casement mullion connector rule is unavailable for this series.")
    for r in connectors:
        add("mullion_connector",r["name"],r["qty"],"pc",r["unitRate"],source=r["source"])
    # Exact non-moving casement hardware; no generic interlock, duplicate lock
    # or stay added to the explicitly configured ventilator hinge+handle system.
    actual_names={"Casement corner cleat","Casement wings angle","Gasket — outer frame",
                  "Gasket — door outside","Gasket — glass"}
    for r in hardware:
        if r["name"] in actual_names:
            add("casement_hardware",r["name"],r["qty"],r["unit"].lower(),r["unitRate"],source=r["source"])
    a=sum(p["widthMm"]*p["heightMm"] for p in plan["panels"] if p["role"]=="louvers")/SQMM
    add("louvers","Horizontal louvers",a,"sqft",float(rates.get("louverPerSqft") or 0))
    bay_count=sum(p["role"]=="fan_bay" for p in plan["panels"])
    add("fan_mount","Dedicated fan bay mounting/infill (verify material and rate)",bay_count,"pc",float(rates.get("fanBayMountingPerPc") or 0))
    fan=sum("fan" in p["role"] for p in plan["panels"])
    add("exhaust",f"Exhaust opening Ø{mm_n(plan['fanDiameterMm'])} mm",fan,"pc",float(rates.get("fanOpeningPerPc") or 0))
    for r in q["items"]:
        if r["key"] in {"fix_mesh","labourPerSqft","installationPerSqft"}:
            items.append(r)
    if hung:
        if cfg.get("handle",True):
            add("handle","Handle · D-type (bottom)",hung,"pc",float(rates.get("handlePerPc") or 0))
        add("hinge","Casement hinges (top)",hung*q["hingesPerDoor"],"pc",float(rates.get("hingePerPc") or 0))
    q.update(items=items,bomDetails=items,panels=plan["panels"],layoutPreset=plan["preset"],
             presetPlan=plan,geometryStatus=plan["geometryState"],missingClip=bool(profile.get("missingClip")),exhaust=bool(fan),
             **({"fanPlacement":plan["fanPlacement"],"fanBayMm":plan.get("fanBayMm")} if "fanPlacement" in plan else {}),
             handle=bool(hung and cfg.get("handle",True)),hingeCount=hung*q["hingesPerDoor"],
             bomTotal=money_n(sum(x["amount"] for x in items)+q["extrasTotal"]))
    return q


def preset_svg(cfg,q):
    from WEOS.factory.ventilator_engine import (_outer_frame,_glass_with_cutout,_sash_frame,_handle_bottom,_top_hinges)
    from WEOS.factory.svg_export import _dim_line_h,_dim_line_v
    from WEOS.factory.powder_finishes import colour_structure
    plan=q["presetPlan"]; w,h=q["widthMm"],q["heightMm"]
    if any(p.get("fan") and p.get("role","").startswith("louvers") for p in plan["panels"]):
        # Preserve the saved quote snapshot; never redraw the old invalid
        # overlay as if it were an approved construction detail.
        return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 360 120" width="360" height="120"><text x="10" y="28" font-size="10">HOLD: historical fan/louver overlap.</text><text x="10" y="48" font-size="10">Edit layout to specify a separate fan bay or glass cutout.</text></svg>'
    s=210/h; x0,y0=24,28; ew,eh=w*s,h*s; stroke="#222"; sw=.65
    fans=[p for p in plan["panels"] if p.get("fan")]
    page_w=max(ew+90,230) if fans else ew+90
    page_h=eh+(112 if fans else 101)
    parts=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{page_w}" height="{page_h}" viewBox="0 0 {page_w} {page_h}" data-model-system="ventilator" data-layout-preset="{escape(plan["preset"])}">',
           '<rect width="100%" height="100%" fill="white"/>',
           f'<text x="24" y="16" font-size="11">Bathroom ventilator · {mm_n(w)}×{mm_n(h)} mm</text>']
    fill="#dfe0e8" if "frost" in q["glassColour"] else "#dcebf5"
    for p in plan["panels"]:
        x,y,pw,ph=x0+p["x"]*s,y0+p["y"]*s,p["widthMm"]*s,p["heightMm"]*s
        role=p["role"]; fan=p.get("fan")
        meta=(f' data-fan-diameter-mm="{fan["diameterMm"]}" data-fan-centre-x-mm="{fan["centreXFromBayLeftMm"]}" data-fan-centre-y-mm="{fan["centreYFromBayTopMm"]}"' if fan else "")
        parts.append(f'<g data-panel-id="{p["id"]}" data-panel-role="{role}"{meta}>')
        if role.startswith("louvers"):
            for j in range(1,p["illustrativeSlats"]+1):
                row=y+ph*j/(p["illustrativeSlats"]+2)
                parts.append(f'<rect x="{x}" y="{row}" width="{pw}" height="{ph/22}" fill="#d7dadd" stroke="{stroke}" stroke-width="{sw}" data-louver="1"/>')
        elif role=="fan_bay":
            parts.append(f'<rect x="{x}" y="{y}" width="{pw}" height="{ph}" fill="#fff" stroke="{stroke}" stroke-width="{sw}" data-fan-bay="1"/>')
        elif role=="fan_glass":
            _glass_with_cutout(parts,x,y,pw,ph,x+pw/2,y+ph/2,plan["fanDiameterMm"]*s,fill,stroke)
        else:
            parts.append(f'<rect x="{x}" y="{y}" width="{pw}" height="{ph}" fill="{fill}" data-glass="1"/>')
            if role=="top_hung":
                sash=p["sash"];sx=x0+sash["x"]*s;sy=y0+sash["y"]*s
                swidth=sash["widthMm"]*s;sheight=sash["heightMm"]*s;t=sash["faceMm"]*s
                _sash_frame(parts,sx,sy,swidth,sheight,t,stroke,sw)
                if q["handle"]: _handle_bottom(parts,sx+t,sy+sheight-t,max(1,swidth-2*t),t)
                _top_hinges(parts,sx,sy,swidth,t,q["hingesPerDoor"],stroke,scale=s)
        if fan:
            # Actual hole diameter, illustrative housing/blades entirely
            # contained within that hole. Housing fit is unverified.
            cx,cy=x+pw/2,y+ph/2;r=fan["diameterMm"]*s/2
            parts.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="#fff" stroke="#353c44" stroke-width="1.1" data-fan-housing="schematic"/>')
            parts.append(f'<circle cx="{cx}" cy="{cy}" r="{r*.92}" fill="#f6f7f9" stroke="#7b8186" stroke-width=".55"/>')
            for j in range(6):
                ang=j*60
                parts.append(f'<path d="M {cx+r*.16},{cy} Q {cx+r*.48},{cy-r*.48} {cx+r*.76},{cy-r*.23} Q {cx+r*.85},{cy+r*.04} {cx+r*.29},{cy+r*.20} Z" transform="rotate({ang} {cx} {cy})" fill="#8f979e" stroke="#42484d" stroke-width=".45" data-fan-blade="schematic"/>')
            parts.append(f'<circle cx="{cx}" cy="{cy}" r="{r*.18}" fill="#4e555b" stroke="#303438" stroke-width=".6" data-fan-hub="schematic"/>')
            # Fan type/diameter are placed in the footer, not within the
            # available glazing or near the lower frame. No text intersects blades.
        label_y=y+ph/2 if role=="top_hung" else y+ph-5
        if role=="top_hung":
            # Standard elevation opening symbol inside the actual glazed sash,
            # away from the handle and with a clear central label.
            parts.append(f'<path d="M {sx+t},{sy+sheight-t} L {sx+swidth/2},{sy+t} L {sx+swidth-t},{sy+sheight-t}" fill="none" stroke="#737b82" stroke-width=".45" stroke-dasharray="3 2"/>')
        if role.startswith("louvers"):
            label_y=y+ph-3
        if not fan:
            parts.append(f'<text x="{x+pw/2}" y="{label_y}" font-size="8" text-anchor="middle">{escape(role.replace("_"," "))}</text>')
        parts.append('</g>')
    for d in plan["dividers"]:
        parts.append(f'<rect x="{x0+d["x"]*s}" y="{y0+d["y"]*s}" width="{d["width"]*s}" height="{d["height"]*s}" fill="#eee" stroke="{stroke}" stroke-width="{sw}" data-mullion="1" data-axis="{d["axis"]}"><title>Casement divider visible face {plan["mullionFaceMm"]:g} mm</title></rect>')
    _outer_frame(parts,x0,y0,ew,eh,plan["frameFaceMm"]*s,stroke,sw)
    parts.append(f'<text x="{x0}" y="{eh+89-18}" font-size="7">Frame face {plan["frameFaceMm"]:g} mm · divider {plan["mullionFaceMm"]:g} mm</text>')
    _dim_line_h(parts,tx=float,ty=float,x0=x0,x1=x0+ew,y=y0+eh+20,text=f"{mm_n(w)} mm",text_y=y0+eh+30,font=10)
    _dim_line_v(parts,tx=float,ty=float,y0=y0,y1=y0+eh,x=x0+ew+20,text=f"{mm_n(h)} mm",text_x=x0+ew+30,font=10)
    if fans:
        mounting="separate fan bay" if any(p["role"]=="fan_bay" for p in fans) else "glass cutout"
        parts.append(f'<text data-fan-spec="1" x="{x0}" y="{eh+84}" font-size="8">Fan Ø{mm_n(plan["fanDiameterMm"])} mm · {mounting}</text>')
    if plan["geometryState"]=="HOLD":
        parts.append(f'<text x="24" y="{eh+(100 if fans else 91)}" font-size="9" fill="#a60">Fabrication verification required</text>')
    parts.append("</svg>")
    return colour_structure("\n".join(parts),None if cfg.get("cadPreview") else q["colour"],"ventilator")
