"""Real HTTP routes with dummy tenants, mocked OTP mail and mock push."""
from io import BytesIO
from datetime import datetime, timezone, timedelta
import json
import os
import re
from tempfile import TemporaryDirectory
from unittest.mock import patch


def run():
    from fastapi.testclient import TestClient
    from WEOS.api.server import app
    from WEOS.factory.platform_vendor_activity import record, summaries
    from WEOS.factory.proposal_notifications import _key

    mail_log, push_log = [], []
    def mail(req, **_):
        mail_log.append(json.loads(req.data))
        return BytesIO(b'{"id":"dummy-mail"}')
    owner_gst = "36AAAAA0000A1Z5"
    other_gst = "36BBBBB0000B1Z5"
    # Canonical link URL differs from the host serving the verified customer.
    host = "https://cutlist.example.test"
    cfg = {"WEOS_PUBLIC_BASE_URL":"https://canonical.example.test",
           "RESEND_API_KEY":"dummy","RESEND_FROM_EMAIL":"CutList <noreply@example.test>",
           "WEOS_PLATFORM_OWNER_GST":""}
    with patch.dict(os.environ,cfg), patch("WEOS.factory.company_mail.urlopen",side_effect=mail), \
         patch("WEOS.api.server._enqueue_customer_proposal_push",side_effect=lambda *v:push_log.append(v)):
        owner, other, buyer = [TestClient(app,base_url=host) for _ in range(3)]
        for client, gst in [(owner,owner_gst),(other,other_gst)]:
            setup=client.post("/api/company/workspace/open",json={"gstNo":gst,"create":True,"pin":"8361","companyName":"Demo fabrication"})
            assert setup.is_success,setup.text
            client.headers["X-WEOS-Session"]=setup.json()["sessionToken"]
            if gst == owner_gst:
                os.environ["WEOS_PLATFORM_OWNER_GST"] = owner_gst
        d=other.post("/api/projects",json={
            "name":"Demo Site","customer":"Verified Demo","customerMobile":"9876500020","customerEmail":"buyer@example.test",
            "lines":[{"product":"29mm_sliding","width":1200,"height":1500,"qty":1,"sellingRate":900,"saleUnit":"opening"}]
        })
        assert d.is_success,d.text
        doc=d.json()
        qr="/q/"+doc["shareToken"]
        action="/api/public/quote/"+doc["shareToken"]
        account_path="/api/projects/"+doc["projectId"]+"/order-account"
        notices="/api/notifications/customer-proposals"
        assert "Open your quote" in buyer.get(qr).text
        assert other.get(account_path).json()["customerView"] is None
        assert buyer.post(action+"/session-code",json={"verifyLast6":"500020"}).is_success
        otp=re.search(r"code is ([0-9]{6})",mail_log[-1]["text"]).group(1)
        assert buyer.post(action+"/customer-session",json={"verifyLast6":"500020","otp":otp}).is_success
        assert buyer.get(qr).is_success
        assert other.get(account_path).json()["customerView"]["lastVerifiedViewAt"]
        assert owner.get(account_path).status_code==404
        data={"quoteId":doc["quotationId"],"quoteUpdatedAt":doc["updatedAt"],"amount":"750"}
        foreign=buyer.post(qr+"/customer-proposal",data=data,headers={"Origin":"https://other.example.test","Sec-Fetch-Site":"cross-site"})
        assert foreign.status_code==403,foreign.status_code
        assert other.get(notices).json()["unreadCount"]==0
        ok=buyer.post(qr+"/customer-proposal",data=data,headers={"Origin":"null","Sec-Fetch-Site":"same-origin"})
        assert ok.is_success and "Special price request sent successfully" in ok.text,ok.status_code
        assert other.get(notices).json()["unreadCount"]==1 and owner.get(notices).json()["unreadCount"]==0
        retry=buyer.post(qr+"/customer-proposal",data=data,headers={"Origin":host})
        assert retry.is_success and len(push_log)==1
        approved=buyer.post(action+"/approve",json={},headers={"Origin":host})
        assert approved.is_success and approved.json()["status"]=="approved",approved.text
        assert "Congratulations!" in buyer.get(qr).text
        inbox=other.get(notices).json()
        assert inbox["unreadCount"]==2 and inbox["notifications"][0]["event"]=="approved",inbox
        assert len(push_log)==2
        request_path = action+"/customer-requests"
        rev = buyer.get(request_path).json()["revision"]
        request_body = {"kind":"missing-payment","amount":"50","paidOn":"2026-01-01",
                        "mode":"upi","reviewedRevision":rev}
        question = buyer.post(request_path,json=request_body,headers={"Origin":host})
        assert question.is_success,question.text
        assert buyer.post(request_path,json=request_body,headers={"Origin":host}).is_success
        inbox = other.get(notices).json()
        assert len(push_log)==3 and inbox["notifications"][0]["event"]=="missing-payment",inbox
        assert owner.get(notices).json()["unreadCount"]==0
        rid = question.json()["request"]["id"]
        vendor_route = f"/api/projects/{doc['projectId']}/customer-requests/{rid}"
        assert other.post(vendor_route,params={"quote_id":doc["quotationId"]},
                          json={"status":"resolved","reply":"Recorded separately."}).is_success
        assert buyer.get(request_path).json()["requests"][0]["vendorReply"]=="Recorded separately."
        assert len(mail_log)==1   # The OTP only, never automatic customer email.
        assert "9876500020" not in str(inbox)
        assert _key("CLW"+"A"*32).endswith("CLW"+"A"*32)
        assert other.get("/api/platform/vendors").status_code==404
        page=owner.get("/api/platform/vendors").json()["vendors"]
        assert page[0]["activity"]["lastLoginAt"],page
        t=datetime(2026,12,14,10,tzinfo=timezone.utc)
        # Separate fixture key: gaps over two minutes never count as work.
        scope="CLW"+"B"*32
        for seconds in (0,60,600,660):
            record(scope,"work",now=t+timedelta(seconds=seconds))
        assert summaries([scope],now=t)[scope]["estimatedActiveMinutes"]==2
    print("PASS: verified customer's request and approval, alias/origin, private notices, push hooks, view status, and owner activity.")


if __name__=="__main__":
    with TemporaryDirectory(prefix="weos-quote-feedback-") as path:
        for var in ("DATABASE_URL","WEOS_DATABASE_URL","POSTGRES_URL"):
            os.environ.pop(var,None)
        os.environ["WEOS_DATA_DIR"]=path
        run()
