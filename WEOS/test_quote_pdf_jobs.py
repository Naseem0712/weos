"""Background PDF resumption is private, idempotent, and does not save the cart."""
import time
from threading import Event
from unittest.mock import patch

from fastapi.testclient import TestClient
from starlette.responses import Response

from WEOS.api import server
from WEOS.factory.tenant_catalogue import vendor_gst


def test_quote_pdf_reconnect_to_same_job_after_disconnect():
    client = TestClient(server.app)
    started, release = Event(), Event()
    calls = []
    owner = {"X-WEOS-Session": "pdf-first"}
    same_workspace = {"X-WEOS-Session": "pdf-second"}
    other = {"X-WEOS-Session": "pdf-third"}
    path = "/api/quote/customer-pdf-jobs/" + "a" * 32
    body = {"lines": [{"product": "29mm_sliding", "width": 1500, "height": 1200, "qty": 1}]}
    gst = "36ABCDE1234F1Z9"

    def render(kind, snapshot, _request):
        calls.append((kind, vendor_gst.get(), snapshot.lines[0]["qty"]))
        started.set()
        assert release.wait(4)
        return Response(b"%PDF-fixture", media_type="application/pdf", headers={
            "X-Quote-Scan-Status": "unsaved-cart", "Cache-Control":"private, no-store",
        })

    with patch("WEOS.factory.company_store.gst_for_session_token",
               side_effect=lambda token: "27ABCDE1234F1Z9" if token == "pdf-third" else gst), \
         patch.object(server, "api_cart_pdf", side_effect=render), \
         patch.object(server, "save_project", side_effect=AssertionError("Must not save")):
        assert client.post(path, json=body).status_code == 401
        assert client.post(path, json=body, headers=owner).status_code == 202
        assert started.wait(3)
        try:
            assert client.get(path, headers=owner).status_code == 202
            assert client.get(path, headers=same_workspace).status_code == 404
            assert client.get(path, headers=other).status_code == 404
            assert client.post(path, json=body, headers=owner).status_code == 202
            assert client.post(path, json={"lines":[]}, headers=owner).status_code == 409
        finally:
            release.set()
        for _ in range(50):
            download = client.get(path, headers=owner)
            if download.status_code == 200:
                break
            time.sleep(.02)
        assert download.status_code == 200
        assert download.content == b"%PDF-fixture"
        assert download.headers["X-Quote-Scan-Status"] == "unsaved-cart"
        assert client.get(path, headers=owner).content == download.content
        assert calls == [("customer", gst, 1)]
