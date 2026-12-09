"""Rectangular pergola takeoff. Dimensions in mm; plan is not a structural approval."""
from collections import defaultdict
from collections.abc import Mapping
from math import ceil, isfinite
from xml.sax.saxutils import escape

from WEOS.factory.structural_catalogue import amount_for_purchase, list_structural_sections, resolve_kg_per_m


def number(value, minimum=0, maximum=100000):
    try:
        value = float(value)
        return value if isfinite(value) and minimum <= value <= maximum else None
    except (ValueError, TypeError):
        return None


def calculate(line, lookup=None):
    options = line.get("options") or {}
    if not isinstance(options, Mapping):
        options = {}
    cfg = options.get("pergola") or {}
    if not isinstance(cfg, Mapping):
        cfg = {}
    w, d = (number(line.get(key), 1) for key in ("width", "height"))
    q = number(line.get("qty") or line.get("quantity") or 1, 1, 1000)
    h = number(cfg.get("postHeightMm"), 1)
    roof = cfg.get("roof")
    out = dict(width=w, depth=d, postHeight=h, roof=roof, cuts=[], covers=[], stock=[],
               errors=[], missing=[], warnings=[
                   "Takeoff only: verify spans, wind/uplift, point loads, connections and anchors with the project engineer.",
                   "Plan is unsloped. Verify drainage, slope, seals and final roof cut sizes before ordering or fabrication.",
                   "Mixed MS/aluminium requires suitable isolation and compatible fixings.",
               ], costs={}, total=None, weights={})
    errors, missing = out["errors"], out["missing"]
    if not all((w, d, h, q)) or q != int(q):
        errors.append("Enter width, projection and post cut height in mm, and a whole quantity.")
        return out
    q = int(q)
    out["qty"] = q
    if roof not in ("louvers", "glass", "polycarbonate", "open"):
        errors.append("Choose a roof covering.")
        return out
    pitch = number(cfg.get("rafterMaxPitchMm"), 1)
    kerf = number(cfg.get("kerfMm"), 0, 50)
    if pitch is None or kerf is None:
        errors.append("Enter maximum rafter centre spacing and saw kerf.")
        return out
    if lookup is None:
        lookup = {row["sectionId"]: row for row in list_structural_sections()}.get
    selections = cfg.get("sections")
    if not isinstance(selections, Mapping):
        selections = {}
    cards = {}
    by_id = {}
    roles = ["post", "front", "side", "rafter"] + (["louver"] if roof == "louvers" else [])
    for role in roles:
        raw = selections.get(role)
        sid = raw.get("id") if isinstance(raw, dict) else raw
        rotate = raw.get("rotate") is True if isinstance(raw, dict) else False
        if isinstance(sid, str) and sid not in by_id:
            by_id[sid] = lookup(sid)
        card = by_id.get(sid) if isinstance(sid, str) else None
        if not card or card.get("materialFamily") not in ("iron", "aluminium") or card.get("shape") == "sheet":
            errors.append(f"Select a valid catalogue profile for {role}.")
            continue
        a, b = (number(card.get(k), 1) for k in ("widthMm", "heightMm"))
        if b is None and card.get("shape") in ("hollow_round", "solid_round", "hollow_sq", "solid_sq"):
            b = a
        if a is None or b is None:
            errors.append(f"{role}: catalogue section is missing width/depth.")
            continue
        cards[role] = (card, b, a) if rotate else (card, a, b)
    if errors:
        return out
    _, pw, pd = cards["post"]
    _, ff, fh = cards["front"]
    _, sf, sh = cards["side"]
    _, rf, rh = cards["rafter"]
    iw, idp = w - 2 * sf, d - 2 * ff
    if min(iw, idp) <= 0 or w < 2 * pw or d < 2 * pd:
        errors.append("Selected profiles cannot fit within the entered footprint.")
        return out
    intervals = ceil(iw / pitch)
    rafters = intervals - 1
    step = iw / intervals
    if intervals > 200 or (rafters and step <= rf):
        errors.append("Rafter spacing is too tight for the profile, or exceeds 200 roof bays.")
        return out
    # Front/back beams run full width. Side beams and rafters butt between them.
    runs = [("post", h, 4), ("front", w, 2), ("side", idp, 2), ("rafter", idp, rafters)]
    if roof == "louvers":
        lf = cards["louver"][1]
        gap = number(cfg.get("louverGapMm"))
        if gap is None or lf > idp:
            errors.append("Enter clear louver gap and select a blade that fits the roof.")
            return out
        count = int((idp + gap) // (lf + gap))
        if count > 300:
            errors.append("Louver count exceeds 300.")
            return out
        inset = (idp - count * lf - (count - 1) * gap) / 2
        runs.append(("louver", iw, count))
        out["louvers"] = [ff + inset + i * (lf + gap) for i in range(count)]
    elif roof in ("glass", "polycarbonate"):
        # One surface-mounted panel per rafter bay, spaced by a user-specified
        # perimeter setback from each bay edge, not an assumed glazing bite.
        gap = number(cfg.get("coverSetbackMm"))
        thickness = number(cfg.get("coverThicknessMm"), .01)
        if gap is None or thickness is None or min(step, idp) <= 2 * gap:
            errors.append("Enter roof thickness and a panel edge setback that leaves a positive panel size.")
            return out
        area = (step - 2 * gap) * (idp - 2 * gap) / 304.8**2
        spec = str(cfg.get("coverSpec") or "").strip()[:80]
        out["covers"] = [dict(name=roof.title(), spec=spec, widthMm=round(step - 2 * gap, 3),
                              heightMm=round(idp - 2 * gap, 3), thicknessMm=thickness,
                              pcs=intervals*q, areaSqft=area*intervals*q)]
        out["coverSetback"] = gap
    out.update(iw=iw, idp=idp, rafterPitch=step, intervals=intervals,
               profiles={k: {"face": face, "depth": depth, "name": str(card.get("pickerLabel") or card["name"])}
                         for k, (card, face, depth) in cards.items()})
    groups = defaultdict(list)
    structure_ready = True
    for role, length, pcs in runs:
        if not pcs:
            continue
        card, face, dep = cards[role]
        sid = card["sectionId"]
        length = round(length, 3)
        weight = resolve_kg_per_m(card)
        kgm = number(weight.get("weightKgPerM"), .000001)
        if kgm is None:
            missing.append(f"{role}: profile weight per metre")
        cut = dict(role=role, memberRole=role, name=card["name"], sectionName=card["name"], catalogueName=card["name"],
                   sectionId=sid, lengthMm=length, cutLengthMm=length, pcs=pcs*q, pieces=pcs*q,
                   pcsPerUnit=pcs, lengthM=length*pcs*q/1000, faceMm=face, depthMm=dep,
                   thicknessMm=card.get("thicknessMm"), weightKg=length*pcs*q*kgm/1000 if kgm else None,
                   weightKgPerM=kgm,
                   material=card["materialFamily"], weightSource=weight.get("weightSource"), angle="90°")
        out["cuts"].append(cut)
        groups[sid].append(cut)
    for sid, rows in groups.items():
        card = by_id[sid]
        stock = number(card.get("stockLengthMm"), 1)
        if stock is None:
            stock = number(card.get("stockLengthFt"), .01)
            if stock:
                stock *= 304.8
        kgm = number(resolve_kg_per_m(card).get("weightKgPerM"), .000001)
        # First fit decreasing. Bin state stores matching profile IDs only,
        # with kerf per cut and reusable remainder shown separately.
        bars = []
        if stock is None or any(c["lengthMm"] + kerf > stock + 1e-8 for c in rows):
            missing.append(f"{card['name']}: set a stock length long enough for the cuts (including kerf)")
            structure_ready = False
            continue
        if sum(c["pcs"] for c in rows) > 5000:
            errors.append(f"{card['name']}: reduce quantity; stock plan supports 5000 cuts per profile.")
            return out
        for row in sorted(rows, key=lambda c: -c["lengthMm"]):
            length = row["lengthMm"]
            for _ in range(row["pcs"]):
                bar = next((b for b in bars if b["remainingMm"] + 1e-8 >= length + kerf), None)
                if bar is None:
                    bar = dict(remainingMm=stock, cuts=[])
                    bars.append(bar)
                bar["remainingMm"] = round(bar["remainingMm"] - length - kerf, 6)
                bar["cuts"].append(dict(role=row["role"], lengthMm=length))
        full_m = stock * len(bars) / 1000
        rate = number(card.get("purchaseRate"), 0, 1e9)
        unit = str(card.get("purchaseRateUnit") or "kg").lower()
        bill = amount_for_purchase(section={**card, "purchaseRate": rate}, used_m=full_m,
                                   used_kg=full_m * kgm if kgm else 0, bars=len(bars))
        amount = bill.get("amount") if (kgm or unit != "kg") else None
        if amount is None:
            structure_ready = False
            missing.extend(bill.get("missing") or [f"{card['name']}: stock purchase cost"])
        out["stock"].append(dict(sectionId=sid, name=card["name"], stockLengthMm=stock,
                                 purchaseKg=full_m*kgm if kgm else None,
                                 bars=bars, barCount=len(bars), kerfMm=kerf,
                                 kerfTotalMm=sum(len(b["cuts"]) for b in bars)*kerf,
                                 offcutMm=sum(b["remainingMm"] for b in bars), amount=amount))
    for family in ("iron", "aluminium"):
        rows = [c for c in out["cuts"] if c["material"] == family]
        out["weights"][family+"Kg"] = (sum(c["weightKg"] for c in rows)
                                         if all(c["weightKg"] is not None for c in rows) else None)
    if any(c["weightSource"] == "theoretical" for c in out["cuts"]):
        out["warnings"].append("Some MS weights are theoretical; verify the supplier's actual kg/m.")
    if fh != sh or rh != sh:
        out["warnings"].append("Different beam/rafter depths: align top faces and detail the underside connections.")
    out["costs"]["Metal stock"] = (sum(p["amount"] for p in out["stock"]) if structure_ready else None)
    area = w*d*q / 304.8**2
    rates = [("Labour", "labourRate", area), ("Installation", "installRate", area),
             ("Coating and fixings (per pergola)", "extrasPerUnit", q)]
    if out["covers"]:
        rates.append(("Roof covering", "coverRate", out["covers"][0]["areaSqft"]))
    for label, key, measure in rates:
        rate = number(cfg.get(key), 0, 1e9)
        out["costs"][label] = round(rate * measure, 2) if rate is not None else None
        if rate is None:
            missing.append(f"Enter {label.lower()} rate (use 0 if excluded).")
    if all(v is not None for v in out["costs"].values()) and not errors:
        out["total"] = round(sum(out["costs"].values()), 2)
    return out


def drawing(p):
    if p["errors"] or "profiles" not in p:
        return None
    w, d, h = p["width"], p["depth"], p["postHeight"]
    s = min(350/w, 220/d)
    x, y = 38, 88
    rows = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 680 445" role="img" data-model-system="pergola">',
            '<rect width="100%" height="100%" fill="white"/>']
    def label(a,b,t,size=11):
        rows.append(f'<text x="{a:g}" y="{b:g}" font-family="Arial" font-size="{size}" fill="#17212f">{escape(str(t))}</text>')
    def rect(a,b,c,e,role,dash=False):
        rows.append(f'<rect x="{a:.4f}" y="{b:.4f}" width="{c:.4f}" height="{e:.4f}" '
                    f'fill="none" stroke="#263244" stroke-width=".75" data-role="{role}"'
                    + (' stroke-dasharray="3 2"' if dash else '') + '/>')
    label(24,24,"Pergola 2D plan & side elevation",17)
    label(24,44,f"{w:g} W × {d:g} projection × {h:g} post cut (mm) · {p['roof']}")
    label(x,y-15,f"Top plan · Rafter pitch {p['rafterPitch']:.1f} mm")
    post, front, side, rafter = (p["profiles"][k] for k in ("post","front","side","rafter"))
    ff, sf, rf = (m["face"] for m in (front,side,rafter))
    for yy in (0,d-ff):
        rect(x,y+yy*s,w*s,ff*s,"beam")
    for xx in (0,w-sf):
        rect(x+xx*s,y+ff*s,sf*s,p["idp"]*s,"beam")
    for i in range(1,p["intervals"]):
        xx = sf + i*p["rafterPitch"] - rf/2
        rect(x+xx*s,y+ff*s,rf*s,p["idp"]*s,"rafter")
    for xx in (0,w-post["face"]):
        for yy in (0,d-post["depth"]):
            rect(x+xx*s,y+yy*s,post["face"]*s,post["depth"]*s,"post",True)
    if p["roof"] == "louvers":
        for yy in p["louvers"]:
            rect(x+sf*s,y+yy*s,p["iw"]*s,p["profiles"]["louver"]["face"]*s,"louver")
    elif p["covers"]:
        g = p["coverSetback"]
        for i in range(p["intervals"]):
            rect(x+(sf+i*p["rafterPitch"]+g)*s,y+(ff+g)*s,(p["rafterPitch"]-2*g)*s,
                 (p["idp"]-2*g)*s,"roof-panel",True)
    e = min(210/d,196/(h+side["depth"]))
    ex, ey = 427, 101
    label(ex,ey-13,"Side elevation · beam on posts")
    rect(ex,ey,d*e,side["depth"]*e,"beam")
    for xx in (0,d-post["depth"]):
        rect(ex+xx*e,ey+side["depth"]*e,post["depth"]*e,h*e,"post")
    for i, (role, profile) in enumerate(p["profiles"].items()):
        label(38,334+i*16,f"{role.title()}: {profile['face']:g} × {profile['depth']:g} mm · {profile['name']}")
    label(38,427,"Takeoff drawing only. Confirm supports, connections and roof drainage before fabrication.")
    return "".join(rows) + "</svg>"
