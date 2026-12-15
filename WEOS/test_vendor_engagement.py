from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient

from WEOS.api.main import app
from WEOS.factory import platform_vendor_activity as usage

OWNER = "36AAAAA0000A1Z5"
VENDOR = "27BBBBB0000B1Z5"
SECOND = "CLW" + "A" * 32
AT = datetime(2026, 12, 15, 9, 0, tzinfo=timezone.utc)


def test_observed_minutes_dedup_per_workspace_and_day():
    with patch("WEOS.factory.platform_usage.owner_gst", return_value=OWNER):
        usage.record(VENDOR, "login", now=AT)
        assert usage.summaries([VENDOR], now=AT)[VENDOR]["lastUseAt"] is None
        for seconds in [0, 10, 35, 60, 3600]:
            usage.record(VENDOR, "interaction", now=AT + timedelta(seconds=seconds))
        last = AT + timedelta(seconds=3601)
        usage.record(VENDOR, "work", now=last, output="quotePdfs")
        result = usage.summaries([VENDOR, SECOND], now=last)
        assert SECOND not in result
        row = result[VENDOR]
        assert row["lastUseAt"] == last.isoformat()
        assert row["lastLoginAt"] == AT.isoformat()
        assert row["observedActiveMinutesToday"] == 3  # not 60 min of clock time
        assert row["currentStreakDays"] == 1
        assert row["quotePdfsToday"] == 1


def test_regular_and_established_thresholds_in_rolling_ist_window():
    today = AT.astimezone(usage._IST).date()
    day = lambda ago: (today - timedelta(days=ago)).isoformat()
    work = {"work": True, "observed": format((1 << 45) - 1, "x")}
    assert usage._summary({"days":{day(i):work for i in range(4)}}, today)["engagementStage"] == "Getting started"
    assert usage._summary({"days":{day(i):work for i in range(1,6)}}, today)["engagementStage"] == "Regular"
    long = usage._summary({"days":{day(i):work for i in range(40)}}, today)
    assert long["engagementStage"] == "Established" and long["activeMinutes45"] == 1800
    short = {**work, "observed": format((1 << 44) - 1, "x")}
    assert usage._summary({"days":{day(i):short for i in range(40)}}, today)["engagementStage"] == "Regular"
    assert usage._summary({"days":{day(i):work for i in range(10,50)}}, today)["activeDays45"] == 35
    assert usage._summary({"days":{day(0):{"observed":"1"}}}, today)["activeDays45"] == 0
    assert usage._summary({"activityDate":day(0),"activeSeconds":125}, today)["estimatedActiveMinutes"] == 2


def test_heartbeat_workspace_is_derived_from_server_session():
    client = TestClient(app)
    token_to_ws = {"owner-token": OWNER, "vendor-token": VENDOR}
    path = "/api/company/work-activity"
    with patch("WEOS.factory.platform_usage.owner_gst", return_value=OWNER), patch(
        "WEOS.factory.company_store.gst_for_session_token", side_effect=token_to_ws.get
    ), patch("WEOS.factory.platform_vendor_activity.record") as record:
        assert client.post(path, headers={"X-WEOS-GST":OWNER}).status_code == 401
        assert client.get("/api/platform/vendors", headers={"X-WEOS-Session":"vendor-token"}).status_code == 404
        assert client.post(path, headers={"X-WEOS-Session":"owner-token"}).status_code == 204
        assert not record.called
        response = client.post(path, headers={"X-WEOS-Session":"vendor-token","X-WEOS-GST":OWNER}, json={"gst":OWNER})
        assert response.status_code == 204 and response.headers["cache-control"] == "private, no-store"
        record.assert_called_once_with(VENDOR, "interaction")


def test_output_actions_are_distinguished_from_preview_and_pulse():
    assert usage.output_kind("POST", "/api/quote/cart-pdf/customer") == "quotePdfs"
    assert usage.output_kind("PUT", "/api/projects/demo") == "quoteSaves"
    assert usage.output_kind("POST", "/api/company/work-activity") is None
    assert usage.output_kind("POST", "/api/quote/live") is None
