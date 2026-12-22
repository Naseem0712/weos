"""WEOS full API acceptance test using isolated SQLite and mocked delivery.

Run python -m WEOS.test_counterparty_document_api; never point at production.
"""
import os
from tempfile import TemporaryDirectory


def run():
    from fastapi.testclient import TestClient
    from unittest.mock import patch
    from uuid import uuid4
    from urllib.parse import quote
    from io import BytesIO
    from pypdf import PdfReader
    from WEOS.api.server import app
    from WEOS.factory.company_store import save_company_by_gst

    A, B = "22BBBBB0000B1Z5", "22CCCCC0000C1Z5"
    sends=[]
    def send(recipient,subject,message,**kwargs):
        sends.append((recipient,subject,message,kwargs))
        return True
    def yes(response):
        assert response.is_success, (response.status_code,response.text[:1200])
        return response.json()
    def uid():return str(uuid4())

    with patch("WEOS.factory.company_mail.mail_configured",return_value=True), \
         patch("WEOS.factory.company_mail.send_email",side_effect=send), \
         patch("WEOS.api.server._queue_order_alert"), \
         TestClient(app,base_url="https://testserver") as client:
        for gst,email,name in [(A,"a@example.test","Factory A"),(B,"b@example.test","Factory B")]:
            save_company_by_gst(gst,{"gstNo":gst,"companyName":name,"email":email,"loginPin":"1234","address":"Test Workshop","currency":"INR"},create_only=True)
        def login(gst):
            return {"X-WEOS-Session":yes(client.post("/api/company/workspace/open",json={"gstNo":gst,"pin":"1234"}))["sessionToken"]}
        h1,h2=login(A),login(B)
        client.cookies.clear()
        sends.clear()
        p="/api/advance-costs"
        assert client.get(p+"/counterparties").status_code == 401
        workers=[]
        for i,n in enumerate(["Iron worker","Aluminium worker","Glass supplier"],1):
            body={"requestId":uid(),"name":n,"phone":"987650000"+str(i)}
            workers.append(yes(client.post(p+"/labour-accounts",headers=h1,json=body))["account"]["id"])
        other=yes(client.post(p+"/labour-accounts",headers=h2,json={"requestId":uid(),"name":"Other worker","phone":"9876500001"}))["account"]["id"]
        default={"iron":workers[0],"aluminium":workers[1],"glass":workers[2]}
        assert yes(client.put(p+"/counterparties",headers=h1,json=default))["defaults"] == default
        assert yes(client.get(p+"/counterparties",headers=h2))["defaults"]=={}
        assert client.put(p+"/counterparties",headers=h1,json=dict(default,iron=other)).status_code==409
        payment={"workerId":workers[0],"date":"2026-12-22","requestId":uid(),"amount":"2500","currency":"INR","mode":"cash","note":"Independent payment"}
        assert client.post(p+"/counterparties/payments",headers=h2,json=payment).status_code==409
        for _ in range(2): result=yes(client.post(p+"/counterparties/payments",headers=h1,json=payment))
        assert len(result["independentPayments"])==1
        assert result["independentTotals"][workers[0]]["INR"]==2500
        assert yes(client.get(p+"/counterparties",headers=h2))["independentPayments"]==[]

        buyer="Demo Buyer"
        doc=yes(client.post("/api/projects",headers=h1,json={"name":"Test Yard","customer":buyer,"customerMobile":"9876500009",
                 "customerEmail":"buyer@example.test","lines":[{"product":"29mm_sliding","width":1500,"height":1500,"qty":1,
                 "displayName":"Sliding Window","customerAmount":1000}]}))
        pid=doc["projectId"]
        project="/api/projects/"+pid
        qid=doc["quotationId"]
        assert yes(client.get(project+"/advance-costs",headers=h1,params={"quoteId":qid}))["totalCost"]==0
        mail_settings=p+"/document-mail-settings"
        assert yes(client.get(mail_settings,headers=h1))["enabled"] is False
        quote_mail="/api/quote/email-copy"
        body={"sourceProjectId":pid,"sourceProjectRevision":doc["updatedAt"],"includeQuoteQr":False,"deliveryMode":"auto","lines":[]}
        assert yes(client.post(quote_mail,headers=h1,json=body))["disabled"]
        assert not sends
        assert client.get(project+"/document-email-preview",headers=h2).status_code==404
        preview=yes(client.get(project+"/document-email-preview",headers=h1))
        assert preview["recipient"]=="buyer@example.test" and not sends
        assert yes(client.put(mail_settings,headers=h1,json={"enabled":True}))["enabled"]
        assert not yes(client.get(mail_settings,headers=h2))["enabled"]
        assert client.post(quote_mail,headers=h1,json=dict(body,sourceProjectRevision="stale")).status_code==409
        for _ in range(2): assert yes(client.post(quote_mail,headers=h1,json=body))["sent"]
        assert len(sends)==1 and sends[0][0]=="a@example.test",sends
        assert b"%PDF-"==sends[0][3]["attachment"][1][:5]
        party=dict(body,deliveryMode="party",confirmationEmail=preview["recipient"],reviewedRevision=preview["revision"])
        assert client.post(quote_mail,headers=h1,json=dict(party,confirmationEmail="wrong@example.test")).status_code==409
        assert client.post(quote_mail,headers=h1,json=dict(party,reviewedRevision="wrong")).status_code==409
        for _ in range(2): assert yes(client.post(quote_mail,headers=h1,json=party))["sent"]
        assert len(sends)==2 and sends[-1][0]=="buyer@example.test"
        quote_text=PdfReader(BytesIO(sends[-1][3]["attachment"][1])).pages[0].extract_text()
        assert "DEMO BUYER" in quote_text.upper() and "FACTORY A" in quote_text.upper()
        print("PASS: saved quote PDF, settings, tenant isolation, explicit review and delivery deduplication")

        yes(client.post(project+"/approve",headers=h1,json={"orderTerms":{"approvedAmount":1000,"includedGst":0}}))
        customer_path="/api/customers/"+quote(buyer)
        def advance(amount):
            r=yes(client.post(customer_path+"/advances",headers=h1,json={"amount":amount,"paymentMode":"cash","paidAt":"2026-12-22",
                   "projectId":pid,"quoteId":qid,"quoteVersion":1,"approveQuote":False}))
            return r["id"]
        first=advance(400)
        first_path=customer_path+"/advances/"+str(first)+"/slip-email"
        preview1=yes(client.get(first_path,headers=h1))
        assert "Final" not in preview1["subject"]
        assert "Thank you for your payment" in preview1["message"]
        assert yes(client.post(first_path,headers=h1,json={"deliveryMode":"auto"}))["sent"]
        assert sends[-1][0]=="a@example.test"
        data=PdfReader(BytesIO(sends[-1][3]["attachment"][1])).pages[0].extract_text()
        assert "600.00" in data and "1,000.00" in data,data
        second=advance(600)
        second_path=customer_path+"/advances/"+str(second)+"/slip-email"
        preview2=yes(client.get(second_path,headers=h1))
        assert "Final payment" in preview2["subject"],preview2
        assert "completing your payment" in preview2["message"]
        assert yes(client.post(second_path,headers=h1,json={"deliveryMode":"auto"}))["sent"]
        count=len(sends)
        assert client.post(second_path,headers=h2,json={"deliveryMode":"auto"}).json().get("disabled")
        assert client.post(second_path,headers=h1,json={"deliveryMode":"party","confirmationEmail":"buyer@example.test","reviewedRevision":"stale"}).status_code==409
        confirmed={"deliveryMode":"party","confirmationEmail":preview2["recipient"],"reviewedRevision":preview2["revision"]}
        for _ in range(2): assert yes(client.post(second_path,headers=h1,json=confirmed))["sent"]
        assert len(sends)==count+1 and sends[-1][0]=="buyer@example.test"
        assert "Final payment" in sends[-1][1]
        data=PdfReader(BytesIO(sends[-1][3]["attachment"][1])).pages[0].extract_text()
        assert "0.00" in data and "1,000.00" in data,data
        print("PASS: partial and final receipt PDF/draft, approved-order balance and duplicate delivery")

if __name__=="__main__":
    for key in ("DATABASE_URL","WEOS_DATABASE_URL","POSTGRES_URL"):
        os.environ.pop(key,None)
    with TemporaryDirectory(prefix="weos-counterparty-mail-api-") as root:
        os.environ["WEOS_DATA_DIR"]=root
        run()
