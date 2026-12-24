from unittest import TestCase
from unittest.mock import patch
from time import perf_counter, sleep
from WEOS.factory.quote_copy import _recent_copy_documents, _from_saved_projects
from WEOS.factory.project_store import _project_db_key
from WEOS.factory.quote_item_snapshot import freeze_project_lines

class QuoteCopyBatchTests(TestCase):
    def setUp(self):
        self.gst="TENANTA"
        self.ids=[f"PRJ-{n}" for n in range(25)]
        self.items=[{"projectId":i} for i in self.ids]
        self.records={_project_db_key(i):{"projectId":i,"companyGst":self.gst,"status":"draft",
                        "description":"Actual description for verified aluminium windows",
                        "terms":"Actual saved company terms for delivery and fitting",
                        "lines":[{"product":"25mm_prestige","description":"Original saved text for aluminium windows"}]} for i in self.ids}

    def test_one_query_and_no_mutating_project_loader(self):
        # An index with a foreign or archived record must never leak their copy.
        self.records[_project_db_key(self.ids[0])]["companyGst"]="TENANTB"
        self.records[_project_db_key(self.ids[1])]["status"]="archived"
        with patch("WEOS.factory.project_store.list_projects",return_value=self.items), \
             patch("WEOS.db.durable_store.get_json_many",return_value=self.records) as batch, \
             patch("WEOS.factory.project_store.load_project", side_effect=AssertionError("mutating load")), \
             patch("WEOS.factory.project_store.save_project", side_effect=AssertionError("unexpected write")):
            docs=list(_recent_copy_documents(self.gst))
        self.assertEqual(len(docs),23)
        batch.assert_called_once_with([_project_db_key(i) for i in self.ids])
        self.assertEqual(docs[0][0],self.ids[2])

    def test_suggestions_match_copy_with_no_full_project_open(self):
        with patch("WEOS.factory.project_store.list_projects",return_value=self.items), \
             patch("WEOS.db.durable_store.get_json_many",return_value=self.records):
            desc, terms = _from_saved_projects(["window"], [], self.gst)
        self.assertTrue(any("Original saved text" in row["text"] for row in desc))
        self.assertTrue(any("Actual saved company terms" in row["text"] for row in terms))

    def test_snapshot_alias_regenerates_on_server_without_loss(self):
        line={"lineId":"L1","product":"25mm_prestige","width":1000,"height":1000,"qty":1}
        baseline=freeze_project_lines([line])[0]
        compact=dict(baseline)
        compact.pop("item_snapshot")
        result=freeze_project_lines([compact])[0]
        self.assertEqual(result["itemSnapshot"], result["item_snapshot"])
        self.assertEqual(result["itemSnapshot"]["product_id"],baseline["itemSnapshot"]["product_id"])
