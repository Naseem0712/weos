"""Regression coverage for repeat migrations and opaque project references."""
from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest.mock import patch, MagicMock
from WEOS.db import engine, quote_store, durable_store


class TestMigrationHotPath(unittest.TestCase):
    def test_migration_runs_once_per_engine_and_retries_failed_transaction(self):
        db = MagicMock(); db.dialect.name = 'postgresql'
        conn = db.begin.return_value.__enter__.return_value
        sa = MagicMock(); sa.inspect.return_value.get_columns.return_value = [{'name':'company_gst'}]
        with patch.multiple(engine, _sa=sa, _legacy_migration_engines={}), patch.object(engine, 'get_engine', return_value=db):
            conn.execute.side_effect = RuntimeError('temporary')
            with self.assertRaises(RuntimeError):
                engine.ensure_legacy_columns('customer_advances', {'company_gst':'VARCHAR(40)'})
            conn.execute.side_effect = None
            with ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(lambda _:engine.ensure_legacy_columns('customer_advances', {'company_gst':'VARCHAR(40)'}), range(40)))
            self.assertEqual(db.begin.call_count, 2)
            self.assertEqual(sa.inspect.call_count, 1)
            # No ALTER for already existing database columns.
            self.assertEqual(conn.execute.call_count, 2)

    def test_durable_read_queries_once_without_redundant_probe(self):
        from unittest.mock import patch
        with patch.object(durable_store,'init_db',return_value={'ok':False}), patch.object(durable_store,'db_available',side_effect=AssertionError('redundant probe')):
            self.assertIsNone(durable_store.get_json('tenant:sample'))
            with self.assertRaises(ConnectionError):
                durable_store.get_json('tenant:sample',strict=True)
            self.assertFalse(durable_store.put_json('tenant:sample','sample',{}))


@unittest.skipUnless(engine.sqlalchemy_available(), 'SQLAlchemy required for actual SQL regression')
class TestProjectRef(unittest.TestCase):
    def test_project_number_is_resolved_without_integer_failure_or_tenant_leak(self):
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from WEOS.db.models import Base, Project, Quote
        db=create_engine('sqlite://')
        Base.metadata.create_all(db)
        Session=sessionmaker(bind=db,expire_on_commit=False)
        with Session() as s:
            p=Project(project_number='PRJ-2026-00069',name='Test')
            s.add(p); s.flush(); pid=p.id
            s.add(Quote(quote_id='safe-quote-test',project_id=pid,company_gst='TENANT-A'))
            s.commit()
        with patch.object(quote_store,'_ensure_ready'),patch.object(engine,'get_session',side_effect=Session):
            self.assertEqual(quote_store.get_project_quote('PRJ-2026-00069','TENANT-A')['quoteId'],'safe-quote-test')
            self.assertIsNone(quote_store.get_project_quote('PRJ-2026-00069','TENANT-B'))
            self.assertEqual(quote_store.get_project_quote(str(pid),'TENANT-A')['quoteId'],'safe-quote-test')
            self.assertIsNone(quote_store.get_quote_by_ref('PRJ-2026-00069'))
        db.dispose()


@unittest.skipUnless(engine.sqlalchemy_available(), 'SQLAlchemy required')
class TestLegacyRealDB(unittest.TestCase):
    def test_existing_rows_preserved_and_no_ddl_after_first_migration(self):
        from sqlalchemy import create_engine, event, inspect, text
        db=create_engine('sqlite://')
        with db.begin() as c:
            c.execute(text('CREATE TABLE customer_advances (id INTEGER PRIMARY KEY, amount FLOAT)'))
            c.execute(text('INSERT INTO customer_advances (id, amount) VALUES (1, 120.50)'))
        ddl=[]
        @event.listens_for(db, 'before_cursor_execute')
        def record(conn, cursor, statement, parameters, context, executemany):
            if statement.upper().startswith('ALTER TABLE'):
                ddl.append(statement)
        with patch.object(engine,'get_engine',return_value=db),patch.object(engine,'_legacy_migration_engines',{}):
            for _ in range(20):
                engine.ensure_legacy_columns('customer_advances', {'quote_version':'INTEGER','entry_type':'VARCHAR(20)','company_gst':'VARCHAR(40)'})
            self.assertEqual(len(ddl),3)
            self.assertEqual({col['name'] for col in inspect(db).get_columns('customer_advances')}, {'id','amount','quote_version','entry_type','company_gst'})
            with db.connect() as c:
                self.assertEqual(c.execute(text('SELECT amount FROM customer_advances WHERE id=1')).scalar_one(),120.50)
        db.dispose()
