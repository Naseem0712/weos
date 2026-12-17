from contextlib import contextmanager
from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from WEOS.api.main import app
from WEOS.db.models import Base
from WEOS.factory import platform_usage as usage

OWNER = "36AAAAA0000A1Z5"
OTHER = "27BBBBB0000B1Z5"


class PlatformUsageTest(TestCase):
    def setUp(self):
        eng = create_engine("sqlite://")
        self.addCleanup(eng.dispose)
        Base.metadata.create_all(bind=eng)
        make_session = sessionmaker(bind=eng)

        @contextmanager
        def scope():
            with make_session.begin() as session:
                yield session

        for target, val in [
            ("WEOS.db.engine.session_scope", scope),
            ("WEOS.db.durable_store.session_scope", scope),
            ("WEOS.factory.platform_usage.owner_gst", lambda: OWNER),
        ]:
            ctx = patch(target, val)
            ctx.start()
            self.addCleanup(ctx.stop)
        self.addCleanup(usage._SEEN.clear)
        usage._SEEN.clear()

    def test_dedup_restart_and_ist_boundary(self):
        at = datetime(2026, 12, 13, 18, 28, tzinfo=timezone.utc)
        next_day = datetime(2026, 12, 13, 18, 31, tzinfo=timezone.utc)
        log = "uvicorn.error"
        self.assertIsNone(usage.usage_summary(now=at)["history"][-2]["active"])
        with self.assertLogs(log, "WARNING") as msg:
            for gst in [OWNER, OWNER, OTHER, OTHER]:
                usage.record_workspace_day(gst, now=at, threshold=2)
            usage._SEEN.clear()
            usage.record_workspace_day(OTHER, now=at, threshold=2)
        self.assertEqual(sum("CUTLIST_USAGE_MILESTONE_1000" in s for s in msg.output), 1)
        usage.record_workspace_day(OTHER, now=next_day)
        r = usage.usage_summary(now=next_day)
        self.assertEqual([r["activeToday"], r["activeYesterday"], r["activeLast30Days"]], [1, 2, 2])
        self.assertEqual(r["trackingFrom"], "2026-12-13")
        self.assertEqual([x["activeDays"] for x in r["workspaces"]], [2, 1])

    def test_usage_and_outputs_are_separate_and_include_no_gst_workspaces(self):
        from datetime import timedelta
        from WEOS.db.engine import session_scope
        from WEOS.db.models import DurableRecord
        from WEOS.factory import platform_vendor_activity as vendor

        no_gst = "CLW" + "A" * 32
        login_only = "CLW" + "B" * 32
        legacy_output = "CLW" + "C" * 32
        removed = "CLW" + "D" * 32
        now = datetime(2026, 12, 17, 18, 37, tzinfo=timezone.utc)  # 18 Dec, 00:07 IST
        with session_scope() as session:
            for key, name in [(no_gst, "Workshop"), (login_only, "New login"),
                              (legacy_output, "Earlier output"), (OTHER, "Tester")]:
                session.add(DurableRecord(key="company:gst:" + key, kind="company",
                                          payload={"companyName": name}))
        vendor.record(login_only, "login", now=now)
        vendor.record(login_only, "launch", now=now, device="phone", installed=True)
        vendor.record(removed, "interaction", now=now)
        vendor.record(OTHER, "interaction", now=now)
        vendor.record(OTHER, "interaction", now=now + timedelta(seconds=5))
        vendor.record(OTHER, "interaction", now=now + timedelta(minutes=1))
        vendor.record(no_gst, "work", now=now, output="quoteSaves")
        usage.record_workspace_day(no_gst, now=now)
        vendor.record(legacy_output, "work", now=now-timedelta(minutes=9), output="quotePdfs")
        result = usage.usage_summary(now=now + timedelta(minutes=2))
        engagement = result["engagement"]
        self.assertEqual(result["registeredWorkspaces"], 4)
        self.assertEqual(result["activeToday"], 1)  # No-GST milestone now counts.
        self.assertEqual(engagement["usedToday"], 2)  # Login and removed workspace do not count.
        self.assertEqual(engagement["usedLast30Days"], 3)
        self.assertEqual(engagement["outputToday"], 1)  # Same vendor in both sources counts once.
        self.assertEqual(engagement["history"][-2], {"date": "2026-12-17", "used": 1, "output": 1})
        rows = {w["name"]: w for w in engagement["workspaces"]}
        self.assertEqual(set(rows), {"Workshop", "Tester", "Earlier output"})
        self.assertEqual(rows["Tester"]["minutesToday"], 2)
        self.assertFalse(rows["Tester"]["outputsToday"])
        self.assertTrue(rows["Workshop"]["outputsToday"])
        self.assertIsNone(rows["Earlier output"]["minutesToday"])

    def test_only_real_workspace_actions_are_eligible(self):
        for method, path in [("GET", "/health"), ("POST", "/api/company/workspace/open"),
                             ("POST", "/api/public/quote/demo/approve"), ("POST", "/api/quote/live"),
                             ("GET", "/api/platform/usage")]:
            self.assertFalse(usage.is_meaningful_use(method, path))
        for method, path in [("POST", "/api/projects"), ("PUT", "/api/projects/demo"),
                             ("GET", "/api/projects/demo/workshop/order"),
                             ("POST", "/api/quote/cart-pdf/customer")]:
            self.assertTrue(usage.is_meaningful_use(method, path))

    def test_endpoint_requires_owner_session_not_a_gst_header(self):
        client = TestClient(app)
        where = "/api/platform/usage"
        with patch("WEOS.factory.company_store.gst_for_session_token",
                   side_effect=lambda t: {"owner-token": OWNER, "other-token": OTHER}.get(t)),              patch("WEOS.factory.platform_usage.usage_summary", return_value={"activeToday": 3}):
            self.assertEqual(client.get(where + "?gst=" + OWNER, headers={"X-WEOS-GST": OWNER}).status_code, 404)
            self.assertEqual(client.get(where, headers={"X-WEOS-Session": "other-token"}).status_code, 404)
            res = client.get(where, headers={"X-WEOS-Session": "owner-token"})
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.json(), {"activeToday": 3})
            self.assertEqual(res.headers["cache-control"], "private, no-store")
