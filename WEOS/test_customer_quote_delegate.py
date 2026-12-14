"""Dummy HTTP fixtures only. The mail transport is entirely mocked."""
import os
import re
from tempfile import TemporaryDirectory
from unittest.mock import patch


def run():
    from fastapi.testclient import TestClient
    from WEOS.api.server import app

    origin="https://demo.example.test"
    vendor, customer, contact, stranger=(TestClient(app,base_url=origin) for _ in range(4))
    same={"Origin":origin}
    deliveries=[]
    def deliver(address, subject, body, **kwargs):
        deliveries.append((address,subject,body,kwargs["purpose"]))
        return True
    with patch("WEOS.factory.company_mail.send_email",side_effect=deliver), \
         patch.dict(os.environ,{"WEOS_PUBLIC_BASE_URL":origin}):
        login=vendor.post("/api/company/workspace/open",json={"gstNo":"22BBBBB0000B1Z5",
              "create":True,"pin":"8671","companyName":"Delegate fixture"})
        assert login.is_success,login.text
        vendor.headers["X-WEOS-Session"]=login.json()["sessionToken"]
        for index in range(3):
            r=vendor.post("/api/projects",json={"name":f"Dummy dual approval {index}",
                "customer":"Test buyer","customerMobile":"9876500020","customerEmail":"buyer@example.test",
                "lines":[{"product":"29mm_sliding","width":1500,"height":1200,"qty":1,"sellingRate":850,"saleUnit":"opening"}]})
            assert r.is_success,r.text
            doc=r.json();ref=doc["shareToken"];pid=doc["projectId"]
            path=f"/api/projects/{pid}"; qr="/q/"+ref; api="/api/public/quote/"+ref
            def post(c,suffix,data): return c.post(api+suffix,headers=same,json=data)
            assert post(customer,"/session-code",{"verifyLast6":"500020"}).is_success
            pin=re.search(r"code is ([0-9]{6})",deliveries[-1][2]).group(1)
            assert post(customer,"/customer-session",{"verifyLast6":"500020","otp":pin}).is_success
            settings={"last6":"500020","enabled":True,"role":"architect","name":"Test delegate",
                      "mobile":"9876500021","email":"architect@example.test","access":True}
            assert post(customer,"/order-alerts",settings).is_success
            confirm_url=re.search(r"/order-alerts/contact/confirm/[a-f0-9]{64}",deliveries[-1][2]).group()
            assert stranger.post(confirm_url,headers=same).is_success
            assert post(contact,"/delegate-code",{"verifyLast6":"500020"}).status_code==403
            state=post(contact,"/delegate-code",{"verifyLast6":"500021"})
            assert state.is_success,state.text
            pin=re.search(r"code is ([0-9]{6})",deliveries[-1][2]).group(1)
            assert post(contact,"/delegate-session",{"verifyLast6":"500021","otp":pin}).is_success
            assert "Authorized contact" in contact.get(qr+"/delegate").text
            assert "Approve quote" not in contact.get(qr+"/delegate").text
            assert "application/pdf" in contact.get(qr+"?format=pdf").headers["content-type"]
            assert "application/pdf" not in stranger.get(qr+"?format=pdf").headers["content-type"]
            assert post(contact,"/approve",{}).status_code==403
            assert post(contact,"/order-alerts",settings).status_code==403
            body={"action":"request","decision":"reject" if index==2 else "approve","actor":"delegate"}
            start=post(contact,"/delegate-decision",body)
            assert start.is_success,start.text
            detail=start.json();request_id=detail["requestId"]
            mails=[d for d in deliveries if d[3]=="delegate-quote-decision-otp"][-2:]
            assert [m[0] for m in mails]==["buyer@example.test","architect@example.test"]
            assert all("Test delegate" in m[2] and "Balance after this decision" in m[2] for m in mails)
            pin_customer,pin_contact=(re.search(r"\n([0-9]{6})\n",m[2]).group(1) for m in mails)
            assert pin_customer!=pin_contact
            base={"action":"confirm","requestId":request_id}
            assert post(contact,"/delegate-decision",{**base,"actor":"customer","otp":pin_customer}).status_code==403
            assert post(customer,"/approve",{}).status_code==409
            assert post(contact,"/delegate-decision",{**base,"actor":"delegate","otp":pin_customer}).status_code==409
            applied=post(contact,"/delegate-decision",{**base,"actor":"delegate","otp":pin_contact})
            assert applied.is_success and applied.json()["state"]=="pending",applied.text
            assert not vendor.get(path+"/order-account").json()["approved"]
            if index==1:
                payment=vendor.post(path+"/master-advances",json={"amount":50,"paymentMode":"upi","quoteId":"cart:"+pid})
                assert payment.is_success,payment.text
            joint=post(customer,"/delegate-decision",{**base,"actor":"customer","otp":pin_customer})
            if index==1:
                assert joint.status_code==409 and "payment" in joint.text,joint.text
                assert not vendor.get(path+"/order-account").json()["approved"]
                assert post(customer,"/order-alerts",{**settings,"access":False}).is_success
                assert "application/pdf" not in contact.get(qr+"?format=pdf").headers["content-type"]
            elif index==2:
                assert joint.is_success and joint.json()["state"]=="applied",joint.text
                assert vendor.get(path).json()["status"]=="rejected"
                assert not vendor.get(path+"/order-account").json()["approved"]
            else:
                assert joint.is_success and joint.json()["state"]=="applied",joint.text
                account=vendor.get(path+"/order-account").json()
                assert account["approved"]
                assert account["total"]==float(detail["details"]["amount"])
                assert post(customer,"/delegate-decision",{**base,"actor":"customer","otp":pin_customer}).status_code==409
    print("PASS: explicit grant, no role-only approval, separate OTPs, exact amounts, changed payment invalidates, revoked access and no live email.")


if __name__=="__main__":
    with TemporaryDirectory(prefix="cutlist-delegate-approval-") as path:
        for var in ("DATABASE_URL","WEOS_DATABASE_URL","POSTGRES_URL"):
            os.environ.pop(var,None)
        os.environ["WEOS_DATA_DIR"]=path
        run()
