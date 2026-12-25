"""Generate local thumbnail-only views from the actual native layout engines.

No prices, customer details, or stock decisions enter these assets. Dimensions
in a card are illustrative; the user's editable draft is the authoritative job.
"""
import json
import subprocess
from pathlib import Path
from xml.etree import ElementTree as ET
from WEOS.factory.pipeline import generate_job
from WEOS.factory.svg_export import render_svg_string
from WEOS.factory.ventilator_engine import compute_ventilator, ventilator_svg
ET.register_namespace("", "http://www.w3.org/2000/svg")
BASE=Path(__file__).resolve().parents[1]/"WEOS/website"

def compact(svg, box=None):
    from scripts.build_window_design_library import compact_svg
    # Use the native crop helper on a temporary file, no exported quote modified.
    import tempfile
    root=ET.fromstring(svg)
    if box:
        root.set("data-elevation-box"," ".join(map(str,box)))
    # Thumbnail has separate accessible titles/captions, keep shape and arrows.
    for parent in root.iter():
        for child in list(parent):
            if child.tag.rsplit("}",1)[-1]=="text":parent.remove(child)
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp)/"native.svg"
        p.write_text(ET.tostring(root,encoding="unicode"))
        text=compact_svg(p)
    # Retain native geometry; improve line legibility for tiny cards.
    node=ET.fromstring(text)
    for el in node.iter():
        if el.get("stroke") not in (None,"none") and el.get("stroke-width"):
            el.set("vector-effect","non-scaling-stroke")
            el.set("stroke-width","0.7")
    return ET.tostring(node,encoding="unicode")

def engineering():
    models=json.loads(subprocess.check_output(["node","-e",
        "console.log(JSON.stringify(require(process.argv[1])))",str(BASE/"engineering-window-presets.js")],text=True))
    out={}
    for model in models:
        if "entry" not in model:continue
        line=model["entry"]
        job=generate_job(line["width"],line["height"],line["product"],section_series=line["sectionSeries"],
            glass=line["glass"],colour="matt_black",system=line["system"],
            casement_layout=line.get("casementLayout"),track_count=line.get("trackCount"),
            glass_count=line.get("glassShutters"),mesh_count=line.get("meshShutters"),mesh=line.get("mesh",False),
            partitions=line.get("partitions"),opening=line.get("opening"),opening_explicit=line.get("openingExplicit",False),
            fixed_shutters=line.get("fixShutters"),drawing_only=True)
        assert job.layout_meta["system"]==line["system"],model["id"]
        out[model["id"]]=compact(render_svg_string(job.drawing,colour=None,annotations=False,include_plan=False))
    return out

def ventilators():
    from WEOS.factory.ventilator_presets import FAN_PLACEMENTS, SERIES
    cards=[("split","split",False,None),("fixed","fixed",False,None),
           ("fixed_full","fixed_full",False,None),("full_cutout","full_cutout",True,None),
           ("side_louver","side_louver",False,None)]
    cards.extend(("side_louver_"+p,"side_louver",True,p) for p in FAN_PLACEMENTS)
    cards.append(("top_hung_fan_bottom_fixed","top_hung_fan_bottom_fixed",True,None))
    out={}
    for series in SERIES:
        out[series]={}
        for key,preset,exhaust,placement in cards:
            cfg=dict(widthMm=900,heightMm=800,qty=1,sectionSeries=series,layoutPreset=preset,
                     glassId="5mm_clear_toughened",glassThicknessMm=5,glassColour="clear",
                     glassToughened=True,colour="matt_black",exhaust=exhaust,louversSide="right",
                     fanDiameterMm=200)
            if placement:cfg["fanPlacement"]=placement
            q=compute_ventilator(cfg)
            assert q["presetPlan"]["preset"]==preset
            if exhaust:assert not any(p.get("fan") and p.get("role")=="louvers" for p in q["presetPlan"]["panels"])
            out[series][key]=compact(ventilator_svg({**cfg,"cadPreview":True},q),(24,28,900*210/800,210))
    return out

def telescopic():
    from WEOS.factory.woodenmax_telescopic import WoodenMaxTelescopicPreviewBody, telescopic_public_preview
    presets=["plain","double-divider","mixed-fluted","capsule","alternating-capsule","arch",
             "georgian-bars","fluted-cross-band","georgian-transom","low-contrast-band","nr-privacy"]
    out={}
    for preset in presets:
        glass="fluted_8_clear" if preset=="fluted-cross-band" else "8mm_toughened"
        body=WoodenMaxTelescopicPreviewBody(width=3200,height=2130,configuration="1+3",glass=glass,
                                          finish="matt_black",designPreset=preset)
        data=telescopic_public_preview(body)
        assert data["designPreset"]==preset and data["configuration"]=="1+3"
        root=ET.fromstring(data["svg"])
        x,ybottom,scale=map(float,root.get("data-draft-frame").split())
        root_box=(x,ybottom-body.height*scale,body.width*scale,body.height*scale)
        out[preset]=compact(data["svg"],root_box)
    return out

def vendor_telescopic_patterns():
    from WEOS.factory.partition_gallery_patterns import ARCH_LAYOUTS, GEORGIAN_LAYOUTS
    from WEOS.factory.woodenmax_telescopic import WoodenMaxTelescopicDesignBody, telescopic_design_template
    from WEOS.factory.glass_partition_engine import compute_partition, partition_svg
    output={}
    for group,patterns in (("telescopic-arches",ARCH_LAYOUTS),("telescopic-georgian",GEORGIAN_LAYOUTS)):
        rows={}
        for preset in patterns:
            w,h=3200,2130
            template=telescopic_design_template(WoodenMaxTelescopicDesignBody(width=w,height=h,configuration="1+3",preset=preset))
            quote=compute_partition(dict(widthMm=w,heightMm=h,qty=1,partitionConfig="1+3",glassThicknessMm=8,
                                         glassId="8mm_toughened",colour="matt_black",partitionDesign=template),geometry_only=True)
            svg=partition_svg(quote,rose_gloss=False)
            x,ybottom,scale=map(float,ET.fromstring(svg).get("data-draft-frame").split())
            rows[preset]=compact(svg,(x,ybottom-h*scale,w*scale,h*scale))
        output[group]=rows
    return output

if __name__=="__main__":
    data={"engineering":engineering(),"ventilator":ventilators(),"telescopic":telescopic()}
    for name,rows in [("engineering",data["engineering"]),("ventilator-c40",data["ventilator"]["40mm_casement_standard"]),
                      ("ventilator-c50",data["ventilator"]["50mm_casement_prestige"]),("telescopic",data["telescopic"]),*vendor_telescopic_patterns().items()]:
        (BASE/("preset-card-"+name+".json")).write_text(json.dumps(rows,separators=(",",":"),ensure_ascii=False))
    print(len(data["engineering"]), "engineering drawings;", sum(len(v) for v in data["ventilator"].values()),"ventilator drawings;",len(data["telescopic"]),"telescopic drawings")
