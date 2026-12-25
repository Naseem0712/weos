"""Native design cards have clean geometry for each selectable preset."""
from pathlib import Path
import json, re
from xml.etree import ElementTree as ET

BASE=Path(__file__).resolve().parents[1]/"WEOS/website"
def load(name):
    return json.loads((BASE/("preset-card-"+name+".json")).read_text())

def test_native_thumbnail_assets_are_complete_and_safe():
    html=(BASE/"index.html").read_text()
    assert set(load("engineering"))=={"W01","W02","W03","W04","W05","W07"}
    assert "HOLD · no verified layout" in html
    assert set(load("ventilator-c40"))==set(load("ventilator-c50"))==set(re.findall('data-vt-card="([^"]+)"',html))
    assert len(load("ventilator-c40"))==11
    groups=("telescopic","telescopic-arches","telescopic-georgian")
    assert set().union(*(set(load(name)) for name in groups))==set(re.findall('data-wm-tel-card="([^"]+)"',html))
    assert [len(load(name)) for name in groups]==[11,6,10]
    for name in ("engineering","ventilator-c40","ventilator-c50",*groups):
        for asset in load(name).values():
            root=ET.fromstring(asset)
            assert root.tag.endswith("svg") and root.get("viewBox") and len(asset)<200000
            assert not any(x.tag.rsplit("}",1)[-1] in {"script","foreignObject","image","a","text"} for x in root.iter())
            assert not any(key.rsplit("}",1)[-1].lower().startswith("on") for x in root.iter() for key in x.attrib)

def test_owner_rate_fields_do_not_seed_unsupported_parts():
    html=(BASE/"index.html").read_text()
    for key,field in (("louverPerSqft","vtLouverRate"),("fanOpeningPerPc","vtOpeningRate"),("fanBayMountingPerPc","vtFanMountRate")):
        assert html.count("['"+field+"','"+key+"']")==2  # configuration and restore
        assert re.search(fr'<input id="{field}"[^>]+placeholder="Confirm actual"',html)
    assert "fanVariant" in html and "data-vt-fan=\"glass_cutout\"" in html

def test_118_existing_library_assets_resolve():
    entries=json.loads((BASE/"window-design-presets.json").read_text())
    assert len(entries)==118
    chunks={}
    for record in entries:
        for file in set(record.get("thumbAssetBySeries",{}).values())|({record["thumbAsset"]} if record.get("thumbAsset") else set()):
            if file not in chunks:chunks[file]=json.loads((BASE/file).read_text())
            svg=chunks[file][record["id"]]
            assert svg.startswith("<svg") and len(svg)<200000
