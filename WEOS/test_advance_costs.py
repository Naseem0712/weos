"""In-memory journal with actual router workspace and quote checks."""
from copy import deepcopy
from datetime import date, timedelta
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
    jobs["A"]["lines"] = [{"productType":"windows", "width":3048, "height":1524, "qty":2}]
    jobs["B"]["lines"] = [{"productType":"staircase_railing", "options":{"railingQuote":{"lengthRft":100}}}]
    actual_handover = (date.today() - timedelta(days=2)).isoformat()
    corrected_handover = (date.today() - timedelta(days=1)).isoformat()
    future_handover = (date.today() + timedelta(days=2)).isoformat()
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
        directory = "/api/advance-costs/labour-accounts"
        assert client.get(directory).status_code == 401
        one = {"name":"Worker One","phone":"+91 9876500001","note":"Workshop","requestId":str(uuid4())}
        created = client.post(directory,headers=owner,json=one)
        assert created.is_success,created.text
        worker_id = created.json()["account"]["id"]
        assert client.post(directory,headers=owner,json=one).json()["account"]["id"] == worker_id
        assert client.post(directory,headers=owner,json=dict(one,note="Other notes")).status_code == 409
        assert client.post(directory,headers=owner,json=dict(one,phone="9876500001",requestId=str(uuid4()))).status_code == 409
        distinct = client.post(directory,headers=owner,json=dict(one,phone="9876500002",requestId=str(uuid4())))
        assert distinct.is_success,distinct.text
        worker_two = distinct.json()["account"]["id"]
        assert worker_two != worker_id
        foreign = client.post(directory,headers=other,json=dict(one,requestId=str(uuid4()))).json()["account"]["id"]
        assert all(a["id"] != foreign for a in client.get(directory,headers=owner).json()["accounts"])
        assert len(client.get(directory,headers=owner).json()["accounts"]) == 2
        contact_path = directory + "/" + worker_id
        assert client.put(contact_path,headers=other,json={"email":"remote@example.test"}).status_code == 404
        assert client.put(contact_path,headers=owner,json={"email":"bad@\nexample.test"}).status_code == 400
        contact = client.put(contact_path,headers=owner,json={"email":"WORKER+ONE@example.test"}).json()["account"]
        assert contact["email"] == "worker+one@example.test" and contact["id"] == worker_id
        assert cost.get_labour_account(G1,worker_id)["email"] == "worker+one@example.test"
        assert cost.get_labour_account(G2,worker_id) is None
        retry = client.post(directory,headers=owner,json=one)
        assert retry.is_success and retry.json()["account"]["email"] == "worker+one@example.test"
        assert client.put(directory+"/"+worker_two,headers=owner,json={"email":"worker+one@example.test"}).status_code == 409
        assert client.post(path,headers=owner,json=entry("labour-deal",worker="Worker One",scope="both",amount=100)).status_code == 400
        assert client.post(path,headers=owner,json=entry("labour-deal",workerId=foreign,scope="both",amount=100)).status_code == 409
        before = client.get(path,params=opts,headers=owner).json()
        assert (before["baseRevenue"],before["customerAdjustments"],before["revenue"]) == (100000,1000,101000)
        assert before["quoteArea"] == 100
        assert client.get("/api/projects/B/advance-costs",params={"quoteId":"Q-B"},headers=owner).json()["quoteArea"] is None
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
        deal = post("labour-deal",name="Fabricate frames",workerId=worker_id,scope="supply",installer="Worker Two",
                    area="100",rate="100")
        deal_id = deal["entries"][0]["id"]
        report = post("labour-payment",dealId=deal_id,paymentStage="advance",amount=4000)
        assert (report["labourCommitted"],report["labourPaid"],report["totalCost"]) == (10000,4000,46000.30)
        assert (report["revenue"],report["profit"],report["margin"]) == (101400,55399.70,54.63)
        post("labour-deal",name="Install frames",workerId=worker_id,scope="installation",amount=5000)
        assert client.post(path,headers=owner,json=entry("labour-payment",workerId=worker_id,paymentStage="running",amount=100)).status_code == 400
        assert client.post(path,headers=owner,json=entry("labour-payment",dealId=deal_id,amount=100)).status_code == 400
        assert client.post(path,headers=owner,json=entry("labour-payment",dealId=deal_id,workerId=worker_two,paymentStage="running",amount=100)).status_code == 409
        interim = post("labour-payment",dealId=deal_id,paymentStage="final",amount=2000)
        role = interim["workers"][0]["roles"][0]
        assert (role["due"], role["pricingMode"], role["area"], role["rate"]) == (4000,"area-rate",100,100)
        assert role["handoverDate"] is None and role["handedOverDue"] == 0
        assert interim["workers"][0]["roles"][1]["pricingMode"] == "fixed"
        assert interim["workers"][0]["roles"][1]["area"] is None
        future = dict(entry("labour-handover",dealId=deal_id),date=future_handover)
        assert client.post(path,headers=owner,json=future).status_code == 400
        body = dict(entry("labour-handover",dealId=deal_id),date=actual_handover)
        assert client.post(path,headers=owner,json=dict(body,workerId=worker_two)).status_code == 409
        event = client.post(path,headers=owner,json=body)
        assert event.is_success,event.text
        assert event.json()["handedOverDue"] == 4000
        assert event.json()["workers"][0]["roles"][0]["handoverDate"] == actual_handover
        first_count = len(event.json()["entries"])
        assert len(client.post(path,headers=owner,json=body).json()["entries"]) == first_count
        assert client.post(path,headers=owner,json=dict(body,date=corrected_handover)).status_code == 409
        amended = client.post(path,headers=owner,json=dict(body,requestId=str(uuid4()),date=corrected_handover))
        assert amended.json()["workers"][0]["roles"][0]["handoverDate"] == corrected_handover
        assert any("amount" not in e for e in amended.json()["entries"] if e["kind"] == "labour-handover")
        report = post("labour-payment",workerId=worker_id,dealId=deal_id,paymentStage="running",amount=5000)
        assert report["handedOverDue"] == 0
        assert (report["totalAdvance"],report["totalRunning"],report["totalFinal"]) == (4000,5000,2000)
        other_role = report["workers"][0]["roles"][1]["id"]
        second_end = client.post(path,headers=owner,json=dict(entry("labour-handover",dealId=other_role),date=actual_handover))
        assert second_end.is_success,second_end.text
        assert second_end.json()["handedOverDue"] == 5000
        assert report["labourCost"] == 16000 and report["workers"][0]["overpaid"] == 1000
        assert report["workers"][0]["paidByStage"] == {"advance":4000,"running":5000,"final":2000,"legacy":0}
        assert len(report["workers"][0]["roles"][0]["payments"]) == 3
        assert report["workers"][0]["roles"][1]["scope"] == "installation"
        assert all("_request" not in e for e in report["entries"])

        path_b = "/api/projects/B/advance-costs"
        draft = client.post(path_b,headers=owner,json=dict(entry("labour-deal",workerId=worker_id,scope="both",amount=2500),quoteId="Q-B"))
        assert draft.is_success,draft.text
        assert draft.json()["profit"] is None and draft.json()["totalCost"] == 2500
        block = client.post(path_b,headers=owner,json=dict(entry("extra-income",name="Fee",amount=300),quoteId="Q-B"))
        assert block.status_code == 409
        all_workers = client.get("/api/advance-costs/workers",headers=owner).json()["workers"]
        assert len(all_workers) == 1 and all_workers[0]["workerId"] == worker_id
        assert [all_workers[0][c] for c in ("agreed","paid","balance")] == [17500,11000,6500]
        assert [p["quoteId"] for p in all_workers[0]["projects"]] == ["Q-A","Q-B"]
        assert (all_workers[0]["totalAdvance"],all_workers[0]["totalRunning"],all_workers[0]["totalFinal"]) == (4000,5000,2000)
        assert all_workers[0]["handedOverDue"] == 5000
        assert [p["handedOverDue"] for p in all_workers[0]["projects"]] == [5000,0]
        cross = dict(entry("labour-handover",dealId=other_role),quoteId="Q-B",date=actual_handover)
        assert client.post(path_b,headers=owner,json=cross).status_code == 409
        assert client.get("/api/advance-costs/workers",headers=other).json() == {"workers":[]}
        with patch.object(cost.durable_store,"get_json",side_effect=ConnectionError):
            assert client.get(path,params=opts,headers=owner).status_code == 503
        # Simulate historical rows already in production. Same-name legacy
        # records remain distinct from each other and newer stable accounts.
        old_agreement_id = str(uuid4())
        old_payment_id = str(uuid4())
        journal_a = fake_db[cost._key(G1, jobs["A"], "Q-A")]
        journal_a["entries"].extend([
            {"id":old_agreement_id,"date":"2026-12-01","kind":"labour-deal","worker":"Worker One","name":"Old fabrication",
             "amount":1000,"scope":"supply"},
            {"id":old_payment_id,"date":"2026-12-02","kind":"labour-payment","worker":"Worker One","name":"Old payment",
             "amount":200,"dealId":old_agreement_id},
        ])
        fake_db[cost._key(G1,jobs["B"],"Q-B")]["entries"].append(
            {"id":str(uuid4()),"date":"2026-12-01","kind":"labour-deal","worker":"Worker One","name":"Other historical worker",
             "amount":2000,"scope":"supply"})
        assert client.post(path,headers=owner,json=entry("labour-payment",dealId=old_agreement_id,
            workerId=worker_id,paymentStage="final",amount=300)).status_code == 409
        legacy_report = post("labour-payment",dealId=old_agreement_id,paymentStage="final",amount=300)
        legacy = next(w for w in legacy_report["workers"] if w["legacy"])
        assert legacy["workerId"] is None
        assert legacy["roles"][0]["due"] == 500
        assert legacy["paidByStage"] == {"advance":0,"running":0,"final":300,"legacy":200}
        assert any(p["paymentStage"] is None for p in legacy["roles"][0]["payments"])
        worker_summary = client.get("/api/advance-costs/workers",headers=owner).json()["workers"]
        assert len(worker_summary) == 3 and sum(w["legacy"] for w in worker_summary) == 2
        assert next(w for w in worker_summary if w["workerId"] == worker_id)["paid"] == 11000
        jobs["A"]["orderTerms"].pop("includedGst")
        pending = client.get(path,params=opts,headers=owner).json()
        assert pending["profit"] is None and "review" in pending["revenueUnavailableReason"]
        jobs["A"]["currency"] = "USD"
        assert client.get(path,params=opts,headers=owner).status_code == 409


if __name__ == "__main__":
    test_advance_cost_workflow()
    print("PASS: private cost and labour accounts, contact records, stable quote assignment, staged payments, handover balances, reliable quote area and legacy isolation.")
