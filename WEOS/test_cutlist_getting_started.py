from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient

from WEOS.api.main import app
from WEOS.db.durable_store import put_json
from WEOS.factory.company_store import claim_getting_started, save_company_by_gst
from WEOS.factory.vendor_registration import _activation_key, _signup_pair_key, confirm_vendor_signup

GST = "27GUIDE0001A1Z5"
OTHER = "29GUIDE0002A1Z2"
INDEPENDENT = "CLW" + "C" * 32
CLAIM = "/api/company/getting-started/claim"


def test_guide_reuses_practice_canvas_and_exact_walkthroughs():
    c = TestClient(app)
    page = c.get("/cutlist/guide")
    assert page.is_success
    assert page.headers["x-robots-tag"] == "noindex"
    assert page.headers["x-frame-options"] == "SAMEORIGIN"
    assert "frame-ancestors 'self'" in page.headers["content-security-policy"]
    assert 'class="cutlist-guide"' in page.text
    for part in ('id="guideWelcome"', 'id="try"', 'id="walkthrough"', 'cutlist-telescopic.mp4'):
        assert part in page.text
    assert 'class="cutlist-guide"' not in c.get("/cutlist").text
    assert 'id="cutlistLearnButton"' in c.get("/login").text


def test_claim_is_authenticated_once_and_scoped_to_own_workspace():
    c = TestClient(app)
    save_company_by_gst(GST, {"companyName": "Guide GST fixture", "loginPin": "0542"}, create_only=True)
    save_company_by_gst(OTHER, {"companyName": "Existing fixture", "loginPin": "2381"})
    assert c.post(CLAIM, headers={"X-WEOS-GST":GST}).status_code == 401
    with patch("WEOS.factory.company_store.gst_for_session_token",
               side_effect={"new-token": GST, "old-token": OTHER}.get):
        new = {"X-WEOS-Session": "new-token"}
        old = {"X-WEOS-Session": "old-token"}
        assert not c.post(CLAIM, headers=old, json={"gstNo": GST}).json()["show"]
        assert c.post(CLAIM, headers=new).json() == {"show": True}
        assert c.post(CLAIM, headers=new).json() == {"show": False}


def test_email_activated_workspace_gets_guide_exactly_once():
    token = "A" * 43
    email, mobile = "vendor-guide@example.test", "9876500123"
    registry = _signup_pair_key(email, mobile)
    put_json(registry, "vendor_signup", {"workspace": INDEPENDENT})
    put_json(_activation_key(token), "vendor_activation", {
        "expiresAt": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
        "workspace": INDEPENDENT, "registryKey": registry,
        "profile": {"companyName":"No GST guide fixture", "email":email, "phone":mobile},
    })
    confirm_vendor_signup(token, "0834")
    with ThreadPoolExecutor(max_workers=3) as pool:
        assert sum(pool.map(claim_getting_started, [INDEPENDENT] * 3)) == 1
