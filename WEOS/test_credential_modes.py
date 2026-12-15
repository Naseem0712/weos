from unittest.mock import patch

import pytest

from WEOS.db.durable_store import mutate_json
from WEOS.factory.company_store import (
    company_gst_key, hash_login_pin, load_company_by_gst, mint_pin_reset_token, save_company_by_gst,
    validate_login_pin, verify_login_pin, verify_workspace_session,
)
from WEOS.factory.company_workspace import confirm_pin_reset, open_workspace


def test_existing_legacy_pin_and_verified_reset_can_change_modes():
    gst = "36TESTR9090A1ZP"
    legacy = "0146"
    save_company_by_gst(gst, {"companyName": "Credential Modes Test", "email": "credential@example.test", "loginPin": legacy})
    mutate_json(company_gst_key(gst), "company",
                lambda doc, _: {**doc, "loginPinHash": hash_login_pin(legacy, gst)})
    opened = open_workspace(gst, pin=legacy, include_summary=False)
    assert opened["ok"] and verify_workspace_session(gst, opened["sessionToken"])
    assert "loginPinHash" not in opened["company"] and "loginPin" not in opened["company"]
    assert load_company_by_gst(gst)["loginPinHash"] == hash_login_pin(legacy, gst)
    assert not verify_login_pin(gst, "000000")
    reset = mint_pin_reset_token(gst)
    with patch("WEOS.factory.company_mail.send_pin_changed_email", return_value=True):
        assert confirm_pin_reset(reset, "097621")["ok"]
        with pytest.raises(ValueError):
            confirm_pin_reset(reset, "026419")
    assert not verify_workspace_session(gst, opened["sessionToken"])
    assert not verify_login_pin(gst, legacy)
    assert not verify_login_pin(gst, "0976")
    assert verify_login_pin(gst, "097621")
    assert load_company_by_gst(gst)["loginPinHash"].startswith("scrypt-v1$")
    new_session = open_workspace(gst, pin="097621", include_summary=False)["sessionToken"]
    reset = mint_pin_reset_token(gst)
    strong = " Sample passcode 83 "
    with patch("WEOS.factory.company_mail.send_pin_changed_email", return_value=True):
        assert confirm_pin_reset(reset, strong)["ok"]
    assert not verify_workspace_session(gst, new_session)
    assert not verify_login_pin(gst, strong.strip())
    assert not verify_login_pin(gst, "097621")
    assert not verify_login_pin(gst, legacy)
    assert verify_login_pin(gst, strong)
    assert open_workspace(gst, pin=strong, include_summary=False)["ok"]


@pytest.mark.parametrize("candidate", ["abc1", "12345", "123456789012", "twelveletters", "x" * 65 + "4", "abcdefg8456\n"])
def test_invalid_credentials_are_rejected(candidate):
    with pytest.raises(ValueError):
        validate_login_pin(candidate)


def test_legacy_owner_can_still_confirm_vendor_account_action():
    from fastapi.testclient import TestClient
    from WEOS.api.main import app

    owner = "36TESTO4321D1ZQ"
    target = "CLW" + "B" * 32
    pin = "0182"
    save_company_by_gst(owner, {"companyName": "Owner fixture", "loginPin": pin})
    mutate_json(company_gst_key(owner), "company",
                lambda doc, _: {**doc, "loginPinHash": hash_login_pin(pin, owner)})
    save_company_by_gst(target, {"companyName": "Vendor fixture", "loginPin": "093478"})
    owner_session = open_workspace(owner, pin=pin, include_summary=False)["sessionToken"]
    vendor_session = open_workspace(target, pin="093478", include_summary=False)["sessionToken"]
    body = {"workspaceId": target, "expectedStatus": "active", "action": "disable", "ownerPin": pin}
    client = TestClient(app)
    with patch("WEOS.factory.platform_usage.owner_gst", return_value=owner):
        endpoint = "/api/platform/vendors/action"
        assert client.post(endpoint, json=body, headers={"X-WEOS-Session": vendor_session}).status_code == 404
        assert client.post(endpoint, json={**body, "ownerPin": "0000"},
                           headers={"X-WEOS-Session": owner_session}).status_code == 403
        res = client.post(endpoint, json=body, headers={"X-WEOS-Session": owner_session})
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "disabled"
    assert not verify_workspace_session(target, vendor_session)
