"""Private inbox, durable reads, deduplicated submission delivery on synthetic tenants."""
from __future__ import annotations

import os
from tempfile import TemporaryDirectory
from unittest.mock import patch


def main() -> None:
    for key in ("DATABASE_URL", "WEOS_DATABASE_URL", "POSTGRES_URL"):
        os.environ.pop(key, None)
    with TemporaryDirectory(prefix="weos-notifications-") as work:
        os.environ["WEOS_DATA_DIR"] = work
        from fastapi.testclient import TestClient
        from WEOS.api.server import app
        from WEOS.factory.proposal_notifications import get_notice, unread_count

        gst_a, gst_b = "36AAAAA0000A1Z5", "36BBBBB0000B1Z5"
        buyer = TestClient(app, base_url="https://testserver")
        owners = [TestClient(app, base_url="https://testserver") for _ in (gst_a, gst_b)]
        for i, gst in enumerate((gst_a, gst_b)):
            result = owners[i].post("/api/company/workspace/open", json={
                "gstNo": gst, "pin": "1234", "create": True, "companyName": f"Notification test vendor {i}",
                "phone": f"900000000{i}",
            })
            assert result.status_code == 200, result.text
            owners[i].headers["X-WEOS-Session"] = result.json()["sessionToken"]
        owner_a, owner_b = owners

        path = "/api/notifications/customer-proposals"
        assert buyer.get(path).status_code == 401
        assert buyer.post(path + "/read", json={}).status_code == 401
        assert owner_a.get(path).json() == {"unreadCount": 0, "notifications": []}

        def add_quote(owner, name):
            result = owner.post("/api/projects", json={
                "customer": name, "customerMobile": "9555501234", "quotationId": "QN/1", "name": "Quote",
                "lines": [{"product": "test-window", "productType": "sliding", "width": 1200, "height": 1200,
                           "qty": 1, "sellingRate": 1000, "saleUnit": "unit", "amount": 1000}],
            })
            assert result.status_code == 200, result.text
            return result.json()

        def submit(quote, mobile="9555501234"):
            return buyer.post(f"/q/{quote['shareToken']}/customer-proposal", data={
                "mobile": mobile, "quoteId": quote["quotationId"], "quoteUpdatedAt": quote["updatedAt"],
                "amount": "900.25", "note": "Private buyer message",
            })

        a = add_quote(owner_a, "Demo Buyer A")
        b = add_quote(owner_b, "+91 9555501234")
        deliveries = []

        def push_spy(gst, notice_id):
            row = get_notice(gst, notice_id)
            assert row is not None and row["read"] is False
            deliveries.append((gst, notice_id, unread_count(gst)))

        with patch("WEOS.api.server._enqueue_customer_proposal_push", side_effect=push_spy):
            assert submit(a, mobile="9000000000").status_code == 403
            assert not deliveries
            first = submit(a)
            assert first.status_code == 200, first.text
            retry = submit(a)
            assert retry.status_code == 200, retry.text
            first_b = submit(b)
            assert first_b.status_code == 200, first_b.text
            assert len(deliveries) == 2, deliveries
            inbox_a = owner_a.get(path)
            inbox_b = owner_b.get(path)
            assert inbox_a.headers["Cache-Control"] == "private, no-store"
            assert inbox_a.json()["unreadCount"] == inbox_b.json()["unreadCount"] == 1
            notice_a, = inbox_a.json()["notifications"]
            notice_b, = inbox_b.json()["notifications"]
            assert notice_a["id"] != notice_b["id"]
            assert notice_a["projectId"] == a["projectId"] and notice_b["projectId"] == b["projectId"]
            assert notice_a["quoteId"] == notice_b["quoteId"] == "QN/1"
            assert notice_a["amount"] == 900.25 and notice_a["customer"] == "Demo Buyer A"
            assert notice_b["customer"] == "Customer"
            assert "9555501234" not in inbox_a.text + inbox_b.text
            assert "Private buyer message" not in inbox_a.text + inbox_b.text
            assert owner_b.post(path + "/read", json={"id": notice_a["id"]}).status_code == 404
            assert owner_a.post(path + "/read", json={"id": "not-an-id"}).status_code == 404
            # Deciding a proposal and marking its inbox entry read are separate operations.
            reject = owner_a.post(f"/api/projects/{a['projectId']}/customer-proposal/{notice_a['id']}/decision",
                                  json={"decision": "rejected"})
            assert reject.status_code == 200, reject.text
            assert owner_a.get(path).json()["unreadCount"] == 1
            for _ in range(2):
                read = owner_a.post(path + "/read", json={"id": notice_a["id"]})
                assert read.status_code == 200 and read.json()["unreadCount"] == 0
            assert get_notice(gst_a, notice_a["id"])["read"] is True
            assert owner_b.get(path).json()["unreadCount"] == 1
            all_b = owner_b.post(path + "/read", json={})
            assert all_b.status_code == 200 and all_b.json()["unreadCount"] == 0
            assert len(deliveries) == 2  # Read actions never cause pushes.
            with patch("WEOS.factory.proposal_notifications.MAX_NOTIFICATIONS", 2):
                for name in ("Demo Buyer C", "Demo Buyer D"):
                    submitted = submit(add_quote(owner_a, name))
                    assert submitted.status_code == 200, submitted.text
                recent = owner_a.get(path).json()
                assert len(recent["notifications"]) == recent["unreadCount"] == 2
                assert [row["customer"] for row in recent["notifications"]] == ["Demo Buyer D", "Demo Buyer C"]
                assert owner_a.post(path + "/read", json={"id": notice_a["id"]}).status_code == 404

        # The first proposal and its inbox entry roll back together on a storage failure.
        failed = add_quote(owner_a, "Demo Buyer E")
        with patch("WEOS.factory.proposal_notifications.add_notice", side_effect=RuntimeError("simulated failure")):
            assert submit(failed).status_code == 503
        check = owner_a.get(f"/api/projects/{failed['projectId']}/order-account").json()
        assert check["customerProposal"] is None
    print("PASS: private proposal notifications, exact tenant and proposal IDs, deduped push, independent durable reads, bounded history and rollback.")


if __name__ == "__main__":
    main()
