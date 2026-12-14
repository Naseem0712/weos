"""Local Web Push test with real encrypted payloads and a mock provider."""
import os
from tempfile import TemporaryDirectory
from unittest.mock import patch


def main():
    for key in ("DATABASE_URL", "WEOS_DATABASE_URL", "POSTGRES_URL", "WEOS_REQUIRE_POSTGRES"):
        os.environ.pop(key, None)
    with TemporaryDirectory(prefix="weos-cutlist-push-") as work:
        os.environ["WEOS_DATA_DIR"] = work
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from fastapi.testclient import TestClient
        from requests import Response, Session
        from WEOS.api.server import app
        from WEOS.factory import cutlist_push as push

        client = TestClient(app, base_url="https://testserver")
        owners = ("36AAAAA0000A1Z5", "36BBBBB0000B1Z5")
        headers = []
        for i, gst in enumerate(owners):
            rsp = client.post("/api/company/workspace/open", json={
                "gstNo":gst, "pin":"1234", "create":True, "companyName":f"Vendor {i}",
                "email":f"demo{i}@example.test", "mobile":f"900000000{i}",
            })
            assert rsp.status_code == 200, rsp.text
            headers.append({"X-WEOS-Session":rsp.json()["sessionToken"]})

        sw = client.get("/cutlist-push-sw.js")
        assert sw.status_code == 200 and sw.headers["service-worker-allowed"] == "/"
        assert "addEventListener('push'" in sw.text
        assert TestClient(app,base_url="https://testserver").get("/api/push/vapid-key").status_code == 401
        key_response = client.get("/api/push/vapid-key", headers=headers[0])
        assert key_response.status_code == 200, key_response.text
        assert set(key_response.json()) == {"publicKey"}
        assert len(push._unb64(key_response.json()["publicKey"],size=65)) == 65
        push._vapid_pair.cache_clear()
        assert client.get("/api/push/vapid-key", headers=headers[1]).json() == key_response.json()

        def device(endpoint):
            point = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
                serialization.Encoding.X962,serialization.PublicFormat.UncompressedPoint,
            )
            return {"endpoint":endpoint, "keys":{"p256dh":push._b64(point),"auth":push._b64(os.urandom(16))}}

        request_a = device("https://fcm.googleapis.com/fcm/send/synthetic-registration-a")
        request_b = device("https://web.push.apple.com/synthetic-registration-b")
        route = "/api/push/subscription"
        assert client.post(route,json=request_a).status_code == 401
        assert client.post(route,json={**request_a,"endpoint":"https://example.test/not-a-push-provider"},headers=headers[0]).status_code == 400
        assert client.post(route,json=request_a,headers=headers[0]).status_code == 200
        assert client.post(route,json=request_a,headers=headers[1]).status_code == 409
        assert client.post(route,json=request_b,headers=headers[1]).status_code == 200
        assert client.request("DELETE",route,json={"endpoint":request_a["endpoint"]},headers=headers[1]).status_code == 200
        assert [r["endpoint"] for r in push._subscribed_devices(owners[0])] == [request_a["endpoint"]]

        transport = []
        def provider_post(_session, url, **kwargs):
            assert kwargs["allow_redirects"] is False
            assert kwargs["headers"]["Authorization"].lower().startswith("vapid ")
            assert kwargs["headers"]["Content-Encoding"] == "aes128gcm"
            assert b"new-customer-proposal" not in kwargs["data"]  # encrypted at provider
            transport.append(url)
            res = Response()
            res.status_code = 201
            res._content = b""
            return res

        with patch.object(Session,"post",provider_post),              patch("WEOS.factory.proposal_notifications.get_notice",return_value={"read":False,"id":"a"*32,"event":"approved"}),              patch("WEOS.factory.proposal_notifications.unread_count",return_value=3):
            push.enqueue_proposal_push(owners[0],"synthetic")
            assert transport == [request_a["endpoint"]]

        with patch.object(Session,"post",provider_post):
            assert client.post("/api/push/test",headers=headers[1],json={"endpoint":request_a["endpoint"]}).status_code==409
            assert client.post("/api/push/test",headers=headers[0],json={"endpoint":request_a["endpoint"]}).is_success
        assert transport==[request_a["endpoint"]]*2

        # A revoked workspace session stops future background alerts.
        from WEOS.factory.company_store import revoke_workspace_session
        revoke_workspace_session(owners[0],headers[0]["X-WEOS-Session"])
        assert not push._subscribed_devices(owners[0])
        assert len(push._subscribed_devices(owners[1])) == 1
        assert client.request("DELETE",route,json={"endpoint":request_b["endpoint"]},headers=headers[1]).status_code == 200
        assert not push._subscribed_devices(owners[1])
    print("PASS: persistent public key, protected device binding, encrypted/signed push, provider allowlist, logout and workspace isolation.")


if __name__ == "__main__":
    main()
