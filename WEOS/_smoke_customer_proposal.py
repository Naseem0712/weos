"""Synthetic two-workspace negotiation and exact-revision approval smoke."""
from __future__ import annotations

from copy import deepcopy
import os
from tempfile import TemporaryDirectory


def main() -> None:
    for key in ("DATABASE_URL", "WEOS_DATABASE_URL", "POSTGRES_URL"):
        os.environ.pop(key, None)
    with TemporaryDirectory(prefix="weos-customer-proposal-") as work:
        os.environ["WEOS_DATA_DIR"] = work
        from fastapi.testclient import TestClient
        from WEOS.api.server import app
        from WEOS.factory.project_store import AcceptedProposalConflict, load_project, save_project
        from WEOS.factory.order_account import quote_values

        buyer = TestClient(app, base_url="https://testserver")
        owners = [TestClient(app, base_url="https://testserver") for _ in range(2)]
        for i, gst in enumerate(("36AAAAA0000A1Z5", "36BBBBB0000B1Z5")):
            res = owners[i].post("/api/company/workspace/open", json={
                "gstNo": gst, "pin": "1234", "create": True, "companyName": f"Demo Vendor {i}",
                "phone": f"900000000{i}",
            })
            assert res.status_code == 200, res.text
            owners[i].headers["X-WEOS-Session"] = res.json()["sessionToken"]

        def project(owner, name):
            created = owner.post("/api/projects", json={
                "customer": name, "customerMobile": "9555501234", "quotationId": "QN/1",
                "name": "Project sample", "lines": [{
                    "product": "test-window", "productType": "sliding", "width": 1200, "height": 1200,
                    "qty": 1, "sellingRate": 1000, "saleUnit": "unit", "amount": 1000,
                }],
            })
            assert created.status_code == 200, created.text
            details = created.json()
            return details, "/q/" + details["shareToken"] + "/customer-proposal", f"/api/projects/{details['projectId']}"

        a, qa, pa = project(owners[0], "Demo Buyer A")
        b, qb, pb = project(owners[1], "Demo Buyer B")
        c, qc, pc = project(owners[0], "Demo Buyer C")
        payload = {
            "mobile": "9555501234", "quoteId": a["quotationId"], "quoteUpdatedAt": a["updatedAt"],
            "amount": "900.25", "note": "Please consider this total.",
        }
        assert buyer.post(qa, data={**payload, "mobile": "9555509999"}).status_code == 403
        assert buyer.post(qa, data={**payload, "quoteId": "CHANGED/2"}).status_code == 409
        assert buyer.post(qb, data=payload).status_code == 409
        submit = buyer.post(qa, data=payload)
        assert submit.status_code == 200 and "Sent to the vendor" in submit.text, submit.text
        raw = owners[0].get(pa + "/order-account").json()
        pending = raw["customerProposal"]
        assert not raw["approved"] and raw["quote"]["status"] == "draft"
        assert pending["status"] == "pending" and pending["amount"] == 900.25
        a_page = owners[0].get("/api/projects?fy=all").json()["projects"]
        assert next(row for row in a_page if row["projectId"] == a["projectId"])["hasCustomerProposal"]
        b_page = owners[1].get("/api/projects?fy=all").json()["projects"]
        assert not any(row["hasCustomerProposal"] for row in b_page)
        assert "900.25" not in buyer.get(qa.removesuffix("/customer-proposal")).text
        assert buyer.post(qa, data=payload).status_code == 200
        assert buyer.post(qa, data={**payload, "amount": 950}).status_code == 409
        decision_a = f"/customer-proposal/{pending['id']}/decision"
        assert owners[1].post(pa + decision_a, json={"decision": "accepted", "includedGst": 100}).status_code == 404
        assert owners[1].post(pb + decision_a, json={"decision": "accepted", "includedGst": 100}).status_code == 409
        assert buyer.post(pa + decision_a, json={"decision": "accepted", "includedGst": 100}).status_code == 401
        assert owners[0].post(pa + decision_a, json={"decision": "accepted"}).status_code == 400
        assert owners[0].post(pa + decision_a, json={"decision": "accepted", "includedGst": 1000}).status_code == 400

        stale_doc = deepcopy(load_project(a["projectId"]))
        original_values = quote_values(stale_doc)
        decision = owners[0].post(pa + decision_a, json={"decision": "accepted", "includedGst": 0})
        assert decision.status_code == 200, decision.text
        approved = owners[0].get(pa + "/order-account").json()
        assert approved["approved"] and approved["quote"]["status"] == "approved", approved
        assert approved["quote"]["totalGrand"] == original_values["totalGrand"]
        assert approved["customerProposal"]["status"] == "accepted"
        a_page = owners[0].get("/api/projects?fy=all").json()["projects"]
        assert not next(row for row in a_page if row["projectId"] == a["projectId"])["hasCustomerProposal"]
        saved = load_project(a["projectId"])
        assert saved["orderTerms"]["approvedAmount"] == 900.25 and saved["orderTerms"]["includedGst"] == 0
        assert len(saved["lines"]) == len(stale_doc["lines"]) and saved["version"] == stale_doc["version"]
        try:
            save_project(stale_doc, action="test_stale_save")
        except AcceptedProposalConflict:
            pass
        else:
            raise AssertionError("stale project save overrode an accepted proposal")
        assert owners[0].post(pa + decision_a, json={"decision": "accepted", "includedGst": 0}).status_code == 200
        assert owners[0].post(pa + decision_a, json={"decision": "accepted", "includedGst": 100}).status_code == 409
        assert owners[0].post(pa + decision_a, json={"decision": "rejected"}).status_code == 409
        seen = buyer.post(qa, data={"mobile": payload["mobile"], "action": "view"})
        assert "accepted your request and approved the order" in seen.text, seen.text
        assert "accepted your request" not in buyer.post(qa, data={"mobile": "9555509999", "action": "view"}).text

        for data, path, private_path, vendor in ((b, qb, pb, owners[1]), (c, qc, pc, owners[0])):
            sub = buyer.post(path, data={**payload, "quoteUpdatedAt": data["updatedAt"]})
            assert sub.status_code == 200, sub.text
            record = vendor.get(private_path + "/order-account").json()["customerProposal"]
            endpoint = f"{private_path}/customer-proposal/{record['id']}/decision"
            if data is b:
                rejected = vendor.post(endpoint, json={"decision": "rejected"})
                assert rejected.status_code == 200, rejected.text
                assert rejected.json()["customerProposal"]["status"] == "rejected"
                assert vendor.get(private_path + "/order-account").json()["quote"]["status"] == "draft"
            else:
                doc = load_project(data["projectId"])
                doc["terms"] = "Updated quote"
                save_project(doc, action="test_quote_edit")
                assert vendor.get(private_path + "/order-account").json()["customerProposal"]["status"] == "stale"
                assert vendor.post(endpoint, json={"decision": "accepted", "includedGst": 80}).status_code == 409
    print("PASS: verified customer proposals, amount privacy, owner-only atomic approval, rejection and stale quote guards.")


if __name__ == "__main__":
    main()
