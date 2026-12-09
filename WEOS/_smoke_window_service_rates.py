"""Quote-time rate changes are workspace-isolated and don't reprice saved lines."""
from math import isclose
from unittest.mock import patch
from fastapi.testclient import TestClient

from WEOS.api.server import app
from WEOS.factory.design_cost import compute_design_cost, compute_quote_design_costs
from WEOS.factory.project_engine import calculate_line

API = "/api/company/window-service-rates"
BASE = dict(product="35mm_gulf", width=2974, height=2090, qty=1, trackCount=3,
            glassShutters=2, glass="8mm_toughened", system="sliding")
ALPHA = {"X-WEOS-Session":"synthetic-a"}
BETA = {"X-WEOS-Session":"synthetic-b"}
RATES = {"labourPerSft":150,"installationPerSft":0}
NEW = {"labourPerSft":175,"installationPerSft":50}


def main():
    fake_db = {}
    def token_gst(token):
        return {"synthetic-a":"SYNTHETIC-A", "synthetic-b":"SYNTHETIC-B"}.get(token)
    def put(key, kind, payload):
        fake_db[key] = dict(payload)
        return True
    with patch("WEOS.factory.company_store.gst_for_session_token", side_effect=token_gst), \
         patch("WEOS.factory.company_workspace.gst_for_session_token", side_effect=token_gst), \
         patch("WEOS.factory.window_service_rates.get_json", side_effect=lambda key: fake_db.get(key)), \
         patch("WEOS.factory.window_service_rates.put_json", side_effect=put):
        client = TestClient(app, base_url="http://testserver")
        assert client.get(API).status_code == 401
        assert client.put(API, json=RATES).status_code == 401
        assert client.get(API, headers=ALPHA).json() == {"rates":None}
        assert client.put(API,headers=ALPHA,json=RATES).json() == {"rates":RATES}
        assert client.get(API,headers=BETA).json() == {"rates":None}
        assert client.put(API,headers=ALPHA,json={"labourPerSft":-1,"installationPerSft":40}).status_code == 422
        assert client.put(API,headers=ALPHA,json={"labourPerSft":True,"installationPerSft":40}).status_code == 422

        first = client.get(API,headers=ALPHA).json()["rates"]
        assert first == RATES
        old_line = dict(BASE, windowServiceRates=first)
        preview = client.post("/api/quote/live", headers=ALPHA, json=old_line)
        assert preview.status_code == 200, preview.text
        cost = preview.json()["designCost"]
        assert cost["labourPerSft"] == 150 and cost["installationPerSft"] == 0
        assert isclose(cost["labourAmount"], (2974*2090/1e6)*10.7639*150, abs_tol=.01)
        assert cost["installationAmount"] == 0
        assert client.put(API,headers=ALPHA,json=NEW).json() == {"rates":NEW}
        assert TestClient(app).get(API,headers=ALPHA).json() == {"rates":NEW}
        assert compute_design_cost(old_line)["labourAmount"] == cost["labourAmount"]
        assert compute_design_cost(BASE)["labourPerSft"] == 120
        assert calculate_line(old_line,include_preview=False)["options"]["windowServiceRates"] == RATES
        q = compute_quote_design_costs([dict(BASE, qty=2, options={"windowServiceRates":RATES})])
        assert q["totals"]["labour"] == round(2*(2974*2090/1e6)*10.7639*150,2)
        assert q["totals"]["installation"] == 0
        c40 = dict(BASE, product="40mm_casement_standard", system="casement", width=1200,height=1500,
                   casementLayout={"bands":[{"heightMm":1500,"panels":[{"role":"door","widthMm":1200}]}]},
                   windowServiceRates=NEW)
        c40_cost = compute_design_cost(c40)
        assert c40_cost["labourPerSft"] == 175 and c40_cost["installationPerSft"] == 50
        print("Workspace rates, live preview, quote totals, zero install and saved-line isolation verified.")


if __name__ == "__main__":
    main()
