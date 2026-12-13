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
