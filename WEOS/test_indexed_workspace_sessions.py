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


if __name__ == "__main__":
    unittest.main()
