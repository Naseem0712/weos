"""Synthetic receipt, registration and worker-only scan tests (no email leaves test)."""
from copy import deepcopy
from io import BytesIO
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pypdf import PdfReader

from WEOS.api import labour_portal as portal


def test_labour_receipt_portal():
    api = FastAPI()
    api.include_router(portal.router)
    a, b = "TENANT-A", "TENANT-B"
    now_stamp = "2026-12-20T00:00:00Z"
    account = {"id":"worker-a","name":"Worker One","phone":"+919876500099","email":"worker.one@example.test","updatedAt":now_stamp}
    account_b = {"id":"worker-b","name":"Worker Two","phone":"9876500098","email":"worker.two@example.test","updatedAt":now_stamp}
    project = {"projectId":"P1","quotationId":"Q1"}
    row = {"id":"pay-1","kind":"labour-payment","workerId":account["id"],"date":"2026-12-20",
           "amount":12000.0,"paymentStage":"advance","note":"Never show internal note"}
    ledger = {"projectName":"Workshop Site","currency":"INR","entries":[row]}
    doc_store, outbox = {}, []

    def receive(key, **kwargs):
        return deepcopy(doc_store.get(key))

    def write(key, kind, edit, create=False):
        if not create and key not in doc_store:
            raise FileNotFoundError(key)
        doc_store[key] = edit(deepcopy(doc_store.get(key)), None)
        return deepcopy(doc_store[key])

    def auth(request):
        company = request.headers.get("X-WEOS-Session")
        if not company:
            raise HTTPException(401, "Sign in")
        return company

    def owned(pid, request):
        if auth(request) != a or pid != "P1":
            raise HTTPException(404, "Not found")
        return a, project

    def directory(company, worker):
        if company != a:
            return None
        return deepcopy({account["id"]:account,account_b["id"]:account_b}.get(worker))

    def send(to, subject, body, **kwargs):
        outbox.append((to,body))
        return True

    workers = {"workers":[
      {"workerId":account["id"], "agreed":30000,"paid":17000,"due":13000,
       "handedOverDue":7000,"paidByStage":{"advance":12000,"running":4000,"final":1000,"legacy":0,"hidden":4271},
       "currency":"INR","projects":[
          {"quoteId":"Q1","projectName":"Workshop Site","customer":"Do not show this customer",
           "customerEmail":"never@example.test","rate":313,"agreed":24000,"paid":17000,"due":7000,"handedOverDue":7000,
           "paidByStage":{"advance":12000,"running":4000,"final":1000,"legacy":0},
           "roles":[{"id":"private-agreement","scope":"supply","pricingMode":"area-rate","area":120,"rate":200,
                     "date":"2026-12-01","handoverDate":"2026-12-20","agreed":24000,"paid":17000,"due":7000,
                     "handedOverDue":7000,"note":"Private inside role", "customerRate":9181}],
           "paymentHistory":[row,dict(row,paymentStage="running",amount=4000),dict(row,paymentStage="final",amount=1000)]},
          {"quoteId":"Q2","projectName":"Second site","agreed":6000,"paid":0,"due":6000,
           "roles":[{"scope":"installation","pricingMode":"fixed","area":3000,"rate":2000,"agreed":6000}],
           "paymentHistory":[]}]},
      {"workerId":account_b["id"],"projects":[{"projectName":"Other worker's private site"}]},
      {"workerId":None,"name":"Worker One","projects":[{"projectName":"Legacy private job"}]}
    ]}
    headers = {"X-WEOS-Session":a}
    receipt = "/api/advance-costs/labour-receipts/P1/pay-1?quoteId=Q1"
    contacts = {"phone":"98765 00099","email":"worker.one@example.test"}
    with patch.object(portal.TEMPLATE.__class__,"read_text",return_value="<html>Registered mobile and registered email</html>"), \
         patch.object(portal.durable_store,"get_json",side_effect=receive), \
         patch.object(portal.durable_store,"mutate_json",side_effect=write), \
         patch.object(portal,"_secret",return_value=b"s"*32), \
         patch.object(portal.costs,"get_labour_account",side_effect=directory,create=True), \
         patch.object(portal.costs,"quote_costs",return_value=ledger), \
         patch.object(portal.costs,"tenant_workers",return_value=workers), \
         patch("WEOS.api.server._require_owned_project",side_effect=owned), \
         patch("WEOS.factory.company_workspace.require_company_gst",side_effect=auth), \
         patch("WEOS.factory.company_mail.send_email",side_effect=send), \
         patch("WEOS.api.server._public_base_url",return_value="https://testserver"), \
         TestClient(api,base_url="https://testserver") as client:
        assert client.get(receipt).status_code == 401
        assert client.get(receipt,headers={"X-WEOS-Session":b}).status_code == 404
        assert client.get(receipt.replace("Q1","Q2"),headers=headers).status_code == 409
        pdf=client.get(receipt,headers=headers)
        pdf.raise_for_status()
        assert pdf.headers["cache-control"]=="private, no-store"
        page=PdfReader(BytesIO(pdf.content)).pages[0]
        assert "12,000.00" in page.extract_text() and "Never show" not in page.extract_text()
        url=page["/Annots"][0].get_object()["/A"]["/URI"]
        assert url.startswith("https://testserver/labour-ledger/") and "worker-a" not in url
        path=url.removeprefix("https://testserver")
        offline_link=client.get(path)
        assert offline_link.headers["referrer-policy"]=="no-referrer"
        assert "Worker One" not in offline_link.text
        assert client.get(path+"/data").status_code == 401
        failed=client.post(path+"/code",json={**contacts,"phone":"9876500001"})
        assert failed.status_code == 200 and not outbox
        wrongtoken="/labour-ledger/"+"A"*43
        assert client.post(wrongtoken+"/code",json=contacts).json()==failed.json()
        assert not outbox
        sent=client.post(path+"/code",json=contacts)
        assert sent.json()==failed.json() and len(outbox)==1 and outbox[0][0]==account["email"]
        client.post(path+"/code",json=contacts).raise_for_status()
        assert len(outbox)==1
        code=outbox[0][1].split("code is ")[1][:6]
        assert client.post(path+"/verify",json={**contacts,"email":"wrong@example.test","code":code}).status_code==403
        assert client.post(path+"/verify",json={**contacts,"code":"000000" if code!="000000" else "111111"}).status_code==403
        verified=client.post(path+"/verify",json={**contacts,"code":code})
        assert verified.status_code==200
        assert "HttpOnly" in verified.headers["set-cookie"] and "Secure" in verified.headers["set-cookie"]
        assert client.post(path+"/verify",json={**contacts,"code":code}).status_code==403
        data=client.get(path+"/data")
        assert data.status_code==200
        statement=data.json()["ledgers"][0]
        assert [p["quote"] for p in statement["projects"]]==["Q1","Q2"]
        assert statement["paidByStage"]=={"advance":12000,"running":4000,"final":1000,"legacy":0}
        assert statement["due"]==13000 and statement["handedOverDue"]==7000 and statement["handedOverCount"]==1
        first, second=statement["projects"]
        assert [p["stage"] for p in first["payments"]]==["Advance","Running payment","Final payment"]
        agreement=first["agreements"][0]
        assert (agreement["pricingMode"],agreement["area"],agreement["rate"],agreement["agreed"])==("area-rate",120,200,24000)
        assert agreement["handoverDate"]=="2026-12-20" and agreement["handedOverDue"]==7000
        assert second["agreements"][0]["pricingMode"]=="fixed" and second["agreements"][0]["rate"] is None
        assert second["handedOverCount"]==0
        for hidden in ("Other worker", "Legacy private", "Do not show", "never@example", "313", "Never show internal", "worker.one@example",
                       "private-agreement","Private inside role","9181","4271"):
            assert hidden not in data.text
        assert client.get(wrongtoken+"/data").status_code==401
        # Contact updates invalidate existing proof; a receipt can still start a new sign-in.
        account.update(email="updated@example.test",updatedAt="2026-12-21T00:00:00Z")
        assert client.get(path+"/data").status_code==401
        assert client.get(path).status_code==200
        assert client.post("/api/advance-costs/labour-ledger/revoke/worker-a",headers=headers).status_code==200
        assert portal._account_for_token(path.rsplit("/",1)[-1]) is None
        account["email"]=""
        no_qr=client.get(receipt,headers=headers)
        page=PdfReader(BytesIO(no_qr.content)).pages[0]
        assert not page.get("/Annots") and "add your mobile and email" in page.extract_text()
