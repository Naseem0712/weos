"""Rate-free shower workshop schedule and same-job profile stock estimate."""
from base64 import b64encode
from collections import defaultdict
from math import isfinite

FT = 304.8
KERF_MM = 3.0


CHOKHAT_CUT_PROFILES = {
    "35mm": ("35 mm Chokhat", 25),
    "slim": ("Slim Chokhat", 6),
}


def _chokhat_rule(cfg):
    choice = cfg.get("chokhatCutProfile")
    if isinstance(choice, str) and choice in CHOKHAT_CUT_PROFILES:
        return CHOKHAT_CUT_PROFILES[choice]
    if choice:
        return None
    # Only the two explicitly named profiles qualify. 22 × 50 mm and other
    # older stock names don't establish which cutting rule a fitter used.
    label = "".join(str(cfg.get("chokhat") or "").casefold().split())
    return next((rule for rule in CHOKHAT_CUT_PROFILES.values()
                 if label == "".join(rule[0].casefold().split())), None)


def _three_sided_hinged_bay(panel, run, quote):
    if panel["role"] != "openable":
        return False
    if run is None:
        return (quote["shape"] == "straight" and not quote.get("customLayout")
                and bool(quote.get("hingedLeaf"))
                and (bool(quote.get("meetingChokhat")) or len(quote["panels"]) == 1))
    members = run.get("outerFrameMembers", [])
    if not any(m["role"] == "Head" for m in members):
        return False
    edges = [0 if m.get("side") == "left" else run["widthMm"] if m.get("side") == "right"
             else m.get("xMm") for m in members]
    x, width = panel["xMm"], panel["widthMm"]
    return all(any(e is not None and abs(bound - e) < 0.01 for e in edges)
               for bound in (x, x + width))


def _standard_mitre_cuts(panel, *, is_run=False, chokhat_per_side=0):
    """16 x 45 frame cuts from measured bay dimensions."""
    role = panel["role"]
    width, height = panel["widthMm"], panel["heightMm"]
    if role == "openable":
        sill = panel.get("sillMm", 0)
        # An explicitly reserved 8 mm gap is already excluded from run height.
        if sill and (not is_run or sill != 8):
            return None
        width -= 2 * chokhat_per_side + 4 + 3
        height -= chokhat_per_side + (0 if sill else 8) + 3
    elif role == "fix":
        width -= 3
        height -= 3
    else:
        return None
    glass_w, glass_h = width - 20, height - 20
    if min(glass_w, glass_h) <= 0:
        raise ValueError("This 16 × 45 bay is too small after frame and glass deductions.")
    return width, height, glass_w, glass_h


def _mixed_slim_bays(quote, standard_section, chokhat_rule):
    """The approved two-bay fixed + hinged assembly; chokhat wraps the door only."""
    panels = quote["panels"]
    runs = quote.get("showerRuns") or []
    if (not standard_section or chokhat_rule != CHOKHAT_CUT_PROFILES["slim"]
            or quote["frameless"] or not quote["outerChokhat"] or quote["shape"] != "straight"
            or quote.get("customLayout") or len(runs) > 1 or len(panels) != 2
            or {p["role"] for p in panels} != {"fix", "openable"}):
        return None
    door = next(p for p in panels if p["role"] == "openable")
    fixed = next(p for p in panels if p["role"] == "fix")
    if door.get("sillMm", 0) or abs(door["heightMm"] - quote["heightMm"]) > .01:
        return None
    if abs(fixed["heightMm"] + fixed.get("sillMm", 0) - door["heightMm"]) > .01:
        return None
    return door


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
    profile_key = str(q.get("verticalProfile", "")).replace("×", "x").replace(" ", "").lower()
    standard_section = profile_key in {"16x45", "16x45mm", "16x45slim", "16x45mmslim"}
    verified_panels = 0
    plain_cuts = framed_cuts = 0
    chokhat_rule = _chokhat_rule(cfg)
    mixed_slim = _mixed_slim_bays(q, standard_section, chokhat_rule)
    runs = q.get("showerRuns") or []
    prefix = {"fix": "Fixed", "openable": "Hinged door", "sliding": "Sliding door",
              "folding": "Folding leaf"}
    origins = cfg.get("materialOrigins") or {}
    if not isinstance(origins, dict):
        origins = {}

    def section(key, spec, label, span, pcs, angle, pos, *, cut_verified=False):
        src = sources.get(key)
        if not src or span <= 0 or pcs <= 0:
            return
        origin = str(origins.get(key) or q.get("profileOrigin") or cfg.get("profileOrigin") or "Origin not specified")
        row = dict(kind="profile_requirement", key=key, name=spec, role=label,
                   position=pos, lengthMm=span, pcs=pcs, ends=angle, colour=finish,
                   origin=origin, stockLengthMm=3000 if mixed_slim else (src.get("stockLengthMm") or (src.get("stockLengthFt") or 0)*FT),
                   cutVerified=cut_verified, separateAssemblyBars=bool(mixed_slim and key=="chokhat"),
                   offcutEligible=bool(mixed_slim and (cfg.get("colour") or cfg.get("color"))))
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
        run = next((r for r in runs if r.get("wall") == p.get("wall")), None)
        has_chokhat = run["outerChokhat"] if run is not None else q.get("outerChokhat")
        side_slides = bool(run.get("trackCount")) if run is not None else q["operation"] == "sliding"
        frame_deduction = None if has_chokhat else 0
        if has_chokhat and chokhat_rule and _three_sided_hinged_bay(p, run, q):
            frame_deduction = chokhat_rule[1]
        exact = (_standard_mitre_cuts(p, is_run=run is not None, chokhat_per_side=frame_deduction)
                 if standard_section and not q["frameless"] and frame_deduction is not None
                 and not folding and not side_slides else None)
        if mixed_slim:
            if role == "openable":
                cut_w, cut_h = w - (6 + 4 + 3), h - (6 + 3 + 8)
                frame_deduction = 6
            else:
                cut_w, cut_h = w - 3, h - 3
                frame_deduction = 0
            if min(cut_w, cut_h) <= 20:
                raise ValueError("The mixed Slim Chokhat panel is too small after frame and glass deductions.")
            exact = cut_w, cut_h, cut_w - 20, cut_h - 20
        if exact:
            cut_w, cut_h, glass_w, glass_h = exact
            verified_panels += 1
            if frame_deduction:
                framed_cuts += 1
                pos += " · " + chokhat_rule[0]
            else:
                plain_cuts += 1
            panes.append(dict(position=pos, widthMm=glass_w, heightMm=glass_h, qty=1,
                              templateRequired=False, cutVerified=True))
            section("vertical", q["verticalProfile"], "Left / right stiles", cut_h, 2, "45° mitre", pos, cut_verified=True)
            section("vertical", q["verticalProfile"], "Top / bottom", cut_w, 2, "45° mitre", pos, cut_verified=True)
            continue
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
    if mixed_slim:
        section("chokhat", "Slim Chokhat", "Door head", mixed_slim["widthMm"], 1, "45° at both ends",
                "Door bay", cut_verified=True)
        section("chokhat", "Slim Chokhat", "Door jambs", mixed_slim["heightMm"], 2, "45° at head; square at floor",
                "Door bay", cut_verified=True)
    elif "chokhat" in sources:
        stock_label = chokhat_rule[0] if q["outerChokhat"] and chokhat_rule else q["chokhat"]
        if runs:
            for run in runs:
                for member in run.get("outerFrameMembers", []):
                    section("chokhat", stock_label, member["role"], member["lengthMm"],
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
    if mixed_slim:
        hardware = [h for h in hardware if not h["name"].startswith(("45° joint connector", "45° connectors: Slim Chokhat"))]
        hardware += [dict(name="45° connectors: door + fixed frames",qty=8,unit="pc"),
                     dict(name="45° connectors: Slim Chokhat",qty=2,unit="pc")]
    all_verified = 0 < verified_panels == len(panes) and bool(sections) and all(s["cutVerified"] for s in sections)
    if plain_cuts:
        components.append("16 × 45, no outer frame: hinged width −7 mm, height −11 mm; fixed width and height −3 mm each; glass −20 mm on both frame dimensions.")
    if mixed_slim:
        components.append("Mixed Slim Chokhat: width −6 mm on one side only, head −6 mm; then hinge and gaps −7 mm width / −11 mm height. Fixed frame −3 mm per dimension. Glass −20 mm per dimension.")
    elif framed_cuts:
        name, inset = chokhat_rule
        components.append(f"{name}: left {inset}, right {inset}, head {inset} mm; then 4 + 3 mm width and 8 + 3 mm height. Glass −20 mm on both finished leaf dimensions.")
    checks = [] if all_verified else ["Unverified members are marked as nominal. Confirm them before cutting."]
    if q["outerChokhat"] and not mixed_slim:
        if not chokhat_rule:
            checks.append("Outer door frame (chokhat) deductions pending. Select the verified 35 mm or Slim type.")
        else:
            checks.append("Confirm outer chokhat member fit, cut lengths and joints on site. The selected rule sizes the door leaf and glass only.")
            if not framed_cuts:
                checks.append("No verified three-sided 16 × 45 hinged bay matched this chokhat rule.")
    glass_area = sum(p["widthMm"] * p["heightMm"] for p in panes) if panes and verified_panels == len(panes) else None
    design = shower_svg(cfg, quote=q, for_pdf=True) if include_elevations else None
    return dict(product=f'Shower · {q["operation"]} · {"frameless" if q["frameless"] else "profile"}',
                qty=q["qty"],colour=finish,materials=sections,hardware=hardware,
                glass={"name":" · ".join(filter(None,(q["glassLabel"],q.get("glassOrigin")))),"areaSft":glass_area/FT**2 if glass_area is not None else q["areaSqft"],
                       "panes":panes,"glazingUnit":"Shower",
                       "glassKgPerWindow":glass_area*q["glassThicknessMm"]*2.5/1_000_000 if glass_area is not None else None},
                elevationData=("data:image/svg+xml;base64,"+b64encode(design.encode()).decode()) if design else None,
                showerWorkshop=True,showerSiteNotes=components,
                geometryVerified=all_verified,incomplete=checks)


def shower_purchase_plan(rows, warehouse=()):
    """Pack approved matching warehouse pieces first; planning never consumes them."""
    from WEOS.factory.shower_offcut_store import stock_identity

    claimed = set()
    groups = defaultdict(list)
    for row in rows:
        if not row.get("showerWorkshop"):
            continue
        for member in row.get("materials", []):
            key = tuple(member[k] for k in ("key","name","colour","origin","stockLengthMm"))
            # Unidentified/custom section stock cannot be assumed interchangeable
            # across separately configured lines merely because its label matches.
            std = member["name"].replace("×","x").replace(" ","").lower()
            if std not in {"16x45mmslim", "16x45mm", "22x50mm", "slimchokhat"}:
                key += (row["serial"],)
            key += (stock_identity(member) if row.get("geometryVerified") and not row.get("procurementIssues") else "",)
            count = int(member["pcs"]*row["qty"])
            groups[key].append(dict(length=member["lengthMm"], serial=row["serial"],
                                    part=member["position"]+" / "+member["role"]+("" if member.get("cutVerified") else " (nominal)"), pieces=count,
                                    perAssembly=member.get("separateAssemblyBars") is True,
                                    quantity=int(row["qty"])))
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
        normal_bars = min((_pack(members,stock),separate_bars),key=len)
        ident = key[-1]
        proposed = [x for x in warehouse if ident and x["identity"] == ident and x["id"] not in claimed]
        bars = _pack(members,stock,proposed) if proposed else normal_bars
        if sum(not b.get("offcut") for b in bars) > len(normal_bars):
            bars = normal_bars
        reused = [b["offcut"] for b in bars if b.get("offcut")]
        claimed.update(x["id"] for x in reused)
        output.append(dict(spec=spec,finish=finish,origin=origin,stock=stock,
                           bars=len(bars)-len(reused), fromWarehouse=len(normal_bars)-(len(bars)-len(reused)),
                           standalone=len(separate_bars),offcutCuts=sum(max(0,len(b["cuts"])-1) for b in bars),
                           identity=ident, items=", ".join(dict.fromkeys(m["serial"] for m in members)), allocations=bars))
    return output


def _pack(members, stock, proposed=()):
    bars = [{"left":r["lengthMm"], "cuts":[], "newFor":None, "offcut":r} for r in proposed]
    for m in sorted(members,key=lambda m:-m["length"]):
        used = m["length"] + KERF_MM
        for i in range(m["pieces"]):
            assembly = (m["serial"], i % max(m.get("quantity") or 1, 1))
            target = min((b for b in bars if b["left"]+1e-8>=used
                          and (not m.get("perAssembly") or b["newFor"] != assembly)),
                         key=lambda b:(not b.get("offcut"),not (b.get("offcut") or {}).get("usedProject"),b["left"]), default=None)
            if target is None:
                target = {"left":stock,"cuts":[],"newFor":assembly}
                bars.append(target)
            target["cuts"].append((m["serial"],m["part"],m["length"]))
            target["left"] = max(0,target["left"]-used)
    for b in bars:
        del b["newFor"]
    return [b for b in bars if b["cuts"]]
