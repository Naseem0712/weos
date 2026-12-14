"""Isolated HTTP flow: no messages sent outside a mocked mail transport."""
import os
import re
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4


def run():
    from fastapi.testclient import TestClient
    from WEOS.api.server import app

    origin = "https://weos.example.test"
    buyer, vendor, recipient = (TestClient(app,base_url=origin) for _ in range(3))
    deliveries = []
    def delivery(address, subject, message, **opts):
        deliveries.append((address,subject,message,opts["purpose"]))
        return True
    with patch.dict(os.environ,{"WEOS_PUBLIC_BASE_URL":origin}), \
         patch("WEOS.factory.company_mail.mail_configured",return_value=True), \
         patch("WEOS.factory.company_mail.send_email",side_effect=delivery):
        session=vendor.post("/api/company/workspace/open",json={"gstNo":"22BBBBB0000B1Z5",
            "create":True,"pin":"8671","companyName":"Alerts Fixture"})
        assert session.is_success,session.text
        vendor.headers["X-WEOS-Session"]=session.json()["sessionToken"]
        quote=vendor.post("/api/projects",json={"name":"Synthetic order","customer":"Demo buyer",
            "customerMobile":"9876500020","customerEmail":"buyer@example.test",
            "lines":[{"product":"29mm_sliding","width":1500,"height":1200,"qty":1,"manualRate":850}]})
        assert quote.is_success,quote.text
        doc=quote.json()
        pid=doc["projectId"]; ref=doc["shareToken"]; number=doc["quotationId"]
        public="/api/public/quote/"+ref
        endpoint=public+"/order-alerts"; options={"enabled":True,"last6":"500020","role":"architect",
                    "name":"Demo contact","mobile":"9876500021","email":"architect@example.test"}
        same={"Origin":origin}
        assert buyer.post(endpoint,json=options,headers=same).status_code==403
        assert buyer.post(public+"/session-code",json={"verifyLast6":"500020"}).is_success
        otp=re.search(r"code is ([0-9]{6})",deliveries[-1][2]).group(1)
        assert buyer.post(public+"/customer-session",json={"verifyLast6":"500020","otp":otp}).is_success
        assert 'id="orderEmailAlerts"' in buyer.get("/q/"+ref).text
        assert buyer.get(endpoint).json()["enabled"] is False
        # Old non-subscribed event: no email.
        path=f"/api/projects/{pid}"
        assert vendor.post(path+"/approve",json={"orderTerms":{"approvedAmount":11800,"includedGst":1800}}).is_success
        assert len(deliveries)==1
        assert buyer.post(endpoint,json={**options,"last6":"000000"},headers=same).status_code==403
        assert buyer.post(endpoint,json=options,headers={"Origin":"https://wrong.test","Sec-Fetch-Site":"cross-site"}).status_code==403
        settings=buyer.post(endpoint,json=options,headers=same)
        assert settings.is_success,settings.text
        assert settings.json()["contact"]["confirmed"] is False
        invite=deliveries[-1]
        assert invite[0]=="architect@example.test" and invite[3]=="order-alert-contact-confirm"
        invite_path=re.search(r"/order-alerts/contact/confirm/[a-f0-9]{64}",invite[2]).group()
        assert recipient.get(invite_path).is_success  # GET/scanners do not accept.
        assert not buyer.get(endpoint).json()["contact"]["confirmed"]
        item={"kind":"charge","reason":"Special extra work","amount":"300","quoteId":number,"requestId":str(uuid4())}
        assert vendor.post(path+"/order-adjustments",json=item).is_success
        assert deliveries[-1][0]=="buyer@example.test"
        assert sum(d[3]=="order-alert-event" for d in deliveries)==1
        assert recipient.post(invite_path,headers=same).is_success
        assert recipient.post(invite_path,headers=same).status_code==409
        assert buyer.get(endpoint).json()["contact"]["confirmed"]
        item["requestId"] = str(uuid4())
        assert vendor.post(path+"/order-adjustments",json=item).is_success
        assert vendor.post(path+"/order-adjustments",json=item).is_success
        assert [d[0] for d in deliveries if d[3]=="order-alert-event"]==["buyer@example.test","buyer@example.test","architect@example.test"]
        contact=deliveries[-1]
        assert number not in contact[2] and ref not in contact[2] and "300" not in contact[2]
        assert recipient.get(endpoint).status_code==403
        remove_path=re.search(r"/order-alerts/contact/remove/[a-f0-9]{64}",contact[2]).group()
        assert recipient.post(remove_path,headers=same).is_success
        assert buyer.get(endpoint).json()["contact"]=={}
        assert buyer.post(endpoint,json={"enabled":False,"last6":"500020"},headers=same).is_success
        assert vendor.post(path+"/order-adjustments",json={**item,"requestId":str(uuid4())}).is_success
        assert deliveries[-1]==contact and len(deliveries)==5
    print("PASS: last six with existing OTP session, opt-in, second-email consent, two recipients, one send on retry, unsubscribe and tenant-bound quote access.")


if __name__=="__main__":
    with TemporaryDirectory(prefix="cutlist-customer-alerts-") as data:
        for var in ("DATABASE_URL","WEOS_DATABASE_URL","POSTGRES_URL"):
            os.environ.pop(var,None)
        os.environ["WEOS_DATA_DIR"]=data
        run()
