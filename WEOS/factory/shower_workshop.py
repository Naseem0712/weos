"""Rate-free shower workshop schedule and same-job profile stock estimate."""
from base64 import b64encode
from collections import defaultdict
from math import isfinite

FT = 304.8
KERF_MM = 3.0


def shower_workshop_row(line, cfg, *, include_elevations):
    from WEOS.factory.shower_engine import compute_shower, shower_svg

    cfg = {**cfg, "widthMm": line.get("width") or cfg.get("widthMm"),
           "heightMm": line.get("height") or cfg.get("heightMm"),
           "qty": line.get("qty") or cfg.get("qty") or 1}
    q = compute_shower(cfg)
    sources = {r["key"]: r for r in q["items"]}
    finish = q.get("colour") or "Unspecified finish"
    sections = []
    panes = []
    components = []
    folding = q["operation"] == "folding"
    runs = q.get("showerRuns") or []
    prefix = {"fix": "Fixed", "openable": "Hinged door", "sliding": "Sliding door",
              "folding": "Folding leaf"}
    origins = cfg.get("materialOrigins") or {}
    if not isinstance(origins, dict):
        origins = {}

    def section(key, spec, label, span, pcs, angle, pos):
        src = sources.get(key)
        if not src or span <= 0 or pcs <= 0:
            return
        origin = str(origins.get(key) or q.get("profileOrigin") or cfg.get("profileOrigin") or "Origin not specified")
        row = dict(kind="profile_requirement", key=key, name=spec, role=label,
                   position=pos, lengthMm=span, pcs=pcs, ends=angle, colour=finish,
                   origin=origin, stockLengthMm=(src.get("stockLengthFt") or 0)*FT)
        sections.append(row)

    for i, p in enumerate(q["panels"], 1):
        role = p["role"]
        w, h = p["widthMm"], p["heightMm"]
        wall = "Front" if p.get("wall") == "front" else "Return"
        pos = f'{wall} {prefix.get(role, role)} {i}'
        if p.get("sillMm"):
            pos += f' · sill {p["sillMm"]:g} mm'
        if p.get("glassOverlapMm"):
            pos += f' · {p["glassOverlapMm"]:g} mm overlap'
        panes.append(dict(position=pos, widthMm=p.get("glassWidthMm",w), heightMm=h, qty=1, templateRequired=True))
        if q["frameless"]:
            continue
        if runs:
            w = p.get("memberWidthMm", w)
            h = p.get("memberHeightMm", h)
        elif role=="openable" and wall=="Front" and (leaf:=q.get("hingedLeaf")):
            w,h=leaf["width_mm"],leaf["height_mm"]
        mitre = p.get("mitred", False) if runs else q["operation"] in ("hinged", "fixed", "mixed", "sliding") and role in ("fix", "openable")
        ends = "45° mitre" if mitre else "Verify system joint"
        section("vertical", q["verticalProfile"], "Left / right stiles", h, 2, ends, pos)
        if mitre:
            section("vertical", q["verticalProfile"], "Top / bottom", w, 2, ends, pos)
        elif runs or q["operation"] == "sliding" or folding:
            section("horizontalSliding", q["horizontalProfile"], "Top / bottom", w, 2, ends, pos)
    if "chokhat" in sources:
        if runs:
            for run in runs:
                for member in run.get("outerFrameMembers", []):
                    section("chokhat", q["chokhat"], member["role"], member["lengthMm"],
                            1, member.get("ends") or "Verify site joint", run["name"])
        elif folding:
            for side in q.get("foldingJambs") or []:
                section("chokhat",q["chokhat"],f"{side.title()} optional jamb",q["heightMm"],1,"Verify site joint","Front")
        else:
            for side, span in q["outerJambsMm"].items():
                location="Front · above half wall" if span < q["heightMm"] else "Front"
                section("chokhat",q["chokhat"],f"{side.title()} jamb",span,1,"45° at head",location)
            section("chokhat",q["chokhat"],"Head",q["widthMm"],1,"45° ends","Front")
            if jamb:=q.get("meetingChokhat"):
                section("chokhat",q["chokhat"],"Fixed-to-door meeting jamb",jamb["length_mm"],1,
                        "Verify head joint on site","Front · between fixed panel and door")
            for key in ("depthMm","depthBMm"):
                if q.get(key):
                    section("chokhat",q["chokhat"],"Return head",q[key],1,"Confirm return joint","Return")
    for key, name in (("track","Top track"),("coverPlate","Cover plate")):
        if src := sources.get(key):
            if runs:
                for run in runs:
                    section(key,name,name,run.get("trackLengthMm",0),run.get("trackCount",1),"Verify final span",run["name"])
            else:
                section(key,name,name,src["qty"]*FT,1,"Verify final span","Moving bay")
    for run in runs:
        if run.get("wallHeightMm") and run.get("wallWidthMm"):
            components.append(f'{run["name"]}: existing wall {run["wallWidthMm"]:g} × {run["wallHeightMm"]:g} mm')
        if run.get("trackLengthMm"):
            components.append(f'{run["name"]}: {run.get("trackCount",1)} track lane(s) × {run["trackLengthMm"]:g} mm')
    if cfg.get("halfWall"):
        geom=q["geometrySettings"]
        components.append(f'{geom["half_wall_side"].title()} existing half wall: {geom["half_wall_width_mm"]:g} × {geom["half_wall_height_mm"]:g} mm')
    if not q.get("outerChokhat") and not q.get("foldingJambs"):
        components.append("No outer chokhat")
    if q.get("butterflyTier") and q.get("hingeType") in (None,"butterfly") and q.get("hingesPerDoor"):
        components.append("Butterfly placement: 150 mm clear from top and bottom of each door leaf to the end hinges; equal gaps between hinges." if q["hingesPerDoor"]>1
                          else "Butterfly placement: single hinge centred in the drawing.")
    if q.get("closerModel")=="slim_60":
        components.append("Verify the complete door weight and vendor rating before fitting the 60 kg closer.")
    if q.get("integratedHandleProfile"):
        components.append(f'{q["handleName"]}: formed by {q["integratedHandleProfile"]}; no separate pull.')
        components.append(f'Hidden wheels: {q["hiddenWheelName"]}.')
    components.append("Installation included" if q.get("includeInstallation") else "Supply only")
    hardware_meta = " · ".join(filter(None,(q.get("hardwareBrand"),q.get("hardwareOrigin"))))
    hardware = [dict(name=r["label"]+(" · "+hardware_meta if hardware_meta else ""),qty=r["qty"],unit=r["unit"])
                for r in sources.values() if r.get("hardware")]
    design = shower_svg(cfg, quote=q, for_pdf=True) if include_elevations else None
    return dict(product=f'Shower · {q["operation"]} · {"frameless" if q["frameless"] else "profile"}',
                qty=q["qty"],colour=finish,materials=sections,hardware=hardware,
                glass={"name":" · ".join(filter(None,(q["glassLabel"],q.get("glassOrigin")))),"areaSft":q["areaSqft"],
                       "panes":panes,"glazingUnit":"Shower","glassKgPerWindow":q["glassWeightKg"]},
                elevationData=("data:image/svg+xml;base64,"+b64encode(design.encode()).decode()) if design else None,
                showerWorkshop=True,showerSiteNotes=components,
                geometryVerified=False,incomplete=["Nominal shower sizes: confirm site opening, system cuts, glass bite and hardware clearances."])


def shower_purchase_plan(rows):
    """Best-fit decreasing across this quote only. No inventory is read or consumed."""
    groups = defaultdict(list)
    for row in rows:
        if not row.get("showerWorkshop"):
            continue
        for member in row.get("materials", []):
            key = tuple(member[k] for k in ("key","name","colour","origin","stockLengthMm"))
            # Unidentified/custom section stock cannot be assumed interchangeable
            # across separately configured lines merely because its label matches.
            std = member["name"].replace("×","x").replace(" ","").lower()
            if std not in {"16x45mmslim", "16x45mm", "22x50mm"}:
                key += (row["serial"],)
            count = int(member["pcs"]*row["qty"])
            groups[key].append(dict(length=member["lengthMm"], serial=row["serial"],
                                    part=member["position"]+" / "+member["role"], pieces=count))
    output = []
    for key, members in groups.items():
        _, spec, finish, origin, stock, *_ = key
        separate = sum(m["pieces"] for m in members)
        if not stock or not isfinite(stock) or separate>2000 or any(m["length"]+KERF_MM>stock for m in members):
            output.append(dict(spec=spec,finish=finish,origin=origin,stock=stock,hold=True,
                               items=", ".join(dict.fromkeys(m["serial"] for m in members))))
            continue
        separate_bars = []
        for item in dict.fromkeys(m["serial"] for m in members):
            own = [m for m in members if m["serial"]==item]
            separate_bars.extend(_pack(own, stock))
        bars = min((_pack(members,stock),separate_bars),key=len)
        output.append(dict(spec=spec,finish=finish,origin=origin,stock=stock,bars=len(bars),
                           standalone=len(separate_bars),offcutCuts=sum(max(0,len(b["cuts"])-1) for b in bars),
                           items=", ".join(dict.fromkeys(m["serial"] for m in members)), allocations=bars))
    return output


def _pack(members, stock):
    bars = []
    for m in sorted(members,key=lambda m:-m["length"]):
        used = m["length"] + KERF_MM
        for _ in range(m["pieces"]):
            target = min((b for b in bars if b["left"]+1e-8>=used), key=lambda b:b["left"], default=None)
            if target is None:
                target = {"left":stock,"cuts":[]}
                bars.append(target)
            target["cuts"].append((m["serial"],m["part"],m["length"]))
            target["left"] = max(0,target["left"]-used)
    return bars
