"""Regression at the existing WEOS V1 UI and HTTP entry points, no stored-data writes."""
from copy import deepcopy
import re
from unittest.mock import patch

from fastapi.testclient import TestClient

from WEOS.api import server


def test_active_shell_and_api_keep_only_deterministic_workflows():
    client = TestClient(server.app)
    shell = client.get("/").text
    bundle_path = re.search(r'<script defer src="(/weos-app/[0-9a-f]{64}\.js)"', shell)[1]
    bundle = client.get(bundle_path)
    assert bundle.status_code == 200
    shell += bundle.text
    for retired in ("AI suggest", "id=\"view-learning\"", "id=\"memoryBanner\"", "/api/agent", "/api/learning", "/api/memory", "/api/brain", "/api/intelligence", "Formula Builder", "id=\"view-formulas\"", "/api/formulas/"):
        assert retired not in shell
    for tool in ("function esc(", "Material Libraries", "id=\"btnGlSave\"", "id=\"btnHwSave\"", "id=\"btnFxWeight\"", "id=\"linkCust\""):
        assert tool in shell
    for method, path in (("GET", "/api/agent"), ("POST", "/api/agent/analyze"),
                         ("GET", "/api/learning/status"), ("GET", "/api/memory/status"),
                         ("POST", "/api/brain/reason"), ("GET", "/api/intelligence"),
                         ("GET", "/api/customers/example/memory"), ("GET", "/api/engineering/stream"),
                         ("POST", "/api/weight/learn-candidate"), ("POST", "/api/formulas/preview"),
                         ("POST", "/api/formulas/validate"), ("GET", "/api/engineering/formulas")):
        with patch("WEOS.factory.company_store.gst_for_session_token", return_value="TEST"):
            assert client.request(method, path, json={}, headers={"X-WEOS-Session": "fixture"}).status_code == 404, path
    visible_paths = client.get("/openapi.json").json()["paths"]
    for prefix in ("/api/agent", "/api/learning", "/api/brain", "/api/memory", "/api/intelligence"):
        assert not any(path.startswith(prefix) for path in visible_paths)
    assert client.get("/api/templates").status_code == 200
    assert client.get("/api/products").status_code == 200
    assert client.get("/api/glass/cart-options").status_code == 200
    assert client.get("/api/hardware/categories").status_code == 200
    assert client.post("/api/engineering/weight", json={
        "material": "aluminium_section", "params": {"lengthMm": 1000, "weightPerMeterKg": 2},
    }).json()["weightKg"] == 2
    assert client.get("/api/quote/copy-suggestions?product=29mm_sliding").json()["standardTerms"]


def test_calculations_do_not_learn_and_preserve_customer_rates():
    client = TestClient(server.app)
    line = {"product": "29mm_sliding", "width": 1200, "height": 1500, "qty": 1,
            "glass": "8mm_toughened", "sellingRate": 750}
    doc = {"projectId": "TEST-NOAI", "name": "Fixture", "customer": "Fixture", "lines": [line]}
    with patch("WEOS.learning.commercial_agent.observe_quote") as commercial, patch(
        "WEOS.learning.engineering_agent.observe_engineering"
    ) as engineering, patch("WEOS.memory.store.write_observation_as_learning") as learning, patch(
        "WEOS.factory.company_store.gst_for_session_token", return_value="TEST"
    ), patch("WEOS.factory.project_store._belongs_to_company", return_value=True), patch.object(
        server, "load_project", side_effect=lambda _id: deepcopy(doc)
    ), patch.object(server, "save_project", side_effect=lambda saved, **kw: saved), patch(
        "WEOS.factory.customer_rates.save_quote_line_rates"
    ) as saved_rates:
        result = client.post("/api/calculate", json={
            "product": "29mm_sliding", "width": 1200, "height": 1500,
            "glass": "8mm_toughened", "persist": False, "includeSvg": False,
        })
        assert result.status_code == 200, result.text
        result = client.post("/api/projects/TEST-NOAI/calculate", json={"persist": True, "optimize": False},
                             headers={"X-WEOS-Session": "fixture"})
        assert result.status_code == 200, result.text
        saved_rates.assert_called_once()
        commercial.assert_not_called()
        engineering.assert_not_called()
        learning.assert_not_called()


if __name__ == "__main__":
    test_active_shell_and_api_keep_only_deterministic_workflows()
    test_calculations_do_not_learn_and_preserve_customer_rates()
    print("PASS: deterministic V1 shell, existing calculations and library, no learning writes")
