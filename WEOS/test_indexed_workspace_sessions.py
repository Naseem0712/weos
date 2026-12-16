"""Workspace session authority and migration checks (SQLite; also runnable on PostgreSQL)."""

import os
import secrets
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from WEOS.db import engine
from WEOS.db.durable_store import get_json, mutate_json
from WEOS.factory import company_store as store
from WEOS.factory.company_workspace import open_workspace


class IndexedWorkspaceSessionsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.old_env = patch.dict(os.environ, {"WEOS_DATA_DIR": cls.tmp.name}, clear=False)
        cls.old_env.start()
        # Isolate from other tests and from live datasource variables. Explicit
        # opt-in is used by the test runner for a disposable PostgreSQL instance.
        backend_url = os.environ.get("WEOS_TEST_POSTGRES_URL") or f"sqlite:///{cls.tmp.name}/test.db"
        cls.db = patch.object(engine, "resolve_database_url", lambda: (backend_url, "test"))
        cls.db.start()
        cls.state = [(name, getattr(engine, name)) for name in
                     ("_engine", "_SessionFactory", "_resolved_url", "_initialised", "_backend")]
        engine._engine = engine._SessionFactory = engine._resolved_url = None
        engine._initialised = False
        assert engine.init_db()["ok"]

    @classmethod
    def tearDownClass(cls):
        engine.get_engine().dispose()
        for name, value in cls.state:
            setattr(engine, name, value)
        cls.db.stop()
        cls.old_env.stop()
        cls.tmp.cleanup()

    def setUp(self):
        self.a = "36QA" + secrets.token_hex(6).upper()
        self.b = "36QA" + secrets.token_hex(6).upper()
        for g in (self.a, self.b):
            store.save_company_by_gst(g, {"loginPin": "1234"})

    def token(self, gst=None):
        return store.mint_workspace_session(gst or self.a, login_pin="1234")

    def test_auth_uses_hash_locator_not_raw_or_global_scan(self):
        token = self.token()
        self.assertEqual(store.gst_for_session_token(token), self.a)
        self.assertFalse(store.verify_workspace_session(self.b, token))
        store.revoke_workspace_session(self.b, token)
        self.assertEqual(store.gst_for_session_token(token), self.a)
        self.assertEqual(get_json(store._session_key(token)), {"gstNo": self.a})
        self.assertNotIn(token, repr(store.load_company_by_gst(self.a)))

    def test_legacy_backfill_and_revocation(self):
        token = secrets.token_urlsafe(24)
        key = store._session_key(token)
        def seed(doc, session):
            return {**doc, "loginSessions": [{"hash": store.hash_session_token(token, self.a),
                "expiresAt": (datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat()}]}
        mutate_json(store.company_gst_key(self.a), "company", seed)
        self.assertIsNone(get_json(key))
        self.assertEqual(store.gst_for_session_token(token), self.a)
        self.assertEqual(get_json(key), {"gstNo": self.a})
        store.revoke_workspace_session(self.a, token)
        self.assertIsNone(store.gst_for_session_token(token))
        self.assertIsNone(get_json(key))

    def test_expiration_eviction_and_pin_rotation(self):
        token = self.token()
        def age(doc, session):
            return {**doc, "loginSessions": [{**item, "expiresAt": "2000-01-01T00:00:00+00:00"}
                                              for item in doc["loginSessions"]]}
        mutate_json(store.company_gst_key(self.a), "company", age)
        self.assertIsNone(store.gst_for_session_token(token))
        issued = [self.token() for _ in range(9)]
        self.assertIsNone(store.gst_for_session_token(issued[0]))
        store.save_company_by_gst(self.a, {"loginPin": "4321"})
        self.assertIsNone(store.gst_for_session_token(issued[-1]))
        with self.assertRaises(PermissionError):
            store.mint_workspace_session(self.a, login_pin="1234")
        with self.assertRaises(PermissionError):
            store.mint_workspace_session(self.a, previous_token=issued[-1])

    def test_concurrent_profile_edits_cannot_restore_revoked_session(self):
        token = self.token()
        stale = store.load_company_by_gst(self.a)
        with ThreadPoolExecutor(max_workers=6) as pool:
            revoked = pool.submit(store.revoke_workspace_session, self.a, token)
            writes = [pool.submit(store.save_company_by_gst, self.a,
                                  {"phone": str(n), "loginSessions": stale["loginSessions"]})
                      for n in range(10)]
            for result in [revoked, *writes]:
                result.result()
        self.assertIsNone(store.gst_for_session_token(token))

    def test_concurrent_mint_preserves_distinct_sessions(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            issued = [f.result() for f in [pool.submit(self.token) for _ in range(6)]]
        self.assertEqual(len(set(issued)), 6)
        for token in issued:
            self.assertEqual(store.gst_for_session_token(token), self.a)
        store.revoke_workspace_session(self.a, all_sessions=True)
        self.assertTrue(all(store.gst_for_session_token(token) is None for token in issued))

    def test_existing_workspace_cannot_be_recreated(self):
        with self.assertRaises(PermissionError):
            store.save_company_by_gst(self.a, {"loginPin": "1235"}, create_only=True)
        self.assertEqual(open_workspace(self.a, pin="1234", create=False,
                                        include_summary=False)["gstNo"], self.a)

    def session_expiry(self, gst, token):
        digest = store.hash_session_token(token, gst)
        row = next(row for row in store.load_company_by_gst(gst)["loginSessions"] if row["hash"] == digest)
        return datetime.fromisoformat(row["expiresAt"])

    def test_installed_reopens_keep_one_token_and_browser_keeps_30_day_policy(self):
        from fastapi.testclient import TestClient
        from WEOS.api.main import app

        def open_for(client, gst, **body):
            return client.post("/api/company/workspace/open",
                               json={"gstNo": gst, "create": False, "includeSummary": False, **body})

        now = datetime.now(timezone.utc)
        # Different cookie jars simulate an app launch, a process restart and a normal tab.
        with TestClient(app, base_url="https://weos.allukraft.com") as client:
            desktop = open_for(client, self.b, pin="1234")
            self.assertEqual(desktop.status_code, 200, desktop.text)
            browser_token = desktop.json()["sessionToken"]
            self.assertLess(self.session_expiry(self.b, browser_token) - now, timedelta(days=31))
            login = open_for(client, self.a, pin="1234", installedApp=True)
            self.assertEqual(login.status_code, 200, login.text)
            token = login.json()["sessionToken"]
            first_expiry = self.session_expiry(self.a, token)
            self.assertGreater(first_expiry - now, timedelta(days=364))

        with TestClient(app, base_url="https://weos.allukraft.com") as reopened:
            self.assertEqual(open_for(reopened, self.b, sessionToken=token, installedApp=True).status_code, 401)
            for _ in range(10):
                result = open_for(reopened, self.a, sessionToken=token, installedApp=True)
                self.assertEqual(result.status_code, 200, result.text)
                self.assertEqual(result.json()["sessionToken"], token)
            self.assertGreater(self.session_expiry(self.a, token), first_expiry)
            self.assertEqual(len(store.load_company_by_gst(self.a)["loginSessions"]), 1)
            self.assertEqual(reopened.post("/api/company/workspace/logout", json={"sessionToken": token}).status_code, 200)
            self.assertEqual(open_for(reopened, self.a, sessionToken=token, installedApp=True).status_code, 401)
            self.assertEqual(store.gst_for_session_token(browser_token), self.b)

    def test_browser_refresh_keeps_one_token_and_cookie_restores_without_client_storage(self):
        from fastapi.testclient import TestClient
        from WEOS.api.main import app

        base_url = "https://weos.allukraft.com"
        request = {"gstNo": self.a, "restoreSession": True, "includeSummary": False}
        with TestClient(app, base_url=base_url) as c:
            response = c.post("/api/company/workspace/open", json={**request, "pin": "1234"})
            self.assertEqual(response.status_code, 200, response.text)
            token = response.json()["sessionToken"]
            self.assertIn("Max-Age=2592000", response.headers["set-cookie"])
            for _ in range(12):
                reload = c.post("/api/company/workspace/open", json={**request, "sessionToken": token})
                self.assertEqual(reload.status_code, 200, reload.text)
                self.assertEqual(reload.json()["sessionToken"], token)
            recovered = c.post("/api/company/workspace/open", json={"restoreSession": True, "includeSummary": False})
            self.assertEqual(recovered.status_code, 200, recovered.text)
            self.assertEqual(recovered.json()["sessionToken"], token)
            self.assertEqual(len(store.load_company_by_gst(self.a)["loginSessions"]), 1)
            cross = c.post("/api/company/workspace/open", json={**request, "gstNo": self.b})
            self.assertEqual(cross.status_code, 401)
            self.assertEqual(cross.headers["X-WEOS-Workspace-Session"], "ended")
            c.post("/api/company/workspace/logout", json={})
            ended = c.post("/api/company/workspace/open", json={**request, "sessionToken": token})
            self.assertEqual(ended.status_code, 401)
            self.assertEqual(ended.headers["X-WEOS-Workspace-Session"], "ended")

    def test_temporary_session_storage_error_is_not_an_expired_session(self):
        from fastapi.testclient import TestClient
        from unittest.mock import patch
        from WEOS.api.main import app

        token = self.token()
        request = {"gstNo": self.a, "sessionToken": token, "restoreSession": True, "includeSummary": False}
        with TestClient(app, base_url="https://weos.allukraft.com") as c:
            with patch("WEOS.db.durable_store.get_json", side_effect=ConnectionError("temporary")):
                bad = c.post("/api/company/workspace/open", json=request)
            self.assertEqual(bad.status_code, 503, bad.text)
            self.assertNotIn("X-WEOS-Workspace-Session", bad.headers)
            self.assertEqual(c.post("/api/company/workspace/open", json=request).json()["sessionToken"], token)

    def test_installed_renewal_will_not_revive_expired_rotated_or_logged_out_token(self):
        expired = self.token()
        def age(doc, session):
            return {**doc, "loginSessions": [{**item, "expiresAt": "2000-01-01T00:00:00+00:00"}
                                             for item in doc["loginSessions"]]}
        mutate_json(store.company_gst_key(self.a), "company", age)
        for token in (expired, self.token(self.b), "stale_token"):
            with self.assertRaises(PermissionError):
                store.renew_installed_workspace_session(self.a, token)
        renewed = self.token()
        with ThreadPoolExecutor(max_workers=2) as pool:
            renewal = pool.submit(store.renew_installed_workspace_session, self.a, renewed)
            revoke = pool.submit(store.revoke_workspace_session, self.a, renewed)
            revoke.result()
            try:
                renewal.result()
            except PermissionError:
                pass
        self.assertIsNone(store.gst_for_session_token(renewed))
        installed = self.token()
        store.consume_pin_reset_token(store.mint_pin_reset_token(self.a), "4321")
        with self.assertRaises(PermissionError):
            store.renew_installed_workspace_session(self.a, installed)


if __name__ == "__main__":
    unittest.main()
