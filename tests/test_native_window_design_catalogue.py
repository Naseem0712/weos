"""Packaged original native design catalogue integrity; not a production release."""
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET
import json,re
ROOT=Path(__file__).resolve().parents[1]/"WEOS"/"website"
def test_catalogue_unique_and_geometry():
    rows=json.loads((ROOT/"window-design-presets.json").read_text())
    assert len(rows)==118 and Counter(r["family"] for r in rows)=={"casement":63,"sliding":55}
    assert len({r["id"] for r in rows})==len(rows)
    signatures=set()
    for r in rows:
        w,h=r["width"],r["height"]
        assert w>0 and h>0 and r["review"]
        if r["family"]=="casement":
            assert set(r["series"])=={"40mm_casement_standard","50mm_casement_prestige"}
            bands=r["layout"]["bands"];assert 1<=len(bands)<=4
            assert abs(sum(b["heightMm"] for b in bands)-h)<.1
            for b in bands:
                assert 1<=len(b["panels"])<=4
                assert abs(sum(p["widthMm"] for p in b["panels"])-w)<.1
                assert all(p["role"] in {"fix","openable","top_hung"} for p in b["panels"])
            # Ratios, operation and local subdivision are topology, not size
            # or finish-only duplicates; rounded to native drawing precision.
            sig=("casement",tuple((round(b["heightMm"]/h,4),tuple((round(p["widthMm"]/w,4),p["role"],p.get("handleSide") if p["role"]=="openable" else None,json.dumps(p.get("subdivision"),sort_keys=True)) for p in b["panels"])) for b in bands))
        else:
            c=r["config"];n=c["glassShutters"];fixed=c.get("fixShutters",[])
            assert 1<=n<=4 and all(0<i<=n for i in fixed) and len(set(fixed))<n
            assert c["opening"] in {"center","side"} and c["openingExplicit"]
            parts=c.get("partitions",[]);sides=tuple(sorted(p["side"] for p in parts))
            assert len(set(sides))==len(sides)
            assert sum(p["sizeMm"] for p in parts if p["side"] in ("left","right"))<w
            assert sum(p["sizeMm"] for p in parts if p["side"] in ("top","bottom"))<h
            sig=("sliding",c["trackCount"],n,c.get("meshShutters",0),c["opening"],tuple(sorted(fixed)),sides)
        assert sig not in signatures,(r["id"],sig)
        signatures.add(sig)
def test_every_card_has_native_vector_thumbnail():
    rows=json.loads((ROOT/"window-design-presets.json").read_text());cache={}
    for r in rows:
        paths=(list(r["thumbAssetBySeries"].values()) if r["family"]=="casement" else [r["thumbAsset"]])
        for f in paths:
            assert re.fullmatch(r"window-design-thumbs-\d+\.json",f)
            if f not in cache:cache[f]=json.loads((ROOT/f).read_text())
            native=cache[f][r["id"]]
            assert native.startswith("<svg") and len(native)<200000
            svg=ET.fromstring(native)
            assert svg.tag.endswith("svg") and svg.get("viewBox")
            assert len(list(svg.iter()))>10
            assert not any(e.tag.split("}")[-1].lower() in {"script","foreignobject","iframe","image","a"} for e in svg.iter())
