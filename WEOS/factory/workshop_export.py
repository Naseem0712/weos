"""Compact print views of the existing material report; no new cut guesses."""
from html import escape
from math import isfinite
from typing import Mapping

from WEOS.factory.export_names import export_stem


def n(value):
    try:
        f = float(value)
        return f"{f:.3f}".rstrip("0").rstrip(".") if isfinite(f) else "—"
    except (TypeError, ValueError):
        return "—"


def pane_areas(width, height, pieces):
    try:
        width, height, pieces = float(width), float(height), float(pieces)
        each = width * height / 92903.04
        if min(width, height, pieces) <= 0 or not isfinite(each * pieces):
            return None, None
        return each, each * pieces
    except (TypeError, ValueError):
        return None, None


def cell(value):
    return escape(str(value if value not in (None, "") else "—"), quote=True)


def table(headers, rows, empty, *, reuse=False):
    if not rows:
        return f"<p>{cell(empty)}</p>"
    css = ' class="shower-reuse"' if reuse else (' class="wide-table"' if len(headers) > 4 else "")
    columns = "<colgroup>" + "<col>" * len(headers) + "</colgroup>" if reuse else ""
    def row_cells(row):
        if reuse or len(headers) > 4:
            return "".join(f'<td data-label="{cell(h)}">{cell(x)}</td>' for h, x in zip(headers, row))
        return "".join(f"<td>{cell(x)}</td>" for x in row)
    return (f'<div class="table-scroll"><table{css}>{columns}<thead><tr>'
            + "".join(f'<th scope="col" class="short">{cell(x)}</th>' if x in ("Item","Items","Qty","Pieces") else f'<th scope="col">{cell(x)}</th>' for x in headers)
            + "</tr></thead><tbody>" + "".join(
                "<tr>" + row_cells(row) + "</tr>" for row in rows
            ) + "</tbody></table></div>")


def finish_label(raw):
    value = str(raw or "").strip()
    if value in {"", "—", "-", "any"}:
        return "Not specified"
    from WEOS.factory.powder_finishes import powder_name
    return powder_name(value) or (value.replace("_", " ").title() if "_" in value else value)


def item_sizes(row):
    width, height = n(row.get("width")), n(row.get("height"))
    depth = n(row.get("depth"))
    if depth != "—" and width != "—" and height != "—":
        return f"{width} W × {depth} D × {height} H mm"
    if width != "—" and height != "—":
        return f"{width} W × {height} H mm"
    return row.get("size") or "Not specified"


def item_name(row):
    value = str(row.get("product") or "")
    return value.replace("_"," ").title() if "_" in value and " " not in value else value


def item_title(row):
    return " · ".join(str(x) for x in (row.get("serial"), row.get("location"), item_name(row)) if x)


def item_summary(row, *, order=False):
    glass = (row.get("glass") or {}).get("name")
    profiles = list(dict.fromkeys(str(m["name"]) for m in row.get("materials") or []
                                  if m.get("name") and m.get("kind") in {"profile", "profile_requirement"}))
    status = " · <strong class='hold'>HOLD</strong>" if _is_held(row) else ""
    return ("<div class='item-facts'><p><b>Overall size:</b> "+cell(item_sizes(row))
            + " &nbsp; <b>Qty:</b> " + cell(n(row.get("qty"))) + status
            + "</p><p><b>Finish / colour:</b> " + cell(finish_label(row.get("colour")))
            + (" &nbsp; <b>Glass:</b> " + cell(glass) if glass not in ("—", "-", "", None) else "")
            + "</p>" + ("<p><b>Profiles:</b> " + cell(", ".join(profiles)) + "</p>" if order and profiles else "")
            + "</div>")


def _is_held(row):
    return row.get("geometryVerified") is not True or any(row.get(k) for k in ("costIssues","incomplete","procurementIssues"))


def drawing_reference(row):
    drawing = row.get("elevationData")
    if isinstance(drawing, str) and drawing.startswith("data:image/svg+xml;base64,"):
        return (f'<figure class="elevation"><img alt="Dimensioned quote design" src="{cell(drawing)}">'
                '<figcaption>Drawing for reference. Use the cut table for glass and profile sizes.</figcaption></figure>')
    return "<p class='missing-drawing'>Drawing not available for this item. Use the approved drawing before making it.</p>"


def shower_offcut_html(pack):
    if pack.get("showerWarehouseUnavailable"):
        return "<p class='hold'>Private shower stock unavailable. No old stock has been deducted.</p>"
    if not pack.get("showerWarehouseChecked"):
        return ""
    rows, eligible, proposed = [], {}, []
    for plan in pack.get("showerPurchasePlan") or []:
        if plan.get("identity") and not plan.get("hold"):
            eligible[plan["identity"]] = " / ".join((plan["spec"], plan["finish"], plan["origin"]))
        for bar in plan.get("allocations") or []:
            piece = bar.get("offcut")
            if not piece:
                continue
            if not piece.get("usedProject"):
                proposed.append(piece["id"])
            rows.append([plan["spec"], plan["finish"], piece["id"], n(piece["lengthMm"]),
                         piece["sourceQuote"], piece["sourceName"] or "—",
                         "; ".join(f"{item}: {n(mm)} mm" for item,_,mm in bar["cuts"]),
                         "Used" if piece.get("usedProject") else "Proposed"])
    section = ("<h2>Old stock from approved orders</h2>"
               "<p>Matching measured offcuts are planned first. The source order is shown below. A report alone does not use or reserve stock.</p>"
               + table(["Profile","Colour","Offcut ID","Stock mm","Source quote","Source job","Planned cuts","Status"],
                       rows,"No matching measured offcuts applied. New-bar quantities are unchanged."))
    path = pack.get("showerOffcutAction")
    if not path or not eligible:
        return section
    options = "".join(f'<option value="{cell(v)}">{cell(label)}</option>' for v,label in eligible.items())
    use_button = '<button type="button" data-use>Mark listed pieces used</button>' if proposed else ""
    return section + (
        f'<form id="shower-offcut-form" data-path="{cell(path)}" data-quote="{cell(pack["quoteId"])}" '
        f'data-report="{cell(pack["showerOffcutReport"])}" data-version="{cell(pack.get("quoteVersion"))}" data-ids="{cell(",".join(proposed))}">'
        '<h3>Record a measured leftover after cutting</h3><p>Use this approved order only for leftovers actually produced here.</p>'
        '<label>Profile / colour <select name="identity">' + options + '</select></label> '
        '<label>Physical tag <input name="stockId" maxlength="50" required></label> '
        '<label>Usable remaining mm <input name="lengthMm" type="number" min="0.1" max="2999.9" step="0.1" required></label> '
        '<button type="submit">Save actual offcut</button> ' + use_button
        + '<p role="status"></p></form>'
        + """<script>
(() => {
 const f=document.getElementById('shower-offcut-form'), out=f.querySelector('[role="status"]');
 const act=async (action,extra)=>{
   if(f.dataset.busy==='yes')return;
   f.dataset.busy='yes'; out.textContent='Saving…';
   const version=Number(f.dataset.version);
   try{
     if(localStorage.getItem('weos.workspaceExplicitlySignedOut')) throw new Error('Sign in to your workspace and reopen this report.');
     const token=localStorage.getItem('weos.workspaceSession');
     if(!token) throw new Error('Sign in to your workspace and reopen this report.');
     const origin=new URL(location.href).origin;
     const actionUrl=new URL(f.dataset.path,origin), reportUrl=new URL(f.dataset.report,origin);
     if(actionUrl.origin!==origin||reportUrl.origin!==origin)throw new Error('Invalid workshop URL.');
     const headers={'X-WEOS-Session':token};
     const r=await fetch(actionUrl,{method:'POST',headers:{...headers,'Content-Type':'application/json'},
       body:JSON.stringify({quoteId:f.dataset.quote,version:Number.isFinite(version)?version:null,action,...extra})});
     const data=await r.json();
     if(!r.ok)throw new Error(typeof data.detail==='string'?data.detail:'Could not save workshop stock.');
     out.textContent='Saved. Refreshing the report…';
     reportUrl.searchParams.set('quoteId',f.dataset.quote);
     if(Number.isFinite(version))reportUrl.searchParams.set('version',String(version));
     const refresh=await fetch(reportUrl,{headers,cache:'no-store'});
     if(!refresh.ok){out.textContent='Stock saved. Reopen this report for the updated list.';return;}
     location.replace(URL.createObjectURL(await refresh.blob()));
   }catch(e){out.textContent=e.message; f.dataset.busy='no';}
 };
 f.addEventListener('submit',e=>{
    e.preventDefault();const x=new FormData(f);
    if(confirm('This leftover was physically measured after cutting the approved order?'))
      act('record',{identity:x.get('identity'),stockId:x.get('stockId').trim(),lengthMm:Number(x.get('lengthMm'))});
 });
 f.querySelector('[data-use]')?.addEventListener('click',()=>{
    if(confirm('Mark these offcuts as used on this job? Other jobs will no longer be able to reuse them.'))
       act('use',{ids:f.dataset.ids.split(',').filter(Boolean)});
 });
})();
</script>""")


def render_workshop_export(pack: Mapping, *, part: str | None = None) -> str:
    title_args = {"customer": pack.get("customer"), "fallback": pack.get("projectName")}
    order_title = escape(export_stem("order", **title_args), quote=True)
    cuts_title = escape(export_stem("cutlist", **title_args), quote=True)
    sides = {"track vertical":"Track jambs (left/right)", "track top":"Top track",
             "track bottom":"Bottom track", "shutter handle":"Handle stile",
             "shutter top":"Shutter top", "shutter bottom":"Shutter bottom"}
    lines = pack.get("lines") or []
    held = sum(_is_held(row) for row in lines)
    order_items = [[row.get("serial")," · ".join(str(x) for x in (item_name(row),row.get("location")) if x),
                    item_sizes(row),finish_label(row.get("colour")),n(row.get("qty")),
                    "HOLD" if _is_held(row) else "Check site sizes"] for row in lines]
    order_refs = "".join("<section class='item-ref'><h3>"+cell(item_title(row))+"</h3>"+
                         item_summary(row, order=True)+drawing_reference(row)+"</section>" for row in lines)
    bars = []
    held_stock = []
    serials = {str(row.get("lineId")): row.get("serial") for row in lines if row.get("lineId")}
    for m in pack.get("purchaseList") or []:
        key = str(m.get("key") or "").split("|")
        series = key[0] if len(key) == 3 else m.get("profileFamily")
        finish = finish_label(key[-1] if len(key) == 3 else "")
        blocked = bool(m.get("buyBlocked") or m.get("overlengthCuts"))
        bars.append([m.get("sectionName"), series, finish, n(m.get("stdLengthFt")),
                     "HOLD — cut too long" if blocked else n(m.get("bars")),
                     "—" if blocked else n(m.get("purchaseKg"))])
        for cut in m.get("overlengthCuts") or []:
            held_stock.append([serials.get(str(cut.get("lineId"))) or "See cutting list", m.get("sectionName"),
                               n(cut.get("cutLengthMm")), n(cut.get("pieces")),
                               n(float(m.get("stdLengthM") or 0) * 1000)])
    shower_stock = []
    shower_bar_plan = []
    warehouse_detail = shower_offcut_html(pack)
    for plan in pack.get("showerPurchasePlan") or []:
        shower_stock.append([plan["spec"], finish_label(plan["finish"]), plan["origin"], plan["items"],
                             n(plan["stock"]) if plan["stock"] else "Confirm stock",
                             "HOLD" if plan.get("hold") else n(plan["bars"]),
                             "—" if plan.get("hold") else n(plan["standalone"]-plan["bars"])])
        for i, bar in enumerate(plan.get("allocations") or [], 1):
            positions = "\n".join(f"{item} / {part}: {n(mm)} mm" for item,part,mm in bar["cuts"])
            offcut = bar.get("offcut")
            bar_label = f'Offcut {offcut["id"]} · {offcut["sourceQuote"]}' if offcut else f"B{i}"
            shower_bar_plan.append([plan["spec"], plan["finish"], plan["items"], bar_label, positions, n(bar["left"])])
    special_bars = []
    for item in lines:
        for m in item.get("materials") or []:
            if m.get("kind") == "section_total" and m.get("stock") and m.get("pcs"):
                count = float(m["pcs"]) * float(item.get("qty") or 1) if m.get("partitionStock") else m["pcs"]
                special_bars.append([item["serial"], m.get("name"), m["stock"], n(count), n(m.get("purchaseKg"))])
    hardware = [[h.get("name"), n(h.get("qty")), h.get("unit")] for h in pack.get("hardwareSummary") or []]
    glass = [[g.get("name"), n(g.get("areaSft"))] for g in pack.get("glassSummary") or []]
    panes_for_order = [[g.get("name"), f"{n(g.get('widthMm'))} × {n(g.get('heightMm'))}",
                        n(g.get("pieces")), *(n(a) for a in pane_areas(g.get("widthMm"),g.get("heightMm"),g.get("pieces"))),
                        ", ".join(g.get("items") or [])]
                       for g in pack.get("glassPanes") or []]
    conflicts = [[row.get("serial"), issue] for row in lines for issue in row.get("procurementIssues") or []
                 if "stock." not in issue]
    for row in lines:
        if not _is_held(row):
            continue
        reasons = list(dict.fromkeys(str(issue) for issue in
            (list(row.get("incomplete") or []) + list(row.get("costIssues") or [])) if issue))
        conflicts.extend((row.get("serial"), issue) for issue in reasons)
    pending_glass = [
        [row.get("serial"), (row.get("glass") or {}).get("name")]
        for row in lines if any(p.get("templateRequired") for p in (row.get("glass") or {}).get("panes") or [])
    ]
    pending_stock = [[row.get("serial"), row.get("location"), row.get("c50CutPlan", {}).get("profileSet")]
                     for row in lines if row.get("stockPlanPending")]
    job_blocked = not pack.get("customer") or pack["customer"] == "—"
    if job_blocked:
        conflicts.insert(0, ("Job", "No customer attached. Verify the customer before issuing this document."))
    floors = [[row.get("serial"), m.get("name"), f"{n(m.get('widthMm'))} × {n(m.get('depthMm'))}",
               n(m.get("qty"))] for row in lines for m in row.get("materials") or [] if m.get("kind") == "floor"]
    bar_plan = ("<h2>Shower bar reuse plan</h2><p>Read each bar row from top to bottom. Confirm offcut labels and sizes before using them.</p>"
                + table(["Section","Finish","Items","Bar","Pieces in cutting order","Offcut left (mm)"],shower_bar_plan,"",reuse=True)
                if shower_bar_plan else "")
    buy_tip = ("New bars shown already allow for listed offcuts. Check that the offcuts are available before buying."
               if pack.get("showerWarehouseChecked") else "Buy full bars, not cut pieces. Only listed stock is counted.")
    order = (
        "<section id='order'><h1>Purchase estimate · What to order</h1>"
        "<p class='instruction'><b>For the supplier:</b> " + buy_tip + "</p>"
        + (f"<p class='hold'>{held} of {len(lines)} items are on hold due to unverified geometry, missing data or a specification conflict. Do not place a final order from this estimate.</p>" if held else "")
        + ("<p class='hold'>Customer not identified. Do not issue this job to purchase or factory.</p>" if job_blocked else "")
        + ("<h2>Items in this order</h2>" + table(["Item","Design / location","Overall size","Finish / colour","Qty","Check"],order_items,"") if order_items else "")
        + ("<h2>Stock length blocks</h2><p class='hold'>No purchase quantity is issued for affected profiles. Confirm longer supplier stock or an approved joint plan; no splice has been assumed.</p>"
           + table(["Item", "Section", "Required cut (mm)", "Pieces", "Available stock (mm)"], held_stock, "") if held_stock else "")
        + ("<h2>Specification conflicts</h2>" + table(["Item", "Needs confirmation"], conflicts, "") if conflicts else "")
        + ("<h2>Stock plan pending</h2><p class='hold'>Do not order bars for these items from this report. Cut dimensions are separate from bar quantities. Confirm stock lengths and saw allowance.</p>"
           + table(["Item", "Location", "Profile set"], pending_stock, "") if pending_stock else "")
        + ("<h2>Profile stock</h2>" + table(["Section","Series","Finish","Bar length (ft)","Buy bars","Purchase kg"],bars,"No quote-wide profile stock plan available.") if bars or not shower_stock else "")
        + ("<h2>Specialty stock (per product)</h2>" + table(["Item","Section","Stock length","Buy bars","Purchase kg"],special_bars,"") if special_bars else "")
        + ("<h2>Shower profile purchase estimate</h2><p>Compatible pieces share stock within this quote. The plan allows 3 mm saw loss per cut. Verify any nominal spans and physical stock before ordering; warehouse remnants are not reserved.</p>"
           + table(["Section","Finish","Origin","Items","Stock (mm)","Estimated new bars","Bars saved incl. offcuts"],shower_stock,"")
           + ("<p>The separate Cutting List has the cut order for each bar.</p>" if bar_plan else "") if shower_stock else "")
        + "<h2>Hardware requirements</h2>"
        + table(["Hardware","Required qty","Unit"],hardware,"No hardware requirements available.")
        + ("<h2>Floor allowances (area only)</h2>" + table(["Item","Floor finish","Size (mm)","Total sq ft"], floors,"") if floors else "")
        + "<h2>Glass area estimate</h2>"
        + table(["Glass package","Total sq ft"],glass,"No glass area estimated.")
        + ("<h2>Glass panes by size (estimate)</h2><p>Verify glass bite and clearance before ordering. This is not a glass cutting release.</p>"
           + table(["Glass","Width × height (mm)","Pieces","Sq ft / piece","Total sq ft","Items"], panes_for_order,"") if panes_for_order else "")
        + ("<h2>Glass sizes on hold</h2><p class='hold'>Area is for estimating only. Do not order these panes until the cut sizes or templates are confirmed.</p>"
           + table(["Item", "Glass"], pending_glass, "") if pending_glass else "")
        + warehouse_detail
        + "<p>Confirm site fixings, plugs and sealant separately before ordering.</p>"
        + ("<h2>Designs and finishes by item</h2><div class='order-designs'>" + order_refs + "</div>" if order_refs else "")
        + "</section>"
    )
    detail = []
    for row in lines:
        title = item_title(row)
        verified = not _is_held(row)
        scale = 1 if row.get("quantitiesAreLineTotals") else float(row.get("qty") or 1)
        profiles = []
        shower_members = []
        for m in row.get("materials") or []:
            if m.get("kind") == "profile_requirement":
                name = str(m.get("name") or "")
                if m.get("origin") and m["origin"] != "Origin not specified":
                    name += " · " + str(m["origin"])
                member = {"Left / right stiles":"Vertical sides (left / right)","Top / bottom":"Horizontal (top / bottom)"}.get(m.get("role"),m.get("role"))
                shower_members.append([m.get("position"),member,n(float(m.get("pcs") or 0)*scale),
                                       (n(m.get("lengthMm")) if m.get("cutVerified") else "HOLD · " + n(m.get("lengthMm")) + " nominal"),
                                       name,m.get("ends")])
                continue
            if m.get("kind") != "profile" or not (m.get("cutLengthM") or m.get("clearSpanMm")):
                continue
            side = m.get("sides") or m.get("roleLabel") or m.get("role") or ""
            profiles.append([m.get("name"), sides.get(side, str(side).replace("_"," ")),
                             f"HOLD · {n(m['clearSpanMm'])} clear span" if m.get("clearSpanMm") else n(float(m["cutLengthM"]) * 1000),
                             n(float(m.get("pcs") or 0) * scale), m.get("joint") or m.get("ends") or m.get("angle")])
        for rail in row.get("separateRailCuts") or []:
            profiles.append([rail.get("name"), "Bottom track rail", n(rail.get("lengthMm")),
                             n(float(rail.get("pcs") or 0) * float(row.get("qty") or 1)), "—"])
        g = row.get("glass") or {}
        panes = []
        line_area = 0.0
        for i,pane in enumerate(g.get("panes") or []):
            pw, ph = pane.get("widthMm"), pane.get("heightMm")
            pieces = float(pane.get("qty") or 1) * float(row.get("qty") or 1)
            each, total = pane_areas(pw, ph, pieces)
            if total is None:
                continue
            if pane.get("cutAreaMm2"):
                each = float(pane["cutAreaMm2"]) / 304.8**2
                total = each * pieces
            line_area += total
            template = " · HOLD: template required" if pane.get("templateRequired") else ""
            panes.append([pane.get("position") or f"Pane {i+1}", pane.get("name") or g.get("name"),
                          f"{n(pw)} × {n(ph)}{template}", n(pieces), n(each), n(total)])
        if row.get("partitionGlassBilling"):
            panes.append(["Glass billing stock", g.get("name"), "", "", "",
                          n(float(row["partitionGlassBilling"]) * float(row.get("qty") or 1))])
        if line_area:
            panes.append(["Glass total", g.get("name"), "", "", "", n(line_area)])
        for m in row.get("materials") or []:
            fabric = m.get("fabricCutsMm") or []
            if m.get("kind") == "mesh" and fabric:
                counts = {}
                for cut in fabric:
                    key = (cut.get("widthMm"), cut.get("heightMm"))
                    counts[key] = counts.get(key, 0) + 1
                for (fw, fh), piece_count in counts.items():
                    pieces = piece_count * float(row.get("qty") or 1)
                    each, total = pane_areas(fw, fh, pieces)
                    if total is not None:
                        panes.append(["Mesh", m.get("name"), f"{n(fw)} × {n(fh)}",
                                      n(pieces), n(each), n(total)])
            elif m.get("kind") in ("roof_cover","mesh"):
                panes.append(["Roof / mesh",m.get("name"),"Verify separately",n(m.get("pcs") or m.get("qty")),"",""])
        hw = [[h.get("name"), n(float(h.get("qty") or 0) * scale), h.get("unit")] for h in row.get("hardware") or [] if h.get("qty")]
        checks = list(row.get("costIssues") or []) + list(row.get("incomplete") or []) + list(row.get("procurementIssues") or [])
        glass_kg = g.get("glassKgPerWindow")
        glazing = (f"<p>{cell(g['glazingUnit'])} glass only: {n(glass_kg)} kg/window · "
                   f"{n(glass_kg * scale)} kg for this item (unpacked).</p>"
                   if glass_kg is not None and g.get("glazingUnit") else "")
        detail.append(
            "<article><h2>" + cell(title) + "</h2>" + item_summary(row)
            + ("<p class='hold'>ESTIMATE ONLY — DO NOT CUT. Resolve the checks below first.</p>" if not verified or job_blocked
               else "<p>Confirm measurements, joint angles and hardware before cutting.</p>")
            + ("<p>" + cell(" · ".join(map(str, checks))) + "</p>" if checks else "")
            + drawing_reference(row)
            + ("<p>" + cell(" · ".join(row.get("showerSiteNotes") or [])) + "</p>" if row.get("showerSiteNotes") else "")
            + "<h3>Profile cuts</h3>"
            + (table(["Panel","Part","Pieces","Cut / nominal span (mm)","Profile","Joint"],
                     shower_members,"No metal profiles required.") if row.get("showerWorkshop")
               else table(["Profile","Side / member","Each cut (mm)","Pieces for this item","Joint"],profiles,"No section cuts listed."))
            + ("<h3>Glass / infill cuts</h3>" + table(["Panel","Material","Width × height (mm)","Pieces for this item","Sq ft / piece","Total sq ft"],panes,"") if panes else "")
            + glazing + (table(["Hardware for this item","Qty","Unit"],hw,"") if hw else "") + "</article>"
        )
    html = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>WEOS Workshop Materials</title>
<style>
body{font:16px/1.4 system-ui,sans-serif;max-width:1100px;margin:20px auto;padding:0 14px;color:#18252a}
nav{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin:1rem 0}button{min-height:44px;padding:.55em .8em;font:600 15px system-ui}
h1{font-size:1.4rem;margin:1em 0 .4em}h2{font-size:1.08rem;margin:1em 0 .4em}p{margin:.35em 0 .55em}
table{border-collapse:collapse;width:100%;margin:.4em 0 .7em}td,th{border:1px solid #b5c9cb;text-align:left;padding:4px 6px;overflow-wrap:anywhere}th{background:#edf5f4;overflow-wrap:normal}.short{white-space:nowrap}
h3{font-size:1rem;margin:.8em 0 .35em}
.instruction,.item-facts{background:#eef6f4;border-left:3px solid #28685f;padding:.5em .7em;margin:.5em 0}
.item-facts p{margin:.1em 0 .24em}.missing-drawing{font-size:.9em;color:#4e6065}
.item-ref{border:1px solid #b5c9cb;padding:.5em .7em;margin:.55em 0;break-inside:avoid}
.item-ref h3{margin-top:0}.item-ref .elevation img{max-height:90mm}
.table-scroll{max-width:100%;overflow-x:auto}
.shower-reuse{table-layout:fixed}
.shower-reuse col:nth-child(1){width:16%}.shower-reuse col:nth-child(2){width:13%}
.shower-reuse col:nth-child(3){width:10%}.shower-reuse col:nth-child(4){width:8%}
.shower-reuse col:nth-child(5){width:40%}.shower-reuse col:nth-child(6){width:13%}
.shower-reuse td:nth-child(5){white-space:pre-line}
@media screen and (max-width:640px){
.wide-table,.wide-table tbody{display:block}
.wide-table thead{position:absolute;clip-path:inset(50%);width:1px;height:1px;overflow:hidden}
.wide-table tr{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);border:1px solid #b5c9cb;margin-bottom:.75em}
.wide-table td{display:block;min-width:0;border:0;padding:5px 8px}
.wide-table td::before{content:attr(data-label);display:block;font-weight:650}
.shower-reuse,.shower-reuse tbody{display:block}
.shower-reuse thead{position:absolute;clip-path:inset(50%);width:1px;height:1px;overflow:hidden}
.shower-reuse colgroup{display:none}
.shower-reuse tr{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);border:1px solid #b5c9cb;margin-bottom:.75em}
.shower-reuse td{display:block;border:0;padding:5px 8px;min-width:0}
.shower-reuse td:nth-child(5){grid-column:1/-1;background:#edf5f4}
.shower-reuse td::before{content:attr(data-label);display:block;font-weight:650;white-space:normal}
}
.elevation{margin:.6em 0;break-inside:avoid}.elevation img{display:block;width:min(100%,165mm);height:auto;max-height:105mm;object-fit:contain;object-position:left}.elevation figcaption{font-size:.9em}
article{border-top:2px solid #6c8d8e;padding:.4em 0;margin:.75em 0}.hold{color:#852319;font-weight:700}
@page{size:A4;margin:11mm}
@media print{body{font-size:11pt;margin:0;padding:0;-webkit-print-color-adjust:exact;print-color-adjust:exact}nav,#shower-offcut-form{display:none}.table-scroll{overflow:visible}tr{break-inside:avoid}thead{display:table-header-group}h2,h3{break-after:avoid}
body.print-order #cuts,body.print-cuts #order{display:none}body:not(.print-order):not(.print-cuts) #cuts{break-before:page}}
</style></head><body data-order-title="__ORDER_TITLE__" data-cutlist-title="__CUTLIST_TITLE__"><header><strong>WEOS workshop materials</strong><p>"""
    html = html.replace("__CUTLIST_TITLE__", cuts_title).replace("__ORDER_TITLE__", order_title)
    identity = " · ".join(label + ": " + cell(value) for label, value in (
        ("Customer", pack.get("customer")), ("Project", pack.get("projectName")),
        ("Quote", pack.get("quoteId") or "Unsaved / not supplied"),
        ("Project ID", pack.get("projectId") or "Unsaved / not supplied"), ("Date", pack.get("date"))))
    if pack.get("quoteVersion") is not None:
        identity += " · Version: " + cell(pack["quoteVersion"])
    cut_heading = ("<section id='cuts'><h1>Cutting list · What to cut</h1>"
                   "<p class='instruction'><b>For the workshop:</b> Lengths are in mm. Match the item number to the drawing, then read Pieces and Cut length. Do not cut anything marked HOLD.</p>")
    if part in {"order", "cuts"}:
        title = order_title if part == "order" else cuts_title
        section = order if part == "order" else (cut_heading + "".join(detail) + bar_plan + warehouse_detail + "</section>")
        standalone = html.replace("<title>WEOS Workshop Materials</title>", f"<title>{title}</title>").replace(
            "<body data-order-title=", f'<body class="print-{part}" data-order-title=', 1)
        return (standalone
                + identity + '</p></header><nav><button type="button" onclick="window.print()">Print / Save as PDF</button></nav>'
                + section + "</body></html>")
    return (html + identity +
            """</p></header><nav><a href="#order">What to order</a><a href="#cuts">What to cut / for whom</a>
<button type="button" onclick="printPart('order')">Print purchase estimate</button>
<button type="button" onclick="printPart('cuts')">Print per-item cutting</button></nav>"""
            + order + cut_heading + "".join(detail) + bar_plan + """</section><script>
const reportTitle = document.title;
function printPart(part){
  if (part !== 'order' && part !== 'cuts') return;
  document.body.classList.remove('print-order','print-cuts');
  document.body.classList.add('print-'+part);
  document.title = part === 'order' ? document.body.dataset.orderTitle : document.body.dataset.cutlistTitle;
  window.print();
}
window.addEventListener('afterprint',()=>{
  document.body.classList.remove('print-order','print-cuts');
  document.title = reportTitle;
});
</script></body></html>""")
