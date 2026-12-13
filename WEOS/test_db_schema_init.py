"""Regression tests for durable-store schema initialization under contention."""
from concurrent.futures import ThreadPoolExecutor
from unittest import TestCase, skipUnless
from unittest.mock import patch

from WEOS.db import engine


@skipUnless(engine.sqlalchemy_available(), "SQLAlchemy required")
class TestSchemaInit(TestCase):
    def setUp(self):
        from WEOS.db.models import Base

        self.metadata = Base.metadata
        state = patch.multiple(engine, _schema_engine=None, _initialised=False, _last_error=None)
        state.start()
        self.addCleanup(state.stop)

    def test_init_db_is_single_flight_per_engine(self):
        first, replacement = object(), object()
        current = [first]
        calls = []
        with patch.object(engine, "get_engine", lambda: current[0]), patch.object(
            self.metadata, "create_all", calls.append
        ), ThreadPoolExecutor(max_workers=12) as pool:
            results = list(pool.map(lambda _: engine.init_db(), range(50)))
            self.assertTrue(all(row["ok"] and row["initialised"] for row in results))
            self.assertEqual(calls, [first])
            current[0] = replacement
            self.assertTrue(all(pool.map(lambda _: engine.init_db()["ok"], range(50))))
        self.assertEqual(calls, [first, replacement])

    def test_init_db_retries_after_schema_failure(self):
        db = object()
        calls = []

        def create_all(target):
            calls.append(target)
            if len(calls) == 1:
                raise RuntimeError("database unavailable")

        with patch.object(engine, "get_engine", lambda: db), patch.object(
            self.metadata, "create_all", create_all
        ):
            with self.assertLogs("weos.db", level="ERROR"):
                self.assertFalse(engine.init_db()["ok"])
            self.assertFalse(engine._initialised)
            self.assertTrue(engine.init_db()["ok"])
            self.assertTrue(engine.init_db()["ok"])
        self.assertEqual(calls, [db, db])
