"""Two synthetic workspaces: quote QR/monitor/pack access isolation."""
from __future__ import annotations

import os
from tempfile import TemporaryDirectory


def main() -> None:
    for key in ("DATABASE_URL", "WEOS_DATABASE_URL", "POSTGRES_URL"):
        os.environ.pop(key, None)
    with TemporaryDirectory(prefix="weos-quote-isolation-") as work:
        os.environ["WEOS_DATA_DIR"] = work
        from fastapi.testclient import TestClient
        from WEOS.api.server import app
        from WEOS.factory.pdf_qr import quote_url
        from WEOS.factory.project_store import load_project, save_project

        shared_number = "TEST/100/01"
        tenants = (
            ("36AAAAA0000A1Z5", "Demo Vendor A", "Buyer A", "9000000001"),
            ("36BBBBB0000B1Z5", "Demo Vendor B", "Buyer B", "9000000002"),
        )
        quotes = []
        for gst, vendor, buyer, mobile in tenants:
            owner = TestClient(app, base_url="https://testserver")
            session = owner.post("/api/company/workspace/open", json={
                "gstNo": gst, "pin": "1234", "create": True, "companyName": vendor, "phone": mobile,
            })
            assert session.status_code == 200, session.text
            owner.headers["X-WEOS-Session"] = session.json()["sessionToken"]
            created = owner.post("/api/projects", json={
                "name": vendor, "quotationId": shared_number, "customer": buyer,
                "customerMobile": mobile,
            })
            assert created.status_code == 200, created.text
            pid = created.json()["projectId"]
            share = owner.post(f"/api/projects/{pid}/share-token").json()
            quotes.append((owner, pid, share["shareToken"], mobile, buyer))

        owner_a, pid_a, token_a, mobile_a, buyer_a = quotes[0]
        owner_b, pid_b, token_b, mobile_b, buyer_b = quotes[1]
        assert token_a != token_b
        assert owner_a.get(f"/api/projects/{pid_b}").status_code == 404
        assert owner_b.get(f"/api/projects/{pid_a}/customer-pdf").status_code == 404
        assert quote_url({"quotationId": shared_number, "shareToken": token_a}).endswith("/q/" + token_a)
        assert not quote_url({"quotationId": shared_number, "projectId": pid_a})

        # Save/edit/import-style payload cannot hand a quote another quote's URL.
        edited = load_project(pid_b)
        edited.update(shareToken=token_a, quoteShareToken=token_a)
        assert save_project(edited, action="test_token_stability")["shareToken"] == token_b
        public = TestClient(app, base_url="https://testserver")

        for path in (f"/q/{shared_number}", f"/q/{shared_number}/all.pdf",
                     f"/scan/{pid_a}", f"/api/public/quote/{shared_number}"):
            locked = public.get(path)
            assert locked.status_code == 404, locked.text
            assert buyer_a not in locked.text and buyer_b not in locked.text
            assert "no-store" in locked.headers["cache-control"]
        for path in (f"/q/{token_a}", f"/api/public/quote/{token_a}", f"/scan/{token_a}"):
            shown = public.get(path)
            assert shown.status_code == 200, shown.text
            assert buyer_a in shown.text and buyer_b not in shown.text
            assert shown.headers["referrer-policy"] == "no-referrer"

        assert public.get(f"/q/{token_a}/all.pdf").content.startswith(b"%PDF")
        api_a = f"/api/public/quote/{token_a}"
        api_b = f"/api/public/quote/{token_b}"
        for api, buyer, mobile in ((api_a, buyer_a, mobile_a), (api_b, buyer_b, mobile_b)):
            approval = public.post(api + "/approve", json={"name": buyer, "verifyLast6": mobile[-6:]})
            assert approval.status_code == 200, approval.text
        assert public.get(api_a).json()["advances"] == []
        uploaded_a = owner_a.post(f"/api/projects/{pid_a}/pack/files?kind=challan",
                                  files={"file": ("a.pdf", b"%PDF A", "application/pdf")})
        uploaded_b = owner_b.post(f"/api/projects/{pid_b}/pack/files?kind=challan",
                                  files={"file": ("b.pdf", b"%PDF B", "application/pdf")})
        assert uploaded_a.status_code == 200, uploaded_a.text
        assert uploaded_b.status_code == 200, uploaded_b.text
        id_a = uploaded_a.json()["item"]["id"]
        id_b = uploaded_b.json()["item"]["id"]
        a_file = f"{api_a}/pack/files/{id_a}"
        b_file = f"{api_b}/pack/files/{id_b}"
        assert public.get(a_file).status_code == 403
        wrong = public.post(f"/q/{token_a}/order-account", data={"mobile": mobile_b})
        assert wrong.status_code == 403, wrong.text
        approved = public.post(f"/q/{token_a}/order-account", data={"mobile": mobile_a})
        assert approved.status_code == 200, approved.text
        assert "HttpOnly" in approved.headers["set-cookie"] and "Secure" in approved.headers["set-cookie"]
        delivered = public.get(a_file)
        assert delivered.status_code == 200 and delivered.content == b"%PDF A", delivered.text
        assert delivered.headers["cache-control"] == "private, no-store"
        assert public.get(b_file).status_code == 403
        assert public.get(f"{api_a}/pack/files/{id_b}").status_code == 404
        pdf = public.post(f"/q/{token_a}/order-account", data={"mobile": mobile_a, "action": "pdf"})
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF"), pdf.text

        grant = public.post(api_a + "/access", json={
            "role": "Architect", "name": "Monitor Reviewer", "mobile": "9001234567",
            "customerLast6": mobile_a[-6:], "showDesign": True, "showAdvances": False,
        })
        assert grant.status_code == 200, grant.text
        path = grant.json()["accessPath"]
        assert token_a not in path and token_b not in path
        gate = public.get(path)
        assert gate.status_code == 200 and buyer_a not in gate.text, gate.text
        monitor = public.post(path, data={"last6": "234567"})
        assert monitor.status_code == 200 and "Access verified" in monitor.text, monitor.text
        assert token_a not in monitor.text and id_a not in monitor.text
        assert "Approve quote" not in monitor.text and "Customer PDF" not in monitor.text
        rejection = public.post(api_b + "/reject", json={
            "confirm": True, "name": buyer_b, "verifyLast6": mobile_b[-6:],
        })
        assert rejection.status_code == 200, rejection.text
        assert public.get(api_a).json()["status"] == "approved"
        assert public.get(api_b).json()["status"] == "rejected"

    print("PASS: distinct QR identity, own approval/rejection, verified account PDF, pack and monitor isolation.")


if __name__ == "__main__":
    main()
