"""In-memory journal with actual router workspace and quote checks."""
from copy import deepcopy
from unittest.mock import patch
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from WEOS.api.advance_costs import router
from WEOS.factory import advance_costs as cost

G1, G2 = "22BBBBB0000B1Z5", "22CCCCC0000C1Z5"


def job(pid, company, number, approved=True):
    return {"projectId":pid,"name":pid,"customer":"Fixture Buyer", "companyGst":company,
            "quotationId":number,"currency":"INR","status":"approved" if approved else "draft",
            "orderTerms":{"approvedAmount":118000,"includedGst":18000}}


def test_advance_cost_workflow():
    jobs = {"A":job("A",G1,"Q-A"),"B":job("B",G1,"Q-B",False),"C":job("C",G2,"Q-C")}
    fake_db = {}
    def auth(request, gst=None):
        token = request.headers.get("X-WEOS-Session")
        if token not in {G1,G2}:
            raise HTTPException(401, "Sign in")
        return token
    def mutate(key, kind, edit, create=False):
        result = edit(deepcopy(fake_db.get(key)), None)
        fake_db[key] = deepcopy(result)
        return result
    def get(key, *, strict=False):
        assert strict
        return deepcopy(fake_db.get(key))
    def adjustments(pid):
        return [{"amount":1180,"gstAmount":180,"quoteId":"Q-A"}] if pid == "A" else []
    app = FastAPI()
    app.include_router(router)
    owner = {"X-WEOS-Session":G1}
    other = {"X-WEOS-Session":G2}
    path = "/api/projects/A/advance-costs"
    opts = {"quoteId":"Q-A"}
    def entry(kind, **kw):
        return dict(quoteId="Q-A", requestId=str(uuid4()), date="2026-12-20", kind=kind, currency="INR", **kw)
    with TestClient(app) as client, patch("WEOS.api.server.load_project", side_effect=lambda pid:deepcopy(jobs[pid])), \
         patch("WEOS.factory.company_workspace.require_company_gst", side_effect=auth), \
         patch("WEOS.factory.order_account.additions", side_effect=adjustments), \
         patch.object(cost.durable_store,"mutate_json",side_effect=mutate), \
         patch.object(cost.durable_store,"get_json",side_effect=get), \
         patch.object(cost,"tenant_workers",side_effect=lambda c:cost.summarize_workers(c,fake_db.values())):
        assert client.get(path,params=opts).status_code == 401
        assert client.get(path,params=opts,headers=other).status_code == 404
        assert client.get(path,params={"quoteId":"Q-C"},headers=owner).status_code == 409
        assert client.post(path,headers=other,json=entry("expense",name="Glass",category="glass",amount=200)).status_code == 404
        assert client.post(path,headers=owner,json=entry("expense",name="Glass",category="glass",amount=0)).status_code == 400
        assert client.post(path,headers=owner,json=entry("expense",name="Glass",category="glass",amount=True)).status_code == 422
        before = client.get(path,params=opts,headers=owner).json()
        assert (before["baseRevenue"],before["customerAdjustments"],before["revenue"]) == (100000,1000,101000)
        payload = entry("expense",name="Parts",items=[{"name":"Aluminium","category":"profiles","amount":"20000.10"},
                                                    {"name":"Glass","category":"glass","amount":"15000.20"}])
        first = client.post(path,headers=owner,json=payload)
        assert first.is_success, first.text
        assert client.post(path,headers=owner,json=payload).json()["expenses"] == 35000.30
        assert client.post(path,headers=owner,json=dict(payload,name="Edited later")).status_code == 409

        def post(kind, **kw):
            r = client.post(path,headers=owner,json=entry(kind,**kw))
            assert r.is_success,r.text
            return r.json()
        post("overhead",name="Workshop allocation",amount=1000)
        post("extra-income",name="Independent fitting fee",amount=500)
        post("revenue-deduction",name="Internal commission",amount=100)
        post("labour-deal",name="Fabricate frames",worker="Worker One",scope="supply",installer="Worker Two",
             area="100",rate="100")
        report = post("labour-payment",worker="Worker  One",amount=4000)
        assert (report["labourCommitted"],report["labourPaid"],report["totalCost"]) == (10000,4000,46000.30)
        assert (report["revenue"],report["profit"],report["margin"]) == (101400,55399.70,54.63)
        deal_id = next(e["id"] for e in report["entries"] if e["kind"]=="labour-deal")
        post("labour-deal",name="Install frames",worker="Worker One",scope="installation",amount=5000)
        assert client.post(path,headers=owner,json=entry("labour-payment",worker="Worker One",amount=100)).status_code == 409
        report = post("labour-payment",worker="Worker One",dealId=deal_id,amount=7000)
        assert report["labourCost"] == 16000 and report["workers"][0]["overpaid"] == 1000
        assert report["workers"][0]["roles"][1]["scope"] == "installation"
        assert all("_request" not in e for e in report["entries"])

        path_b = "/api/projects/B/advance-costs"
        draft = client.post(path_b,headers=owner,json=dict(entry("labour-deal",worker="worker one",scope="both",amount=2500),quoteId="Q-B"))
        assert draft.is_success,draft.text
        assert draft.json()["profit"] is None and draft.json()["totalCost"] == 2500
        block = client.post(path_b,headers=owner,json=dict(entry("extra-income",name="Fee",amount=300),quoteId="Q-B"))
        assert block.status_code == 409
        all_workers = client.get("/api/advance-costs/workers",headers=owner).json()["workers"]
        assert len(all_workers) == 1
        assert [all_workers[0][c] for c in ("agreed","paid","balance")] == [17500,11000,6500]
        assert [p["quoteId"] for p in all_workers[0]["projects"]] == ["Q-A","Q-B"]
        assert client.get("/api/advance-costs/workers",headers=other).json() == {"workers":[]}
        with patch.object(cost.durable_store,"get_json",side_effect=ConnectionError):
            assert client.get(path,params=opts,headers=owner).status_code == 503
        jobs["A"]["orderTerms"].pop("includedGst")
        pending = client.get(path,params=opts,headers=owner).json()
        assert pending["profit"] is None and "review" in pending["revenueUnavailableReason"]
        jobs["A"]["currency"] = "USD"
        assert client.get(path,params=opts,headers=owner).status_code == 409


if __name__ == "__main__":
    test_advance_cost_workflow()
    print("PASS: private Advance route, quote binding, ex-GST revenue, worker deals/payments, idempotency and outages.")
