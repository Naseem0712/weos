"""Compact print views of the existing material report; no new cut guesses."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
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
    status = " · <strong class='hold'>GEOMETRY HOLD</strong>" if _is_cut_held(row) else (" · <strong>Hardware / order check</strong>" if _is_held(row) else "")
    return ("<div class='item-facts'><p><b>Overall size:</b> "+cell(item_sizes(row))
            + " &nbsp; <b>Qty:</b> " + cell(n(row.get("qty"))) + status
            + "</p><p><b>Finish / colour:</b> " + cell(finish_label(row.get("colour")))
            + (" &nbsp; <b>Glass:</b> " + cell(glass) if glass not in ("—", "-", "", None) else "")
            + "</p>" + ("<p><b>Profiles:</b> " + cell(", ".join(profiles)) + "</p>" if order and profiles else "")
            + "</div>")


def _is_held(row):
    return row.get("geometryVerified") is not True or any(row.get(k) for k in ("costIssues","incomplete","procurementIssues"))


def _non_geometry_check(message):
    """Commercial / hardware checks never invalidate independently verified cut geometry."""
    text = str(message or "").casefold()
    return (
        text.startswith(("missing profile rate:", "missing profile weight:", "missing hardware rate:",
                         "missing glass rate.", "no priced product amount", "verify the wheel rating",
                         "specified lock is multipoint", "fixed and moving shutters share the hardware tally"))
        or (text.startswith("line note says") and " mm glass; selected glass" in text)
        or "sash weight" in text and ("wheel" in text or "roller" in text)
    )


def _is_cut_held(row):
    # Unverified geometry is a real, independent production hold. Procurement
    # warnings (such as missing rates, roller rating or old notes) do not
    # block dimensions once the series-specific cut geometry is verified.
    if row.get("geometryVerified") is not True:
        return True
    issues = [*(row.get("costIssues") or []), *(row.get("incomplete") or []),
              *(row.get("procurementIssues") or [])]
    return any(not _non_geometry_check(reason) for reason in issues)


def drawing_reference(row):
    sheets = row.get("elevationSheets") or []
    if sheets:
        return "".join(f'<figure class="elevation" style="break-inside:avoid;page-break-inside:avoid"><img alt="Nominal dimensioned CAD sheet" src="{cell(sheet)}"><figcaption>Nominal CAD drawing {i+1}. Site and structural verification HOLD — DO NOT CUT.</figcaption></figure>' for i,sheet in enumerate(sheets) if isinstance(sheet,str) and sheet.startswith("data:image/svg+xml;base64,"))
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


def supplier_order_data(pack: Mapping) -> dict:
    """Single supplier-facing projection shared by HTML and native PDF."""
    lines = pack.get("lines") or []
    held = sum(_is_held(row) for row in lines)
    finishes = defaultdict(set)
    for row in lines:
        colour = finish_label(row.get("colourId") or row.get("colour"))
        treatment = " · ".join(str(x) for x in (row.get("finishFamily"), row.get("coatingBrand")) if x)
        if treatment:
            finishes[colour].add(treatment)

    def order_finish(raw):
        value = finish_label(raw)
        return " · ".join([value, *sorted(finishes[value])])

    profiles = defaultdict(float)
    profile_holds = set()
    tentative_profiles = defaultdict(float)
    def add_bar(name, series, colour, length, qty, blocked=False, exact_finish=None, proposed=None):
        label = str(name or "Profile")
        key = (label or "Profile", str(series or ""), exact_finish or order_finish(colour), str(length or "Confirm"))
        if blocked and proposed is not None:
            # Display the estimate separately; never populate the orderable bar counts.
            tentative_profiles[key] += float(proposed)
            return
        try:
            count = float(qty)
        except (TypeError, ValueError):
            count = None
        if blocked or not length or count is None or not isfinite(count) or count < 0:
            profile_holds.add(key)
        else:
            profiles[key] += count

    for m in pack.get("purchaseList") or []:
        key = str(m.get("key") or "").split("|")
        exact = m.get("source") == "exact-workshop"
        finish = " · ".join(str(x) for x in (finish_label(m.get("colour")), m.get("finishFamily"), m.get("coatingBrand")) if x) if exact else None
        add_bar(m.get("sectionName"), key[0] if len(key) == 3 else m.get("profileFamily"),
                key[-1] if len(key) == 3 else "", (n(m["stdLengthFt"])+" ft") if m.get("stdLengthFt") else "",
                m.get("bars"), bool(m.get("buyBlocked") or m.get("overlengthCuts")),
                exact_finish=finish, proposed=m.get("proposedBars") if exact else None)
    for plan in pack.get("showerPurchasePlan") or []:
        add_bar(plan["spec"], "" if plan["origin"] == "Origin not specified" else plan["origin"],
                plan["finish"], (n(plan["stock"])+" mm") if plan["stock"] else "",
                plan.get("bars"), bool(plan.get("hold")))
    other = defaultdict(float)
    for row in lines:
        scale = 1 if row.get("quantitiesAreLineTotals") else float(row.get("qty") or 1)
        for m in row.get("materials") or []:
            kind = m.get("kind")
            if kind == "section_total" and m.get("stock") and m.get("pcs"):
                count = float(m["pcs"]) * scale if m.get("partitionStock") else m["pcs"]
                add_bar(m.get("name"), m.get("origin"), m.get("colour") or row.get("colourId") or row.get("colour"), m["stock"], None if m.get("plotStockHold") else count, bool(m.get("plotStockHold")), proposed=count if m.get("plotStockHold") else None)
            elif kind in {"mesh", "roof_cover", "floor"} and m.get("name"):
                quantity = (m.get("areaSft") if kind == "mesh" else m.get("pcs") or m.get("qty"))
                if kind == "floor":
                    quantity = quantity or m.get("areaSft")
                if quantity:
                    other[m["name"], "sq ft" if kind == "mesh" else m.get("unit") or "sq ft"] += float(quantity) * scale

    profile_rows = [[(f"{name} · {series}" if series and series != name else name), finish, length,
                     "HOLD" if (name,series,finish,length) in profile_holds else n(profiles[name,series,finish,length])]
                    for name,series,finish,length in sorted(profiles.keys() | profile_holds)]
    hardware = [[h.get("name"), n(h.get("qty")), h.get("unit")] for h in pack.get("hardwareSummary") or []]
    glass = [[g.get("name"), n(g.get("areaSft")), "sq ft"] for g in pack.get("glassSummary") or [] if g.get("areaSft")]
    job_blocked = not pack.get("customer") or pack["customer"] == "—"
    print_date = datetime.now(timezone(timedelta(hours=5, minutes=30))).date().isoformat()
    supplier_held = held or profile_holds or tentative_profiles or any(row.get("stockPlanPending") for row in lines) or pack.get("showerWarehouseUnavailable")
    tentative_rows = [[f"{name} · {series}" if series else name, finish, length, f"{n(qty)} · HOLD"]
                      for (name,series,finish,length),qty in sorted(tentative_profiles.items())]
    sections = [
        ("Profiles / full stock", ["Profile","Colour / coating","Stock length","Full bars"], profile_rows),
        ("Tentative workshop stock — HOLD / not orderable", ["Profile","Colour / coating","Stock length","Estimated bars"], tentative_rows),
        ("Glass / by area only", ["Material","Quantity","Unit"], glass),
        ("Other materials", ["Material","Quantity","Unit"], [[name,n(qty),unit] for (name,unit),qty in sorted(other.items())]),
        ("Hardware", ["Hardware","Quantity","Unit"], hardware),
    ]
    warnings = []
    if job_blocked:
        warnings.append("HOLD: Add the customer name before sending.")
    if supplier_held:
        warnings.append("HOLD: Do not order from this copy. Confirm pending specifications in the Cutting List.")
    if any(row.get("stockPlanPending") for row in lines) or profile_holds or (supplier_held and not profile_rows):
        warnings.append("HOLD: Full-stock profile quantities are pending verification; unverified quantities are not listed as orderable stock.")
    return {"customer": pack.get("customer"), "date": print_date, "warnings": warnings,
            "sections": [(heading, headers, rows) for heading, headers, rows in sections if rows]}


def render_workshop_export(pack: Mapping, *, part: str | None = None) -> str:
    title_args = {"customer": pack.get("customer"), "fallback": pack.get("projectName")}
    order_title = escape(export_stem("order", customer=pack.get("customer")), quote=True)
    cuts_title = escape(export_stem("cutlist", **title_args), quote=True)
    sides = {"track vertical":"Track jambs (left/right)", "track top":"Top track",
             "track bottom":"Bottom track", "shutter handle":"Handle stile",
             "shutter top":"Shutter top", "shutter bottom":"Shutter bottom"}
    lines = pack.get("lines") or []
    order_data = supplier_order_data(pack)
    job_blocked = not pack.get("customer") or pack.get("customer") == "—"
    print_date = order_data["date"]
    shower_bar_plan = []
    warehouse_detail = shower_offcut_html(pack)
    for plan in pack.get("showerPurchasePlan") or []:
        for i, bar in enumerate(plan.get("allocations") or [], 1):
            positions = "\n".join(f"{item} / {part}: {n(mm)} mm" for item,part,mm in bar["cuts"])
            offcut = bar.get("offcut")
            bar_label = f'Offcut {offcut["id"]} · {offcut["sourceQuote"]}' if offcut else f"B{i}"
            shower_bar_plan.append([plan["spec"], plan["finish"], plan["items"], bar_label, positions, n(bar["left"])])
    bar_plan = ("<h2>Shower bar reuse plan</h2><p>Read each bar row from top to bottom. Confirm offcut labels and sizes before using them.</p>"
                + table(["Section","Finish","Items","Bar","Pieces in cutting order","Offcut left (mm)"],shower_bar_plan,"",reuse=True)
                if shower_bar_plan else "")
    order = (
        "<section id='order'><h1>Supplier Order List</h1>"
        + "<p><b>Customer:</b> " + cell(pack.get("customer")) + " &nbsp; <b>Print date (IST):</b> "
        + f'<time id="supplier-print-date" datetime="{print_date}">{print_date}</time></p>'
        + "".join("<p class='hold'>" + cell(warning) + "</p>" for warning in order_data["warnings"])
        + "".join("<h2>" + cell(heading) + "</h2>" + table(headers, rows, "")
                  for heading, headers, rows in order_data["sections"])
        + "</section>"
    )
    order_date_script = """<script>
function updateSupplierPrintDate(){
 const el=document.getElementById('supplier-print-date');
 if(!el) return;
 const parts=new Intl.DateTimeFormat('en-GB',{timeZone:'Asia/Kolkata',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(new Date());
 const date=Object.fromEntries(parts.map(x=>[x.type,x.value]));
 el.dateTime=el.textContent=date.year+'-'+date.month+'-'+date.day;
}
window.addEventListener('beforeprint', updateSupplierPrintDate);
updateSupplierPrintDate();
</script>"""
    detail = []
    for row in lines:
        title = item_title(row)
        verified = not _is_cut_held(row)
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
        hardware_checks = [check for check in checks if _non_geometry_check(check)]
        geometry_checks = [check for check in checks if not _non_geometry_check(check)]
        if row.get("geometryVerified") is not True:
            geometry_checks.insert(0, "Actual profile joint, shutter and glass deductions are not verified for this design. Dimensions below are indicative.")

        gulf_h = row.get("gulfHeightSetup") or {}
        s35_label = "Prestige" if gulf_h.get("series")=="35mm_prestige" else "Gulf"
        deduction_note = ""
        if gulf_h:
            if gulf_h.get("version") == 3:
                deduction_note = (f"Total deduction {gulf_h['shutterDeductionMm']:g} mm "
                                  "(70 mm standard inclusive of track, insertion, rail and clearance; adjusted for actual track depths). ")
            elif gulf_h.get("version") == 4:
                deduction_note = (f"Total deduction {gulf_h['shutterDeductionMm']:g} mm "
                                  "(48 mm measured standard including 5 mm rail; 58 mm sash face). "
                                  "DGU glass height = shutter height minus 90 mm. ")
            else:
                deduction_note = (f"top {gulf_h['topTrackMm']:g} − insertion {gulf_h['topInsertionMm']:g} + bottom {gulf_h['bottomTrackMm']:g} + rail {gulf_h['railMm']:g} "
                                  f"= {gulf_h['shutterDeductionMm']:g} mm; ")
        gulf_note = (f"<p><b>Confirmed {s35_label} vertical rule:</b> " +
            cell(f"Opening {row.get('height')} mm − outer margin {gulf_h['outerMarginMm']:g} = outer {gulf_h['outerHeightMm']:g} mm; "
                 + deduction_note + f"shutter vertical {gulf_h['shutterVerticalMm']:g} mm. "
                 "Width and glass deductions remain subject to workshop verification.") + "</p>") if gulf_h else ""
        if gulf_h.get("version") in (2, 3, 4):
            gulf_note += ("<p><b>Confirmed horizontal outer track rule:</b> " +
                cell(f"Outer width {gulf_h['outerWidthMm']:g} mm − (18 + 18) mm = "
                     f"{gulf_h['horizontalTrackMm']:g} mm top/bottom. "
                     + ("" if gulf_h.get("version") in (3, 4) else "Rail actual 3 mm + 2 mm height clearance. ") +
                     "Shutter width/glass deductions and rail seat remain HOLD.") + "</p>")
        glass_kg = g.get("glassKgPerWindow")
        glazing = (f"<p>{cell(g['glazingUnit'])} glass only: {n(glass_kg)} kg/window · "
                   f"{n(glass_kg * scale)} kg for this item (unpacked).</p>"
                   if glass_kg is not None and g.get("glazingUnit") else "")
        detail.append(
            "<article><h2>" + cell(title) + "</h2>" + item_summary(row)
            + ("<p class='hold'>GEOMETRY HOLD · ESTIMATE ONLY — DO NOT CUT. Confirm the cut dimensions below.</p>" if not verified or job_blocked
               else "<p>Confirm measurements, joint angles and hardware before cutting.</p>")
            + ("<p><b>Geometry checks:</b> " + cell(" · ".join(map(str, geometry_checks))) + "</p>" if geometry_checks else "")
            + ("<p><b>Hardware / specification / procurement checks (not a cut-size hold):</b> " + cell(" · ".join(map(str, hardware_checks))) + "</p>" if hardware_checks else "")
            + gulf_note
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
body.print-order #cuts,body.print-order .workshop-header,body.print-cuts #order{display:none}body:not(.print-order):not(.print-cuts) #cuts{break-before:page}}
</style></head><body data-order-title="__ORDER_TITLE__" data-cutlist-title="__CUTLIST_TITLE__"><header class="workshop-header"><strong>WEOS workshop materials</strong><p>"""
    html = html.replace("__CUTLIST_TITLE__", cuts_title).replace("__ORDER_TITLE__", order_title)
    identity = " · ".join(label + ": " + cell(value) for label, value in (
        ("Customer", pack.get("customer")), ("Project", pack.get("projectName")),
        ("Quote", pack.get("quoteId") or "Unsaved / not supplied"),
        ("Project ID", pack.get("projectId") or "Unsaved / not supplied"), ("Date", pack.get("date"))))
    if pack.get("quoteVersion") is not None:
        identity += " · Version: " + cell(pack["quoteVersion"])
    from WEOS.factory.fabrication_notes import CUTTING_VERIFICATION_NOTE

    cut_heading = ("<section id='cuts'><h1>Cutting list · What to cut</h1>"
                   "<p class='instruction'><b>For the workshop:</b> Lengths are in mm. Match the item number to the drawing, then read Pieces and Cut length. Do not cut anything marked HOLD.</p>"
                   "<p class='instruction'>" + cell(CUTTING_VERIFICATION_NOTE) + "</p>")
    if part in {"order", "cuts"}:
        title = order_title if part == "order" else cuts_title
        section = order if part == "order" else (cut_heading + "".join(detail) + bar_plan + warehouse_detail + "</section>")
        standalone = html.replace("<title>WEOS Workshop Materials</title>", f"<title>{title}</title>").replace(
            "<body data-order-title=", f'<body class="print-{part}" data-order-title=', 1)
        if part == "order":
            standalone = standalone.split("<body ", 1)[0] + '<body class="print-order">'
            import base64
            import logging
            try:
                from WEOS.factory.supplier_order_pdf import render_supplier_order_pdf
                encoded = base64.b64encode(render_supplier_order_pdf(order_data)).decode("ascii")
                native_link = (
                    f'<a id="native-order-download" download="{order_title}.pdf" aria-disabled="true">Download PDF</a> '
                    '<a id="native-order-view" target="_blank" rel="noopener" aria-disabled="true">Open PDF</a>'
                    '<span id="native-order-status" role="status"></span>'
                    f'<script type="application/octet-stream" id="native-order-bytes">{encoded}</script>'
                    """<script>
(function(){
  const download=document.getElementById('native-order-download');
  const view=document.getElementById('native-order-view');
  const status=document.getElementById('native-order-status');
  try {
    const binary=atob(document.getElementById('native-order-bytes').textContent.trim());
    const bytes=new Uint8Array(binary.length);
    for(let i=0;i<binary.length;i++) bytes[i]=binary.charCodeAt(i);
    // Use the exact original PDF bytes; no second request or rendering.
    // Blob URLs support ordinary browser downloads and opening the PDF viewer.
    const url=URL.createObjectURL(new Blob([bytes],{type:'application/pdf'}));
    download.href=url;
    view.href=url;
    download.removeAttribute('aria-disabled');
    view.removeAttribute('aria-disabled');
  } catch(e) {
    status.textContent='PDF download could not be prepared. Reopen this report and retry; the HTML report remains available.';
    status.className='hold';
  }
  // Deliberately do not revoke the URL on click: the download or viewer may
  // still be reading the Blob. The browser releases it with the document.
})();
</script>"""
                )
            except Exception:
                logging.getLogger(__name__).exception("Native supplier order PDF generation failed")
                native_link = '<span class="hold">PDF generation failed. Reopen this report and retry; the HTML report remains available.</span>'
            return (standalone + '<nav>' + native_link + '<button type="button" onclick="updateSupplierPrintDate();window.print()">Print / Save as PDF</button></nav>'
                    + order + order_date_script + "</body></html>")
        return (standalone
                + identity + '</p></header><nav><button type="button" onclick="window.print()">Print / Save as PDF</button></nav>'
                + section + "</body></html>")
    return (html + identity +
            """</p></header><nav><a href="#order">What to order</a><a href="#cuts">What to cut / for whom</a>
<button type="button" onclick="printPart('order')">Print purchase estimate</button>
<button type="button" onclick="printPart('cuts')">Print per-item cutting</button></nav>"""
            + order + order_date_script + cut_heading + "".join(detail) + bar_plan + """</section><script>
const reportTitle = document.title;
function printPart(part){
  if (part !== 'order' && part !== 'cuts') return;
  document.body.classList.remove('print-order','print-cuts');
  document.body.classList.add('print-'+part);
  document.title = part === 'order' ? document.body.dataset.orderTitle : document.body.dataset.cutlistTitle;
  if (part === 'order') updateSupplierPrintDate();
  window.print();
}
window.addEventListener('afterprint',()=>{
  document.body.classList.remove('print-order','print-cuts');
  document.title = reportTitle;
});
</script></body></html>""")
