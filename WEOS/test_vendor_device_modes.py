from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient

from WEOS.api.main import app
from WEOS.factory import platform_vendor_activity as activity
from WEOS.factory.company_store import save_company_by_gst

OWNER = "36DVCXQ1234A1Z5"
ACCOUNT = "27DVCPX1234A1Z5"
SECOND = "29DVCPX1234A1Z5"
OBSERVE = "/api/company/workspace/open"
REPORT = "/api/platform/vendors"


def headers(session):
    return {"X-WEOS-Session": session}


def workspace(client, gst, **rest):
    return client.post(OBSERVE, json={"gstNo": gst, "pin": "0642", "includeSummary": False, **rest})


def test_one_vendor_multiple_devices_and_modes_only_in_owner_report(monkeypatch):
    monkeypatch.setenv("WEOS_PLATFORM_OWNER_GST", OWNER)
    for g, name in ((OWNER, "Device owner"), (ACCOUNT, "Multi-device vendor"), (SECOND, "No device signal")):
        save_company_by_gst(g, {"companyName": name, "loginPin": "0642"})
    c = TestClient(app)
    owner = workspace(c, OWNER).json()["sessionToken"]
    mobile = workspace(c, ACCOUNT, clientDevice="phone", installedApp=True).json()["sessionToken"]
    assert workspace(c, ACCOUNT, clientDevice="computer", installedApp=False).is_success
    assert workspace(c, ACCOUNT, clientDevice="computer", installedApp=True).is_success
    assert workspace(c, ACCOUNT, clientDevice="tablet", installedApp=True).is_success
    state = activity.summaries([ACCOUNT])[ACCOUNT]
    assert c.post(OBSERVE, json={"gstNo": ACCOUNT, "sessionToken": mobile,
        "installedApp": True,"clientDevice":"phone","includeSummary":False}).is_success
    assert activity.summaries([ACCOUNT])[ACCOUNT]["lastLoginAt"] == state["lastLoginAt"]
    assert state["lastUseAt"] is None
    assert c.get(REPORT, headers=headers(mobile)).status_code == 404
    assert c.get(REPORT, headers={"X-WEOS-GST": OWNER}).status_code == 404
    assert c.post(OBSERVE, json={"gstNo": SECOND, "pin": "9999",
        "clientDevice":"tablet","installedApp":True}).status_code == 401
    rows = {row["workspaceId"]:row for row in c.get(REPORT, headers=headers(owner)).json()["vendors"]}
    assert rows[ACCOUNT]["activity"]["devices"] == [
        {"type":"phone","mode":"installed"}, {"type":"tablet","mode":"installed"},
        {"type":"computer","mode":"browser"}, {"type":"computer","mode":"installed"},
    ]
    assert rows[SECOND]["activity"] is None
    assert "devicesSeen" not in rows[ACCOUNT]["activity"]
    assert "devicesSeen" not in workspace(c, ACCOUNT).json()["company"]


def test_device_signal_is_allowlisted_and_does_not_change_usage_counters():
    at = datetime(2026, 12, 15, 10, tzinfo=timezone.utc)
    key = "CLW" + "D" * 32
    with patch("WEOS.factory.platform_usage.owner_gst",return_value=OWNER):
        activity.record(key,"login",now=at,device="tablet",installed=False)
        activity.record(key,"launch",now=at+timedelta(minutes=60),device="VerySpecificBrowser")
        activity.record(key,"launch",now=at+timedelta(minutes=61),device="tablet",installed=False)
    row = activity.summaries([key],now=at)[key]
    assert row["devices"] == [{"type":"tablet","mode":"browser"}]
    assert row["lastLoginAt"] == at.isoformat()
    assert row["lastUseAt"] is None and not row["trackingStarted"]
