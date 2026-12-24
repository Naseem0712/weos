"""Public plugin listing page regression, with no tenant/customer database."""
from fastapi import FastAPI
from fastapi.testclient import TestClient
from WEOS.api.plugin_site import router


def test_public_listing_pages():
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    pages = {
        "/plugin": "Plan aluminium and glass systems with WEOS",
        "/plugin/support": "WEOS plugin support",
        "/plugin/privacy": "WEOS public plugin privacy policy",
        "/plugin/terms": "WEOS public plugin terms of use",
    }
    for url, title in pages.items():
        response = client.get(url)
        assert response.status_code == 200
        assert title in response.text
        assert f'https://weos.allukraft.com{url}"' in response.text
        assert "<script" not in response.text
        assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
        assert "allukraft" not in response.text.replace("https://weos.allukraft.com", "").lower()
        assert "woodenmax" not in response.text.lower()
        for link in pages:
            assert f'href="{link}"' in response.text
    css = client.get("/plugin/style.css")
    assert css.status_code == 200 and "text/css" in css.headers["content-type"]
    logo = client.get("/plugin/logo.png")
    assert logo.status_code == 200 and logo.headers["content-type"] == "image/png"
    assert logo.content.startswith(b"\x89PNG\r\n\x1a\n")
    support = client.get("/plugin/support")
    assert 'href="/software/enquiry#enquiry"' in support.text
    privacy = client.get("/plugin/privacy")
    assert "90 days" in privacy.text and "one day" in privacy.text
    assert "not stated here" in privacy.text
    for url in pages:
        assert client.post(url, json={"password":"ignored"}).status_code == 405
