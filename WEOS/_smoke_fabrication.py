"""Unit and HTTP integration checks for workshop fabrication."""
from io import BytesIO

import math
import os
import re
import tempfile

os.environ["WEOS_DATA_DIR"] = tempfile.mkdtemp(prefix="weos-fabrication-")
for variable in ("DATABASE_URL", "WEOS_DATABASE_URL", "POSTGRES_URL"):
    os.environ.pop(variable, None)

from fastapi.testclient import TestClient

from WEOS.api.server import app
from WEOS.factory.company_workspace import open_workspace
from WEOS.factory.fabrication import marking, pattern_positions, plan_stock, straight_cut
from WEOS.factory.gate_engine import compute_gate
from WEOS.factory.project_store import empty_project, save_project


def check_patterns():
    for width, count, gap, final in (
        (2810, 23, 61.86363636363637, 2747),
        (2040, 17, 60.5625, 1977),
        (2045, 17, 60.875, 1982),
        (2050, 17, 61.1875, 1987),
    ):
        members = pattern_positions(width, [63], [63])
        assert len(members) == count and math.isclose(members[0]["gap"], gap)
        assert marking(members[-1]["start"]) == final
        for i, member in enumerate(members):
            assert marking(member["start"]) == marking(i * (63 + gap))
    mixed = pattern_positions(275, [25, 50, 25], [25, 50, 75], count=4,
                              mode="proportional", locked_gaps={1: 30})
    assert [row["width"] for row in mixed] == [25, 50, 25, 25]
    assert mixed[1]["gap"] == 30
    assert math.isclose(mixed[2]["gap"] / mixed[0]["gap"], 3)
    assert mixed[-1]["start"] + mixed[-1]["width"] == 275
    try:
        pattern_positions(50, [30], [20], count=2, locked_gaps={0: 20})
    except ValueError:
        pass
    else:
        raise AssertionError("Impossible locked pattern accepted")
    from WEOS.factory.fabrication_design import diagonal_cut

    clipped = diagonal_cut(1000, 600, 400, 450)
    assert len(clipped["outline"]) == 5
    assert len(clipped["endStationsMm"][1]) == 3 and clipped["sawPasses"] == 3
    assert clipped["startAngle"] == clipped["endAngle"] == 45
    assert all(0 <= x <= 1000 and 0 <= y <= 600 for x, y in clipped["outline"])
    across = diagonal_cut(1000, 600, 100, 125)
    assert math.isclose(across["lengthMm"], 250) and math.isclose(across["shortPointMm"], 200)
    cut = straight_cut((0, 0), (600, 800), face=25, angles=(45, 90))
    assert math.isclose(cut["longPointMm"], 1000) and math.isclose(cut["shortPointMm"], 975)


def check_stock():
    plan = plan_stock([(1000, "A"), (1800, "B"), (1800, "C")], [3657.6, 4876.8],
                      kerf=3, trim=4, piece_trim=2, offcuts=[{"id": "R1", "lengthMm": 1050}])
    assert len(plan["bars"]) == 2 and plan["bars"][0]["stockId"] == "R1"
    assert plan["purchasedMm"] == 3657.6
    assert math.isclose(plan["grossMm"], sum(plan[key] for key in
                        ("netMm", "kerfMm", "trimMm", "reusableMm", "scrapMm")))
    assert plan_stock([(100, "A")], [100], kerf=3)["unplaced"]


def check_http():
    gst = "22AAAAA0000A1Z5"
    admin = open_workspace(gst, pin="1234", create=True)
    auth = {"X-WEOS-Session": admin["sessionToken"]}
    second = open_workspace("22BBBBB0000B1Z5", pin="5678", create=True)
    other_auth = {"X-WEOS-Session": second["sessionToken"]}
    cfg = {"bayType": "fixed_louvers", "widthMm": 1110, "heightMm": 1100,
           "louverSpacingMode": "edge_spacing", "louverOrientation": "horizontal",
           "frameSectionId": "ms_shs_75x75_3_0", "louverSectionId": "ms_shs_25x25_2_0",
           "supportSectionId": "ms_solid_round_12"}
    quote = compute_gate(cfg)
    assert quote["fabricationProfiles"]
    layout = quote["fixedBays"][0]["fill"]["layout"]
    assert layout["blades"][0]["y0"] == 0
    assert math.isclose(layout["blades"][-1]["y1"], 950)
    doc = empty_project(name="Workshop", customer="Example")
    doc.update(companyGst=gst, lines=[{
        "lineId": "gate-1", "product": "gates_privacy", "width": quote["widthMm"],
        "height": quote["heightMm"], "qty": 2, "gate": quote, "options": {"gate": cfg},
    }])
    # Supply complete approved fixture metadata even when the local catalogue supplies
    # workshop pricing warnings; plan warnings remain active during the test.
    quote["incomplete"] = []
    for section in quote["fabricationProfiles"].values():
        section["stockLengthsMm"] = [4876.8, 6096]
    saved = save_project(doc)
    path = f"/api/projects/{saved['projectId']}/fabrication"
    client = TestClient(app)
    response = client.get(path, headers=auth)
    assert response.status_code == 200 and "Fabrication markings" in response.text
    assert "horizontal" in response.text and "0 Bay 1" in response.text
    assert b"Bar plan" in client.get(path + "?format=csv&precision=0.5", headers=auth).content
    pdf = client.get(path + "?format=pdf&reference=outer", headers=auth)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF"), pdf.text[:250]
    assert client.get(path, headers=other_auth).status_code == 404
    revision = re.search(r"revision=([a-f0-9]{24})", response.text)[1]
    assert client.post(path + f"/{revision}/approve", headers=auth).status_code == 422
    from pypdf import PdfReader

    from WEOS.factory.fabrication_design import MeasuredDesign, measured_report

    panel_profile = "ms_shs_25x25_2_0"
    chokhat_profile = "ms_shs_75x75_3_0"
    product_1 = {
        "name": "Measured Gate A", "width": 3048, "height": 1524,
        "chokhat": {"profile": chokhat_profile, "joint": "mitre"},
        "frame": {"profile": panel_profile, "joint": "butt"},
        "fitClearance": 3, "divider": panel_profile,
        "panels": [
            {"height": 300, "direction": "vertical", "slots": [{"profile": panel_profile, "gap": 63}]},
            {"direction": "horizontal", "slots": [{"profile": panel_profile, "gap": 63}]},
            {"height": 400, "direction": "horizontal", "slots": [{"profile": panel_profile, "gap": 63}]},
        ],
    }
    product_2 = {"name": "Measured Screen B", "width": 600, "height": 800,
                 "frame": {"profile": panel_profile, "joint": "mitre"},
                 "panels": [{"slots": [{"profile": panel_profile, "gap": 63}]}]}
    payload = {"products": [product_1, product_2],
               "supplierStock": {panel_profile: [4876.8, 6096], chokhat_profile: [6096]}}
    preview = client.post(path + "/design/preview", headers=auth, json=payload)
    assert preview.status_code == 200, preview.text
    assert len(preview.json()["drawings"]) == 2 and not preview.json()["warnings"]
    assert client.get(path + "/design", headers=auth).json()["design"] is None
    assert client.put(path + "/design", headers=other_auth, json=payload).status_code == 404
    offcut = {"stockId": "WORKSHOP-R1", "profile": panel_profile, "length": 1800}
    assert client.post(path + "/offcuts", json=offcut, headers=other_auth).status_code == 404
    assert client.post(path + "/offcuts", json=offcut, headers=auth).status_code == 200
    assert client.post(path + "/offcuts", json=offcut, headers=auth).status_code == 409
    assert client.post(path + "/offcuts", json={**offcut, "stockId": "WRONG-COLOUR", "colour": "red"}, headers=auth).status_code == 200
    other_project = save_project({**empty_project(name="Second workshop"), "companyGst": gst})
    competing = f"/api/projects/{other_project['projectId']}/fabrication"
    queued = client.put(competing + "/design", headers=auth, json=payload)
    assert queued.status_code == 200 and queued.json()["offcutCount"] == 1, queued.text
    result = client.put(path + "/design", headers=auth, json=payload)
    assert result.status_code == 200, result.text
    assert result.json()["offcutCount"] == 1, result.text
    revision = result.json()["revision"]
    plan = measured_report(saved, MeasuredDesign.model_validate(payload))
    gate, screen = plan["designs"]
    assert [panel["clearMm"][1] for panel in gate["compartments"]] == [300, 568, 400]
    assert [panel["members"][0]["lengthMm"] for panel in gate["compartments"]] == [300, 2842, 2842]
    by_member = {cut["member"]: cut for cut in gate["cuts"]}
    assert by_member["P1 Chokhat top"]["lengthMm"] == 3048
    assert round(by_member["P1 Chokhat top"]["shortPointMm"]) == 2898
    assert by_member["P1 Frame left"]["lengthMm"] == 1368
    assert by_member["P1 Frame top"]["lengthMm"] == 2842
    assert by_member["P1 Frame top"]["startAngle"] == 90
    assert screen["cuts"][2]["lengthMm"] == 600
    assert any({cut["member"][:2] for cut in bar["cuts"]} >= {"P1", "P2"}
               for group in plan["stock"] for bar in group["bars"])
    pages = PdfReader(BytesIO(client.get(path + "?format=pdf", headers=auth).content)).pages
    assert "Measured Gate A" in pages[0].extract_text() and "Measured Screen B" not in pages[0].extract_text()
    assert "Measured Screen B" in pages[1].extract_text()
    approved = client.post(path + f"/{revision}/approve", headers=auth)
    assert approved.status_code == 200, approved.text
    assert client.post(path + f"/{revision}/approve", headers=auth).status_code == 200
    assert client.post(competing + f"/{queued.json()['revision']}/approve", headers=auth).status_code == 409
    replanned = client.put(competing + "/design", headers=auth, json=payload)
    assert replanned.json()["offcutCount"] == 0 and replanned.json()["revision"] != queued.json()["revision"]
    assert client.put(path + "/design", headers=auth, json=payload).json()["revision"] == revision
    diagonal = {**product_2, "panels": [{"direction": "diagonal", "slots": [{"profile": panel_profile, "gap": 63}]}]}
    diagonal_payload = {**payload, "products": [diagonal]}
    diagonal_plan = measured_report(saved, MeasuredDesign.model_validate(diagonal_payload))
    assert not diagonal_plan["warnings"]
    assert any(row.get("endStationsMm") for row in diagonal_plan["designs"][0]["cuts"])
    assert "polygon" in client.post(path + "/design/preview", headers=auth,
                                    json=diagonal_payload).json()["drawings"][0]

    assert client.get(f"/api/projects/{saved['projectId']}", headers=auth).json()["lines"][0]["width"] == quote["widthMm"]
    product_2["qty"] = 3
    assert client.put(path + "/design", headers=auth, json=payload).status_code == 200
    old = client.get(path + f"?revision={revision}", headers=auth)
    assert "Superseded production revision" in old.text
    assert "Draft" in client.get(path, headers=auth).text
    assert client.post(path + f"/{revision}/approve", headers=auth).status_code == 409


if __name__ == "__main__":
    check_patterns()
    check_stock()
    check_http()
    print("OK fabrication patterns, diagonal lengths, stock balance, PDF/CSV, revisions and ownership")
