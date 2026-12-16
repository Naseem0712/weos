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


@pytest.mark.parametrize("width,height", [(800, 650), (3962, 2438)])
@pytest.mark.parametrize("style,plate", [("standard", (30.0, 115.0)), ("mortice", (28.0, 112.0))])
def test_casement_plate_stays_readable_at_small_and_large_openings(width, height, style, plate):
    from WEOS.factory.window_handle_symbol import is_stale_default_handle_svg

    args = dict(product="40mm_casement_standard", system="casement", width=width, height=height,
                handleStyle=style, colour=SHADE+"__s1")
    svg = api_preview(PreviewRequest(**args))["svg"]
    groups = ET.fromstring(svg).findall(".//*[@data-casement-plate='casement-plate-v2']")
    assert groups and not is_stale_default_handle_svg(args, svg)
    assert is_stale_default_handle_svg(args, svg.replace("casement-plate-v2", "old"))
    for group in groups:
        backplate = group[0][0]
        assert (float(backplate.get("width")), float(backplate.get("height"))) == plate
        assert group[0].get("transform").split("scale")[1] in ("(1.00000 1.00000)", "(-1.00000 1.00000)")
        assert group[0].get("fill") == "#191c1f"


def test_ironwork_grip_and_returns_preserve_declared_handle_size():
    from WEOS.factory.window_handle_symbol import is_stale_default_handle_svg

    cfg = dict(bayType="folding_privacy", widthMm=3962, heightMm=2438, foldLeft=2,
               foldRight=2, chokhatEnabled=True, finish=SHADE+"__s1")
    reply = api_gate_quote(cfg)
    svg = reply["svg"]
    assert not is_stale_default_handle_svg({}, svg)
    assert is_stale_default_handle_svg({}, svg.replace("gate-pull-v3", "old"))
    root = ET.fromstring(svg)
    pulls = root.findall(".//*[@data-pull-revision='gate-pull-v3']")
    legs = root.findall(".//*[@data-role='handle_stub']")
    feet = root.findall(".//*[@data-role='handle_foot']")
    assert len(pulls) == 2 and len(legs) == len(feet) == 4
    assert {p.get("data-grip-side") for p in pulls} == {"L", "R"}
    for i, pull in enumerate(pulls):
        assert float(pull.get("rx")) > 0 and pull.get("fill") == CHAMPAGNE
        assert float(pull.get("data-face-mm")) == 25
        gx, gw = (float(pull.get(k)) for k in ("x", "width"))
        inward = 1 if pull.get("data-grip-side") == "L" else -1
        for foot, leg in zip(feet[2*i:2*i+2], legs[2*i:2*i+2]):
            fx, fw = (float(foot.get(k)) for k in ("x", "width"))
            mount = float(foot.get("data-mount-x"))
            assert abs(fx + fw/2 - mount) < .02
            assert inward * ((gx + gw/2) - mount) > gw
            start, end, *_ = (tuple(map(float,p.split(","))) for p in leg.get("points").split())
            assert fx < start[0] < fx+fw and gx < end[0] < gx+gw
            assert abs(start[1] - end[1]) > 1
            assert foot.get("fill") == leg.get("fill") == CHAMPAGNE


@pytest.mark.parametrize("kind", ["sliding_gate", "sliding_swing_gate"])
@pytest.mark.parametrize("handle_side", ["L", "R"])
def test_sliding_gate_rail_clearance_and_wheel_overlap_are_to_scale(kind, handle_side):
    from math import sqrt
    import re
    from WEOS.factory.window_handle_symbol import is_stale_default_handle_svg

    cfg = dict(bayType=kind, widthMm=3962, heightMm=2438, handleSide=handle_side,
               chokhatEnabled=True, finish=SHADE+"__s1")
    data = api_gate_quote(cfg)
    svg = data["svg"]
    root = ET.fromstring(svg)
    unit = float(root.get("data-scale-mm-per-px"))
    rail = root.find(".//*[@data-gate-track-layout='clearance-v1']")
    y, leaf_y = float(rail.get("y")), float(rail.get("data-leaf-bottom-y"))
    assert (y - leaf_y)*unit == pytest.approx(25, abs=.02)
    wheels = root.findall(".//*[@data-role='wheel']")
    sliding_leaves = [leaf for leaf in data["quote"]["leaves"] if leaf["role"] == "sliding"]
    assert sliding_leaves and len(wheels) == 2 * len(sliding_leaves)
    for wheel in wheels:
        wx0, top, r, r2, large, wx1, top2 = map(float, re.fullmatch(
            r'M([\d.]+),([\d.]+) A([\d.]+),([\d.]+) 0 ([01]) 0 ([\d.]+),([\d.]+) Z',
            wheel.get("d"),
        ).groups())
        assert (r, top) == (r2, top2)
        centre = top + (1 if large else -1) * sqrt(max(0, r*r-((wx1-wx0)/2)**2))
        assert (centre+r-y)*unit == pytest.approx(10, abs=.12)
        assert top >= leaf_y - .02
    assert not is_stale_default_handle_svg({}, svg)
    assert is_stale_default_handle_svg({}, svg.replace("clearance-v1", "old"))


def test_fixed_and_folding_gates_have_no_floor_track():
    for kind in ("fixed_grill","folding_privacy"):
        data = api_gate_quote(dict(bayType=kind, widthMm=3000, heightMm=2000))
        assert 'data-gate-track-layout=' not in data["svg"]
        assert 'data-role="wheel"' not in data["svg"]
