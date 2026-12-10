"""Compact print views of the existing material report; no new cut guesses."""
from html import escape
from math import isfinite
from typing import Mapping


def n(value):
    try:
        f = float(value)
        return f"{f:.3f}".rstrip("0").rstrip(".") if isfinite(f) else "—"
    except (TypeError, ValueError):
        return "—"


def cell(value):
    return escape(str(value if value not in (None, "") else "—"), quote=True)


def table(headers, rows, empty):
    if not rows:
        return f"<p>{cell(empty)}</p>"
    return ("<table><thead><tr>" + "".join(f"<th>{cell(x)}</th>" for x in headers)
            + "</tr></thead><tbody>" + "".join(
                "<tr>" + "".join(f"<td>{cell(x)}</td>" for x in row) + "</tr>" for row in rows
            ) + "</tbody></table>")


def render_workshop_export(pack: Mapping) -> str:
    sides = {"track vertical":"Track jambs (left/right)", "track top":"Top track",
             "track bottom":"Bottom track", "shutter handle":"Handle stile",
             "shutter top":"Shutter top", "shutter bottom":"Shutter bottom"}
    lines = pack.get("lines") or []
    held = sum(row.get("geometryVerified") is not True or len(row.get("costIssues") or []) > 0
               or bool(row.get("incomplete")) for row in lines)
    bars = []
    for m in pack.get("purchaseList") or []:
        key = str(m.get("key") or "").split("|")
        series = key[0] if len(key) == 3 else m.get("profileFamily")
        finish = key[-1] if len(key) == 3 else ""
        bars.append([m.get("sectionName"), series, finish, n(m.get("stdLengthFt")), n(m.get("bars")), n(m.get("purchaseKg"))])
    special_bars = []
    for item in lines:
        for m in item.get("materials") or []:
            if m.get("kind") == "section_total" and m.get("stock") and m.get("pcs"):
                special_bars.append([item["serial"], m.get("name"), m["stock"], n(m["pcs"]), n(m.get("purchaseKg"))])
    hardware = [[h.get("name"), n(h.get("qty")), h.get("unit")] for h in pack.get("hardwareSummary") or []]
    glass = [[g.get("name"), n(g.get("areaSft"))] for g in pack.get("glassSummary") or []]
    order = (
        "<section id='order'><h1>1. Purchase estimate</h1>"
        "<p>Buy quantities are full new bars, not cut pieces. Existing offcuts and supplier pack sizes are not applied. Confirm the cutting inputs, stock and saw allowance before ordering.</p>"
        + (f"<p class='hold'>{held} of {len(lines)} items have unverified geometry or missing data. Do not place a final order from this estimate.</p>" if held else "")
        + "<h2>Profile stock</h2>" + table(["Section","Series","Finish","Bar length (ft)","Buy bars","Purchase kg"],bars,"No quote-wide profile stock plan available.")
        + ("<h2>Specialty stock (per product)</h2>" + table(["Item","Section","Stock length","Buy bars","Purchase kg"],special_bars,"") if special_bars else "")
        + "<h2>Hardware requirements</h2>"
        + table(["Hardware","Required qty","Unit"],hardware,"No hardware requirements available.")
        + "<h2>Glass area estimate</h2>"
        + table(["Glass package","Total sq ft"],glass,"No glass area estimated.")
        + "</section>"
    )
    detail = []
    for row in lines:
        dims = f"{n(row.get('width'))} × {n(row.get('height'))} mm"
        title = " · ".join(str(x) for x in (row.get("serial"), row.get("location"), row.get("product"), dims) if x)
        verified = row.get("geometryVerified") is True and not row.get("costIssues") and not row.get("incomplete")
        scale = 1 if row.get("quantitiesAreLineTotals") else float(row.get("qty") or 1)
        profiles = []
        for m in row.get("materials") or []:
            if m.get("kind") != "profile" or not m.get("cutLengthM"):
                continue
            side = m.get("sides") or m.get("roleLabel") or m.get("role") or ""
            profiles.append([m.get("name"), sides.get(side, str(side).replace("_"," ")),
                             n(float(m["cutLengthM"]) * 1000), n(float(m.get("pcs") or 0) * scale), m.get("joint") or m.get("angle")])
        g = row.get("glass") or {}
        panes = [[f"Pane {i+1}", g.get("name"), f"{n(pane.get('widthMm'))} × {n(pane.get('heightMm'))}", n(row.get("qty"))]
                 for i,pane in enumerate(g.get("panes") or []) if pane.get("widthMm") and pane.get("heightMm")]
        for m in row.get("materials") or []:
            if m.get("kind") in ("roof_cover","mesh"):
                panes.append(["Roof / mesh",m.get("name"),"Verify separately",n(m.get("pcs") or m.get("qty"))])
        hw = [[h.get("name"), n(float(h.get("qty") or 0) * scale), h.get("unit")] for h in row.get("hardware") or [] if h.get("qty")]
        checks = row.get("costIssues") or row.get("incomplete") or []
        detail.append(
            "<article><h2>" + cell(title) + "</h2><p>Openings: " + cell(n(row.get("qty"))) + " · Finish: " + cell(row.get("colour")) + "</p>"
            + ("<p class='hold'>ESTIMATE ONLY — DO NOT CUT. Confirm catalogue deductions and hardware.</p>" if not verified
               else "<p>Confirm measurements, joint angles and hardware before cutting.</p>")
            + ("<p>" + cell(" · ".join(map(str, checks))) + "</p>" if checks else "")
            + table(["Profile","Side / member","Each cut (mm)","Pieces for this item","Joint"],profiles,"No section cuts listed.")
            + (table(["Position","Glass / infill","Size (mm)","Pieces for this item"],panes,"") if panes else "")
            + (table(["Hardware for this item","Qty","Unit"],hw,"") if hw else "") + "</article>"
        )
    html = """<!doctype html><html><head><meta charset="utf-8"><title>WEOS Workshop Materials</title>
<style>
body{font:14px system-ui,sans-serif;max-width:1100px;margin:20px auto;padding:0 14px;color:#18252a}
nav{display:flex;gap:12px;flex-wrap:wrap;margin:1rem 0}button{padding:.55em .8em}
h1{font-size:1.4rem;margin:1em 0 .4em}h2{font-size:1.08rem;margin:1em 0 .4em}p{margin:.35em 0 .55em}
table{border-collapse:collapse;width:100%;margin:.4em 0 .7em}td,th{border:1px solid #b5c9cb;text-align:left;padding:4px 6px;overflow-wrap:anywhere}th{background:#edf5f4}
article{border-top:2px solid #6c8d8e;padding:.4em 0;margin:.75em 0}.hold{color:#852319;font-weight:700}
@media print{body{font-size:10pt;margin:0;padding:0}nav{display:none}tr{break-inside:avoid}thead{display:table-header-group}h2{break-after:avoid}
body.print-order #cuts,body.print-cuts #order{display:none}body:not(.print-order):not(.print-cuts) #cuts{break-before:page}}
</style></head><body><header><strong>WEOS workshop materials</strong><p>"""
    return (html + cell(pack.get("projectName") or pack.get("customer")) + " · " + cell(pack.get("date")) +
            """</p></header><nav><a href="#order">What to order</a><a href="#cuts">What to cut / for whom</a>
<button type="button" onclick="printPart('order')">Print purchase estimate</button>
<button type="button" onclick="printPart('cuts')">Print per-item cutting</button></nav>"""
            + order + "<section id='cuts'><h1>2. Window-wise cutting and hardware</h1>"
            + "<p>Quantities are for the displayed item. This is not a numbered bar-by-bar cut plan; verify bar stock and kerf.</p>"
            + "".join(detail) + """</section><script>
function printPart(part){document.body.classList.add('print-'+part);window.print();}
window.addEventListener('afterprint',()=>document.body.classList.remove('print-order','print-cuts'));
</script></body></html>""")
