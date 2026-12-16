from fastapi.testclient import TestClient

from WEOS.api.server import app

PATH = "/api/public/woodenmax/gate-preview"
EXPECTED = {"svg", "widthMm", "heightMm", "areaSqFt", "weightKg", "weightPartial", "finishLabel",
            "pricingStatus", "saleUnit", "notes"}


def test_public_gate_preview_matches_size_finish_and_excludes_private_output():
    client = TestClient(app)
    base = {"type":"sliding_gate", "widthMm":3050, "heightMm":2135}
    black = client.post(PATH, json=base)
    assert black.status_code == 200
    assert black.headers["cache-control"] == "no-store"
    data = black.json()
    assert set(data) == EXPECTED
    assert data["widthMm"] == 3050 and data["heightMm"] == 2135
    assert data["weightKg"] > 0 and data["areaSqFt"] > 0
    assert data["pricingStatus"] == "quote-only" and data["saleUnit"] is None
    assert 'data-powder-coat="interpon_sn25an__s1"' in data["svg"]
    cfg = {**base, "widthMm":3962, "colour":"grey"}
    updated = client.post(PATH, json=cfg).json()
    assert updated["widthMm"] == 3962
    assert updated["weightKg"] > data["weightKg"]
    assert 'data-powder-coat="interpon_sp12an__s1"' in updated["svg"]
    assert client.post(PATH, json={**base, "msRatePerKg":1}).status_code == 422
    assert client.post(PATH, json={**base, "widthMm":6550}).status_code == 422
    assert client.post(PATH, json={**base, "colour":"other"}).status_code == 422


def test_gate_variants_are_planned_as_different_configurations():
    client = TestClient(app)
    base = {"widthMm":3658, "heightMm":2134, "colour":"none"}
    cases = {}
    for bay in ("sliding_gate", "sliding_swing_gate", "swing_gate", "folding_door", "folding_privacy", "fixed_louvers"):
        case = client.post(PATH, json={**base,"type":bay})
        assert case.status_code == 200, bay
        data = case.json()
        assert f'data-bay-type="{bay}"' in data["svg"]
        assert data["finishLabel"] == "Uncoated"
        assert "data-powder-coat=" not in data["svg"]
        cases[bay] = data["svg"]
    assert len(set(cases.values())) == len(cases)
    horizontal = client.post(PATH, json={**base, "type":"fixed_louvers", "orientation":"horizontal"}).json()
    assert horizontal["svg"] != cases["fixed_louvers"]
    invalid = client.post(PATH, json={**base, "type":"folding_door", "foldingLeft":4, "foldingRight":4})
    assert invalid.status_code == 422
