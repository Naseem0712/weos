"""Isolated integration regression: corrected approved identity preserves money and receipt IDs."""
from io import BytesIO
import os
import tempfile
from uuid import uuid4
from fastapi.testclient import TestClient
from pypdf import PdfReader
os.environ["WEOS_DATA_DIR"] = tempfile.mkdtemp(prefix="weos_identity_smoke_")
for k in ("DATABASE_URL", "WEOS_DATABASE_URL", "POSTGRES_URL"):
    os.environ.pop(k, None)
from WEOS.api.server import app
from WEOS.factory.company_workspace import open_workspace
from WEOS.factory.project_store import empty_project, load_project, save_project

def main():
    client = TestClient(app)
    gst = "22BBBBB0000B1Z5"
    other = "23CCCCC0000C1Z4"
    def headers(g):
        w = open_workspace(g, profile={"companyName": "Test Factory"}, pin="1234", create=True)
        return {"X-WEOS-Session": w["sessionToken"], "X-WEOS-GST": g}
    h, foreign = headers(gst), headers(other)
    doc = empty_project(name="Order smoke", customer="Old Party")
    doc.update(companyGst=gst, customerMobile="9123456789", quotationId="ORDER/001/A1", status="draft")
    doc["lines"] = [{"product":"29mm_sliding","width":1200,"height":1500,"qty":1,
                     "locationName":"Living room","sellingRate":1000,"saleUnit":"sqft"}]
    doc=save_project(doc); pid=doc["projectId"]; project=f"/api/projects/{pid}"
    r=client.post(project+"/approve",headers=h,json={"orderTerms":{"approvedAmount":9500,
        "includedGst":500,"percentages":[50,40,10],"deliveryDays":[30,45],"installationDays":[5,10]}})
    assert r.status_code==200,r.text
    r=client.post("/api/customers/Old%20Party/advances",headers=h,json={"amount":4750,
        "paymentMode":"upi","date":"2026-11-28","projectId":pid,"quoteId":doc["quotationId"],"approveQuote":False})
    assert r.status_code==200,r.text
    r=client.post(project+"/order-additions",headers=h,json={"requestId":str(uuid4()),
        "productType":"Extra window","size":"900 × 1200 mm","qty":2,"rate":800,"date":"2026-11-29"})
    assert r.status_code==200,r.text
    before=r.json()
    old=load_project(pid)
    body={"expectedRevision":old["updatedAt"],"expectedCustomer":"Old Party",
          "expectedQuoteId":doc["quotationId"],"customer":"Correct Party","name":"Order smoke",
          "architectContact":"Contact Name","reason":"Correct spelling and bill-to name","confirm":"CORRECT BILL-TO"}
    url=project+"/correct-approved-identity"
    def post(b,headers=h): return client.post(url,headers=headers,json=b)
    assert post(body,foreign).status_code==404
    assert post(body,{}).status_code!=200
    assert post({**body,"expectedRevision":"stale"}).status_code==409
    assert post({**body,"confirm":"wrong"}).status_code==403
    assert load_project(pid)==old
    # Inject an ambiguous legacy payment linked to the project but not this quote;
    # the first valid payment may have been rewritten inside the transaction.
    # Correction must roll back everything, even that first payment.
    from WEOS.db.engine import session_scope
    from WEOS.db.models import CustomerAdvance
    from WEOS.factory.ledger_store import customer_key
    from sqlalchemy import select
    with session_scope() as tx:
        bad=CustomerAdvance(customer_key=customer_key("Old Party"),customer_name="Old Party",
            amount=1,project_id=pid,quote_id="AMBIGUOUS",company_gst=gst,payment_mode="cash")
        tx.add(bad)
        tx.flush()
        badid=bad.id
    assert post(body).status_code==409
    with session_scope() as tx:
        good=tx.get(CustomerAdvance,before["payments"][0]["id"])
        assert good.customer_key==customer_key("Old Party")
        tx.delete(tx.get(CustomerAdvance,badid))
    assert load_project(pid)==old
    r=post(body)
    assert r.status_code==200,r.text
    after=load_project(pid)
    assert after["customer"]=="Correct Party" and after["architectContact"]=="Contact Name"
    assert after["projectId"]==pid and after["shareToken"]==doc["shareToken"]
    for k in ("approval","orderTerms","quotationId","lines","status","version"):
        assert after.get(k)==old.get(k),(k,after.get(k),old.get(k))
    assert after["identityCorrections"][-1]["previous"]["customer"]=="Old Party"
    a=client.get(project+"/order-account",headers=h).json()
    assert (a["total"],a["paid"],a["balance"])==(11100,4750,6350),a
    assert a["additions"]==before["additions"]
    assert a["payments"][0]["id"]==before["payments"][0]["id"]
    oldledger=client.get("/api/customers/Old%20Party/ledger",headers=h).json()
    newledger=client.get("/api/customers/Correct%20Party/ledger",headers=h).json()
    assert oldledger["totals"]["totalGrand"]==0, oldledger
    assert newledger["totals"]["totalGrand"]==11100, newledger
    pdf=client.get(project+"/customer-pdf",headers=h)
    assert pdf.status_code==200,pdf.text[:100]
    txt=" ".join(p.extract_text() for p in PdfReader(BytesIO(pdf.content)).pages)
    assert "CORRECT PARTY" in txt.upper() and "OLD PARTY" not in txt.upper() and "Contact Name" in txt,txt[:1200]
    rid=a["payments"][0]["id"]
    newslip=client.get(f"/api/customers/Correct%20Party/advances/{rid}/slip.pdf",headers=h)
    assert newslip.status_code==200
    stxt=" ".join(p.extract_text() for p in PdfReader(BytesIO(newslip.content)).pages)
    assert "CORRECT PARTY" in stxt.upper() and "OLD PARTY" not in stxt.upper(),stxt
    assert client.get(f"/api/customers/Old%20Party/advances/{rid}/slip.pdf",headers=h).status_code != 200
    assert client.get(f"/api/customers/Correct%20Party/advances/{rid}/slip.pdf",headers=foreign).status_code != 200
    print("OK approved project identity, financial history, payment IDs, scoped ledger, PDF, stale and cross-tenant rejects")
if __name__=="__main__": main()
