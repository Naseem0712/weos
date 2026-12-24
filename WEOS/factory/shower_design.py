"""Shower-only options integrated with the existing partition quote pipeline."""
from __future__ import annotations

from math import ceil, isfinite
from WEOS.factory.fmt import money_n
from WEOS.factory.product_loader import load_product
from WEOS.factory.glass_catalogue import CLEAR_TUFF_RATE_PER_SFT
from WEOS.factory.glass_partition_engine import (
    partition_catalogue, partition_glass_library_item, partition_library_rate,
)
from WEOS.factory.shower_costing import (
    shower_glass_thickness, shower_hardware_rows, shower_price_totals, shower_stock_glass, shower_hinge_height,
)

FT = 304.8
CHOKHAT_STOCK_MM = 10 * FT
CHOKHAT_STOCK_RATES = {"matt_black": 3500, "black": 3500, "black_texture": 3500,
                       "brush_gold": 3800, "brushed_gold": 3800, "rose_gold": 3800,
                       "glossy_rose_gold": 3800, "rose_gold_glossy": 3800}


SLIM_CHOKHAT_STOCK_MM = 3000.0
SLIM_CHOKHAT_RATES = {"matt_black": 1950, "black": 1950, "black_texture": 1950,
                     "brush_gold": 2250, "brushed_gold": 2250, "rose_gold": 2250,
                     "glossy_rose_gold": 2250, "rose_gold_glossy": 2250}
TOWEL_HANDLE_RATES = {key: (750 if amount == 1950 else 1250) for key, amount in SLIM_CHOKHAT_RATES.items()}
TOWEL_HANDLE_RATES["gold"] = 1250

def shower_profile_stock_count(members, stock_mm, *, section="profile"):
    """Pack whole members into purchasable lengths without mixing sections."""
    stock_mm=float(stock_mm)
    if not isfinite(stock_mm) or stock_mm<=0:
        raise ValueError(f"Enter a positive stock length for {section}.")
    lengths=tuple(sorted((float(x) for x in members),reverse=True))
    if any(not isfinite(x) or x<=0 for x in lengths):
        raise ValueError(f"Invalid {section} member dimensions.")
    if any(x>stock_mm for x in lengths):
        raise ValueError(f"A {section} member exceeds the {stock_mm/FT:g} ft stock length. Use approved longer stock or revise the design.")
    # Start with a real packing. Search for a better one only if there is room to improve.
    remaining=[]
    for part in lengths:
        idx=min((i for i,v in enumerate(remaining) if v>=part),key=remaining.__getitem__,default=-1)
        if idx==-1:
            remaining.append(stock_mm-part)
        else:
            remaining[idx]-=part
    best=len(remaining)
    lower=ceil(sum(lengths)/stock_mm)
    limit=30000
    seen=set()
    def search(i, free):
        nonlocal best,limit
        limit-=1
        if limit<=0 or best==lower or len(free)>=best:
            return
        if i==len(lengths):
            best=len(free)
            return
        key=i,free
        if key in seen:
            return
        seen.add(key)
        n=lengths[i]
        for j, room in enumerate(free):
            if room>=n and (j==0 or room!=free[j-1]):
                search(i+1,tuple(sorted(free[:j]+(room-n,)+free[j+1:])))
        search(i+1,tuple(sorted(free+(stock_mm-n,))))
    if len(lengths)<=100 and best>lower:
        search(0,())
    return best


def shower_chokhat_stock_count(members, stock_mm=CHOKHAT_STOCK_MM):
    return shower_profile_stock_count(members,stock_mm,section="chokhat")


def _n(value, default=0):
    if value in (None, ""):
        return default
    n = float(value)
    if not isfinite(n) or n < 0:
        raise ValueError("Enter a valid non-negative dimension or rate")
    return n

def _origin(value):
    key=str(value or "").strip().lower()
    return key if key in ("indian","imported") else None


def geometry_settings(cfg, q):
    w, h = q["widthMm"], q["heightMm"]
    door_side = q.get("doorSide") or "right"
    fixed_width = sum(p["widthMm"] for p in q["panels"] if p.get("wall")=="front" and p["role"]=="fix")
    if fixed_width>=w: fixed_width=0
    on = cfg.get("halfWall") is True
    wall_side = cfg.get("halfWallSide") or "left"
    return dict(operation=q["operation"], half_wall_width_mm=_n(cfg.get("halfWallWidthMm"),w/2) if on else 0,
                half_wall_height_mm=_n(cfg.get("halfWallHeightMm"),h/2) if on else 0,
                half_wall_side=wall_side if on else ("right" if door_side=="left" else "left"),
                outer_frame=q.get("outerChokhat",cfg.get("outerChokhat",not q["frameless"])),
                return_width_mm=(q.get("depthMm") or 0) if q["shape"]=="L" else 0,
                return_side=cfg.get("returnSide") or "left",
                swing=cfg.get("swingDirection") or "out", fixed_width_mm=fixed_width if not on else 0)

def quote_shower_design(cfg, q):
    from WEOS.factory.shower_geometry import shower_geometry, outer_shower_jambs
    rates = dict(cfg.get("rates") or {})
    selected_chokhat = cfg.get("chokhatCutProfile")
    chokhat_name = ({"slim": "Slim Chokhat", "35mm": "35 mm Chokhat"}.get(selected_chokhat)
                    or cfg.get("chokhat") or "22×50 mm")
    finish_key = str(cfg.get("powderCoatId") or q.get("colour") or "").strip().lower().replace("-", "_").replace(" ", "_")
    slim = chokhat_name.casefold().replace(" ", "") == "slimchokhat"
    defaults = partition_catalogue()
    frameless = q["frameless"]
    thk = shower_glass_thickness(cfg, frameless=frameless)
    treatment = str(cfg.get("glassTreatment") or "none")
    if treatment not in {"none","nr","frosting","nano_coating","ready_nano"}:
        raise ValueError("Choose a supported shower glass treatment")
    kind = str(cfg.get("glassKind") or "plain")
    colour = str(cfg.get("glassColour") or "clear")
    if kind not in {"plain","fluted"} or colour not in {"clear","grey","brown","black"}:
        raise ValueError("Choose a supported shower glass type and colour")
    if cfg.get("doorCloser") and cfg.get("floorSpring"):
        raise ValueError("Choose a door closer or a floor spring, not both")
    if treatment=="ready_nano":
        kind, colour = "plain","clear"
    label = f"{thk} mm {colour} {'fluted' if kind=='fluted' else 'plain'} toughened"
    suffix = {"nr":"NR work","frosting":"Frosted","nano_coating":"Applied nano coat","ready_nano":"Imported ready-made nano-coated"}.get(treatment)
    if suffix: label += f" · {suffix}"
    glass_id = ("10mm_ready_nano" if treatment=="ready_nano" else f"fluted_{thk}_{colour}_tuff" if kind=="fluted" else
                f"{thk}mm_toughened" if colour=="clear" else f"{thk}mm_{colour}_toughened")
    glass_rate = _n(rates.get("glassPerSqft"),None)
    if glass_rate is None:
        if treatment=="ready_nano":
            glass_rate = defaults["readyNanoRate"]
        else:
            item = partition_glass_library_item(glass_id,thk)
            glass_rate = partition_library_rate(item)
            if glass_rate is None:
                glass_rate = defaults["flutedRates"].get(str(thk),{}).get(colour) if kind=="fluted" else CLEAR_TUFF_RATE_PER_SFT.get(thk)
    runs=q.get("showerRuns")
    folding=q["operation"]=="folding" and not runs
    jambs=[side for side in ("left","right") if folding and cfg.get("foldJamb"+side.title()) is True]
    outer = q["operation"] not in ("sliding","folding") and cfg.get("outerChokhat",not frameless) is True
    q["outerChokhat"] = outer
    half = cfg.get("halfWall") is True
    geometry = geometry_settings(cfg,q)
    if (half or folding) and q["shape"] not in ("straight","L"):
        raise ValueError("Half-wall and folding showers support straight or L layouts")
    if folding:
        geometry["folding_jambs"]=jambs
        # Folding occupies the full front span unless a masonry bay is in use.
        geometry["fixed_width_mm"]=0
    if half or folding:
        model = shower_geometry(q["widthMm"],q["heightMm"],**geometry)
        role_map={"fixed":"fix","fixed-above-wall":"fix","fixed_above_wall":"fix","sliding":"sliding","hinged":"openable","return":"fix"}
        panels=[]
        for p in model["panels"]:
            role=("folding" if p["kind"]=="fold" else
                  {"sliding":"sliding","hinged":"openable"}.get(q["operation"],"fix") if p["kind"]=="door"
                  else role_map.get(p["kind"],"fix"))
            panels.append({"role": role, "label": "Folding leaf" if role=="folding" else str(p["kind"]).replace("_"," ").replace("-"," ").title(),
                           "widthMm":p["width_mm"],"heightMm":p["height_mm"], "sillMm":p.get("sill_mm",0),
                           "wall":"front" if p["plane"]=="front" else "return_a"})
        q["doorSide"] = "right" if geometry["half_wall_side"]=="left" else "left"
        q["hingeSide"] = q["doorSide"] if q["operation"]=="hinged" else None
        q["slidingSide"] = geometry["half_wall_side"] if q["operation"]=="sliding" else None
    else:
        panels=[p for p in q["panels"] if p.get("role") in ("fix","sliding","openable")]
    if not runs and cfg.get("hingeType")=="glass_to_glass" and q["operation"]=="hinged":
        door_side = q.get("doorSide") or "right"
        joins_return = q["shape"]=="L" and geometry["return_side"]==door_side
        joins_fixed = not half and any(p.get("role")=="fix" and p.get("wall")=="front" for p in panels)
        if not (joins_return or joins_fixed):
            raise ValueError("Glass-to-glass hinges need a full-height adjacent fixed pane. Use wall-to-glass at this half-wall opening.")
        if joins_fixed and not joins_return:
            geometry["hinge_mount"]="meeting"
            q["hingeSide"]="left" if door_side=="right" else "right"
    mitred_leaf = not frameless and q["operation"] in ("hinged","fixed","mixed")
    hinge_height = (shower_hinge_height(cfg) if q["operation"] in ("hinged","mixed") and not frameless else 100)
    geometry.update(mitred_leaf=mitred_leaf, mitred_chokhat=outer, hinge_height_mm=hinge_height,
                    hinges=int(cfg.get("hingesPerDoor") or cfg.get("hingeCount") or 3),glass_kind=kind,glass_colour=colour,
                    frame_face_mm=defaults["profileFaceMm"], rail_face_mm=defaults["horizontalFaceMm"],
                    rail_collar_mm=defaults["horizontalCollarMm"], track_face_mm=defaults["topTrackMm"],
                    sliding_bottom_gap_mm=defaults["slidingBottomGapMm"], fixed_bottom_gap_mm=defaults["fixedBottomGapMm"],
                    glass_treatment=treatment,frame_colour=str(q.get("colour") or "matt_black"),
                    hardware_finish=str(cfg.get("hardwareFinish") or "ss_matt"), profile=not frameless)
    if runs:
        from WEOS.factory.shower_runs import prepare_shower_run_members, validate_run_hinge_mounts

        if not 1<=geometry["hinges"]<=12:
            raise ValueError("Enter a whole hinge count from 1 to 12")
        q["geometrySettings"]=geometry
        prepare_shower_run_members(cfg,q,runs,hinges=geometry["hinges"],hinge_height=hinge_height)
        validate_run_hinge_mounts(cfg,q,runs)
        outer = any(run["outerChokhat"] for run in runs)
        q["outerChokhat"] = outer
        cfg_track = any(run["trackLengthMm"] for run in runs)
    else:
        cfg_track = q["operation"]=="sliding"
    drawn = (shower_geometry(q["widthMm"],q["heightMm"],**geometry)
             if not runs and q["operation"]=="hinged" and q["shape"] in ("straight","L") and not q.get("customLayout") else {})
    hinge_leaf = drawn.get("hinged_leaf")
    meeting_jamb = drawn.get("meeting_jamb")
    if not panels:
        raise ValueError("Add at least one glass panel")
    stocks = [shower_stock_glass(p,defaults["glassWidthStockMm"]) for p in panels]
    bill_glass = sum(p["stockAreaSqft"] for p in stocks)
    # A slider overlaps another bay without increasing the quoted opening size.
    area = sum(p["widthMm"]*p["heightMm"]/FT**2 for p in panels) if runs else sum(p["areaSqft"] for p in stocks)
    glass_kg = sum(p["widthMm"]*p["heightMm"] for p in stocks)*thk*2.5/1_000_000
    items=[]
    def row(key,label,qty,unit,rate=None,**extra):
        if qty<=0: return
        amount=money_n(qty*rate) if rate is not None else None
        items.append(dict(key=key,label=label,qty=round(qty,4),unit=unit,rate=rate,amount=amount,needsRate=rate is None,**extra))
    row("glass",label,bill_glass,"sqft",glass_rate)
    if suffix and treatment != "ready_nano":
        row("glassTreatment",suffix,bill_glass,"sqft",_n(rates.get("glassFinishPerSqft"),defaults["glassFinishRates"][treatment]))
    vert=horiz=chok=track=0
    mitre_connectors=0
    material_rates = {m.get("id"):m.get("unitRate") for m in load_product("shower_partition").get("materials", [])}
    connector_rate = _n(rates.get("giConnectorPerPc"),material_rates.get("gi_connector"))
    mitre_connector_rate = _n(rates.get("mitreConnectorPerPc"),_n(rates.get("giConnectorPerPc"),100) if not runs else 100)
    if not frameless:

        def is_standard_profile(val):
            return str(val).lower().replace("×","x").replace(" ","").startswith("16x45")
        def nominal_member_span(p, axis):
            if hinge_leaf and p["role"]=="openable" and p.get("wall")=="front":
                return hinge_leaf[f"{axis}_mm"]
            return p[f"{axis}Mm"]
        if runs:
            vertical_members=[p["memberHeightMm"] for p in panels for _ in range(2)]
            pivot_panels=[p for p in panels if p["mitred"]]
            matches=[p["memberWidthMm"] for p in pivot_panels for _ in range(2)]
            sliding_members=[p["memberWidthMm"] for p in panels if not p["mitred"] for _ in range(2)]
        else:
            vertical_members=[nominal_member_span(p,"height") for p in panels for _ in range(2)]
            pivot_panels=[p for p in panels if p["role"] in ("fix","openable")]
            matches=[nominal_member_span(p,"width") for p in pivot_panels for _ in range(2)]
            sliding_members=[p["widthMm"] for p in panels
                             if folding or p["role"]=="sliding"
                             for _ in range(2)]
        vert=sum(vertical_members)/FT
        horiz=(sum(matches)+sum(sliding_members))/FT
        vrate=_n(rates.get("verticalPerRft"),material_rates.get("vert_16x45") if is_standard_profile(q["verticalProfile"]) else None)
        hrate=_n(rates.get("horizontalPerRft"),material_rates.get("horiz_16x45") if is_standard_profile(q["horizontalProfile"]) else None)
        def stock_profile(key, name, kind, members, rate, length_key, direct_rate_key):
            if not members:
                return
            stock_ft=_n(rates.get(length_key),defaults["profileStockMm"]/FT)
            stock_mm=stock_ft*FT
            count=shower_profile_stock_count(members,stock_mm,section=kind)
            rate_per_bar=_n(rates.get(direct_rate_key),None if rate is None else rate*stock_ft)
            installed=sum(members)/FT
            row(key,f"{kind.title()} · {name} · {stock_ft:g} ft stock",count,"bar",rate_per_bar,
                installedRft=round(installed,3),stockLengthFt=stock_ft,
                wasteRft=round(max(count*stock_ft-installed,0),3))
        stock_profile("vertical",q["verticalProfile"],"vertical + matching horizontal frame" if matches else "vertical frame",
                      vertical_members+matches,vrate,"verticalStockFt","verticalPerBar")
        stock_profile("horizontalSliding",q["horizontalProfile"],"folding top and bottom profiles" if folding else "sliding horizontal frame",sliding_members,hrate,
                      "horizontalStockFt","horizontalPerBar")
        if matches:
            mitre_connectors += 4 * len(pivot_panels)
            if not sliding_members:
                q["horizontalProfile"]=q["verticalProfile"]
        row("giConnector","Sliding leaf GI connectors",q["giConnectorsPerDoor"]*sum(p["role"]=="sliding" for p in panels),"pc",
            connector_rate,hardware=True)
    outer_jambs = outer_shower_jambs(q["heightMm"],q["widthMm"],
        geometry["half_wall_width_mm"],geometry["half_wall_height_mm"],geometry["half_wall_side"]) if outer and not runs else {}
    if outer or jambs:
        returns = [length for length in (q.get("depthMm"),q.get("depthBMm")) if length]
        members = ([m["lengthMm"] for run in runs for m in run["outerFrameMembers"]] if runs
                   else [q["heightMm"]]*len(jambs) if folding else [q["widthMm"],*outer_jambs.values(),*returns])
        if meeting_jamb:
            members.append(meeting_jamb["length_mm"])
        stock_mm = SLIM_CHOKHAT_STOCK_MM if slim else CHOKHAT_STOCK_MM
        stock_ft = stock_mm / FT
        from WEOS.factory.shower_workshop import _mixed_slim_bays, CHOKHAT_CUT_PROFILES
        standard_profile = str(q.get("verticalProfile") or "").replace("×","x").replace(" ","").lower() in {"16x45","16x45mm","16x45slim","16x45mmslim"}
        mixed_slim = _mixed_slim_bays({**q, "panels": panels}, standard_profile, CHOKHAT_CUT_PROFILES["slim"] if slim else None)
        if mixed_slim:
            members = [mixed_slim["widthMm"], mixed_slim["heightMm"], mixed_slim["heightMm"]]
        bars = shower_chokhat_stock_count(members, stock_mm)
        if mixed_slim:
            # Same separate assembly bars as native workshop stock plan.
            bars = len(members)
        chok = sum(members)/FT  # weight uses installed length, not billable full bars
        name=chokhat_name
        finish = str(cfg.get("powderCoatId") or q.get("colour") or "").strip().lower().replace("-","_").replace(" ","_")
        # Catalogue rate is for the standard chokhat; a custom section needs its own rate.
        standard = str(name).replace("×","x").replace(" ","").casefold() in ("22x50","22x50mm")
        stock_rate = _n(rates.get("chokhatPerBar"), SLIM_CHOKHAT_RATES.get(finish) if slim else CHOKHAT_STOCK_RATES.get(finish) if standard else None)
        jamb_label=("Outer Door Frame (Profile Chokhat) · vertical jambs: "+", ".join(jambs)) if folding else (
            "Outer Frame (Profile Chokhat)" if q["operation"]=="fixed" else "Outer Door Frame (Profile Chokhat)")
        row("chokhat",f"{jamb_label} · {name} · {'3000 mm (nominal 10 ft)' if slim else '10 ft'} stock",bars,"bar",stock_rate,
            installedRft=round(chok,3),stockLengthFt=stock_ft,stockLengthMm=stock_mm,wasteRft=round(max(bars*stock_ft-chok,0),3))
        if mixed_slim:
            row("chokhatConnector","45° connectors: Slim Chokhat",2,"pc",mitre_connector_rate,hardware=True)
        elif not folding:
            mitre_connectors += (sum(1 for run in runs for member in run["outerFrameMembers"] if member.get("side"))
                                 if runs else len(outer_jambs)+len(returns))
    row("mitreConnector","45° joint connector · 1 per corner",mitre_connectors,"pc",mitre_connector_rate,hardware=True)

    moving=[p for p in panels if p["role"]!="fix"]
    if runs:
        track_runs=[run for run in runs if run["trackLengthMm"]]
        track=sum(run["trackLengthMm"]*run["trackCount"] for run in track_runs)/FT
        if track_runs and not frameless:
            row("track","Top sliding tracks",track,"rft",_n(rates.get("trackPerRft"),defaults["trackRatePerFt"]))
            if rates.get("coverPlatePerRft") is not None:
                row("coverPlate","Track cover plate",track,"rft",_n(rates["coverPlatePerRft"]))
        # Frameless A1/A2 hardware includes its channel. Do not bill a
        # second full track. Non-standard spans require an actual kit rate.
    elif folding or (not frameless and any(p["role"]=="sliding" for p in moving)):
        track=(model["door_width_mm"] if folding else max(q["widthMm"],q.get("trackSpanMm") or 0))/FT
        row("track","Folding top track" if folding else "Top sliding track",track,"rft",_n(rates.get("trackPerRft"),defaults["trackRatePerFt"]))
        if rates.get("coverPlatePerRft") is not None:
            row("coverPlate","Track cover plate",track,"rft",_n(rates["coverPlatePerRft"]))
    kit_name=str(cfg.get("foldHardwareName") or "Folding hardware set (hinges, rollers and pivots)").strip()[:120]
    kit_name=kit_name or "Folding hardware set (hinges, rollers and pivots)"
    if folding:
        row("foldingKit",kit_name,1,"set",_n(rates.get("foldingKitPerSet"),None),hardware=True)
    if q["handle"]:
        if q.get("handleType")=="integrated" and not frameless and q["operation"]=="sliding":
            profile_name=q["verticalProfile"]
            label=q.get("handleName") or "Integrated vertical profile pull"
            q["integratedHandleProfile"]=profile_name
            q["hiddenWheelName"]=str(cfg.get("hiddenWheelName") or "Concealed wheels").strip()[:120] or "Concealed wheels"
            q["handleName"]=label
        else:
            style = str(q.get("handleType") or "").lower()
            handle_label = str(q.get("handleName") or "").casefold()
            # New explicitly selected styles use catalogue rates; arbitrary/custom
            # handles and legacy default-name handles retain optional rate behaviour.
            default_handle_rate = (TOWEL_HANDLE_RATES.get(finish_key) if style == "towel"
                                   else 850 if style == "pull" and handle_label in ("d-type", "slim d-type", "slim d type") else None)
            handle_rate = _n(rates.get("handlePerPc"),default_handle_rate)
            row("handle",f"Handle · {q['handleName']}",1 if folding else len(moving),"pc",
                handle_rate if handle_rate is not None else 0,hardware=True,optionalRateBlank=handle_rate is None)
    close_mode=str(cfg.get("softCloseMode") or "standard").strip().lower()
    if close_mode not in ("standard","included","addon"):
        raise ValueError("Choose standard closing or a soft-close hardware option")
    if not cfg_track and not folding:
        close_mode="standard"
    if close_mode=="included" and not (folding or frameless):
        raise ValueError("Select a separate soft-close fitting for the framed sliding track")
    if close_mode=="addon":
        row("softClose","Soft-close fitting",1 if folding else sum(p["role"]=="sliding" for p in moving),
            "pc",_n(rates.get("softClosePerDoor"),None),hardware=True)
    hardware_cfg={**cfg, "rates":rates, **({"_showerRunKits":track_runs} if runs else {})}
    items.extend(shower_hardware_rows(hardware_cfg,panels,frameless=frameless))
    rates.setdefault("labourPerSqft",defaults["labourPerSqft"])
    rates.setdefault("installationPerSet",defaults["installationPerSet"])
    totals=shower_price_totals(hardware_cfg,items,area_sqft=area)
    row("supplyLabour","Supply labour",area,"sqft",rates["labourPerSqft"])
    if cfg.get("includeInstallation"):
        row("installation","Installation",1,"set",rates["installationPerSet"])
    frame_lengths={"vertical":vert,"horizontal":horiz,"chokhat":chok,"track":track}
    total_weight=glass_kg
    if moving or outer or not frameless or len(panels)>0:
        hardware_kg=_n(rates.get("hardwareKgPerSet"),None)
        section_kg=_n(rates.get("profileKgPerRft"),None)
        total_length=sum(frame_lengths.values())
        if hardware_kg is None or (total_length and section_kg is None):
            total_weight=None
        else:
            total_weight+=hardware_kg+total_length*(section_kg or 0)
    q.update(totals, showerDesigner=True, halfWall=half, geometrySettings=geometry,
             includeInstallation=bool(cfg.get("includeInstallation")), glassId=glass_id, glassKind=kind,
             glassThicknessMm=thk, glassColour=colour, glassTreatment=treatment, glassLabel=label,
             glassStockAreaSqft=round(bill_glass,4), areaSqft=round(area,4), glassWeightKg=round(glass_kg,3),
             assemblyWeightKg=None if total_weight is None else round(total_weight,3),
             panels=panels, hingeType=cfg.get("hingeType"), hingesPerDoor=geometry["hinges"] if any(p["role"]=="openable" for p in moving) else None,
             profileOrigin=_origin(cfg.get("profileOrigin")),
             glassOrigin="imported" if treatment=="ready_nano" else _origin(cfg.get("glassOrigin")),
             softCloseMode=close_mode, butterflyTier=cfg.get("butterflyTier"), hingeHeightMm=hinge_height,
             closerModel=cfg.get("closerModel"), lockModel=cfg.get("lockModel"), lockFinish=cfg.get("lockFinish"),
             doorCount=1 if folding else len(moving), foldingLeafCount=2 if folding else 0,
             foldingStackSide=model["hinge_side"] if folding else None, foldingJambs=jambs,
             foldingHardwareName=kit_name if folding else None, fixCount=sum(p["role"]=="fix" for p in panels),
             slideCount=sum(p["role"]=="sliding" for p in moving),openableCount=sum(p["role"]=="openable" for p in moving),
             chokhat=chokhat_name if outer or jambs else None, outerJambsMm=outer_jambs, hingedLeaf=hinge_leaf, meetingChokhat=meeting_jamb,
             items=items,bomDetails=items,missingRateLabels=[r["label"] for r in items if r.get("needsRate")])
    return q
