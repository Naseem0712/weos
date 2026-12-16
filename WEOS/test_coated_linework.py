from xml.etree import ElementTree as ET

import pytest

from WEOS.api.server import PreviewRequest, api_gate_quote, api_preview, api_shower_quote
from WEOS.factory.geometry import casement_hinge_svg
from WEOS.factory.powder_finishes import joint_ink, stale_coated_linework

SHADE = "interpon_sda53n"
CHAMPAGNE = "#aca27d"


def preview(product, system, suffix, **extra):
    args = dict(product=product, system=system, width=3962, height=2438, colour=SHADE+suffix, **extra)
    return api_preview(PreviewRequest(**args))["svg"]


def test_sliding_frame_and_shutter_edges_remain_visible_in_two_track_overlap():
    opts = dict(trackCount=2, glassShutters=2)
    plain = ET.fromstring(preview("29mm_sliding", "sliding", "__s0", **opts))
    painted = ET.fromstring(preview("29mm_sliding", "sliding", "__s1", **opts))
    assert painted.get("viewBox")==plain.get("viewBox")
    assert plain.get("data-shutters")==painted.get("data-shutters")
    sash = painted.findall(".//*[@data-coated-sash-edge]")
    assert len(sash)>=2 and all(p.get("stroke")!=CHAMPAGNE for p in sash)
    original = plain.findall(".//*[@data-frame-joint]")
    assert not original and painted.findall(".//*[@data-frame-joint]")
    assert painted.findall(".//*[@data-coated-hardware]") and not plain.findall(".//*[@data-coated-hardware]")
    assert any(p.get("fill")=="#191c1f" for p in painted.iter())
    assert painted.get("data-coated-linework")=="v2"


def test_casement_paints_actual_mullion_and_keeps_both_door_edges():
    cfg = dict(casementPanels=[{"role":"openable"} for _ in range(4)])
    svg = preview("40mm_casement_standard","casement","__s1",**cfg)
    root = ET.fromstring(svg)
    assert len(root.findall(".//*[@data-powder-face='sash']")) == 4
    mullions = root.findall(".//*[@data-powder-face='mullion']")
    assert len(mullions)==3 and all(m.get("fill")==CHAMPAGNE for m in mullions)
    assert len(root.findall(".//*[@data-coated-sash-edge]"))>=4
    assert all(p.get("fill")=="#191c1f" for p in root.findall(".//*[@data-hinge='1']"))
    neutral = ET.fromstring(preview("40mm_casement_standard","casement","__s0",**cfg))
    assert not neutral.findall(".//*[@data-powder-face]")
    assert all(p.get("fill")!="#191c1f" for p in neutral.findall(".//*[@data-hinge='1']"))


def test_ironwork_hardware_matches_finish_and_unpainted_stays_line_only():
    cfg=dict(bayType="folding_privacy",widthMm=3962,heightMm=2438,foldLeft=2,foldRight=2,chokhatEnabled=True)
    old,new = (api_gate_quote({**cfg,"finish":SHADE+mode}) for mode in ("__s0","__s1"))
    assert old["quote"]["cost"]==new["quote"]["cost"]
    plain,painted = (ET.fromstring(r["svg"]) for r in (old,new))
    for attr in ("data-role='handle'", "data-gate-hinge='1'"):
        pieces = painted.findall(f".//*[@{attr}]")
        assert pieces and all(p.get("fill")==CHAMPAGNE and p.get("stroke")==joint_ink(CHAMPAGNE) for p in pieces)
        assert all(p.get("fill")=="none" for p in plain.findall(f".//*[@{attr}]"))
    assert not stale_coated_linework(new["svg"])


@pytest.mark.parametrize("extra,hardware", [
    ({"operation":"hinged"}, "data-hinge"),
    ({"operation":"sliding"}, "data-roller"),
    ({"partitionConfig":"1+2","glassThicknessMm":6}, "data-roller"),
])
def test_partition_hardware_tracks_shade_and_strokes_are_slim_with_or_without_paint(extra, hardware):
    cfg=dict(widthMm=1800,heightMm=2095,shape="straight",frameKind="profile",handle=True,**extra)
    plain,new = (api_shower_quote({**cfg,"powderCoatId":SHADE+mode}) for mode in ("__s0","__s1"))
    assert plain["quote"]==new["quote"]
    clean,painted = (ET.fromstring(r["svg"]) for r in (plain,new))
    for root in (clean,painted):
        assert root.get("data-shower-linework")=="slim-v2"
    assert clean.get("viewBox")==painted.get("viewBox")
    for key in (hardware,"data-shower-handle-grip"):
        p = painted.findall(f".//*[@{key}]")
        assert p and all(x.get("fill")==CHAMPAGNE and x.get("stroke")==joint_ink(CHAMPAGNE) for x in p)
        assert all(x.get("fill")!=CHAMPAGNE for x in clean.findall(f".//*[@{key}]"))

@pytest.mark.parametrize("w,h", [(20.0, 60.0), (60.0, 20.0)])
def test_hinge_dividers_connect_to_both_outline_edges(w,h):
    from math import sqrt
    root = ET.fromstring("<svg>"+casement_hinge_svg(w/2,h/2,w=w,h=h)+"</svg>")
    body = root[0]
    r = float(body.get("rx"))
    assert len(root.findall("./*[@data-hinge-bar]")) == 2
    for line in root[1:]:
        y = float(line.get("y1"))
        d = max(0.0,r-min(y,h-y))
        x = r-sqrt(r*r-d*d)
        assert float(line.get("x1")) == pytest.approx(x, abs=.02)
        assert float(line.get("x2")) == pytest.approx(w-x, abs=.02)
        assert line.get("stroke") == body.get("stroke")
