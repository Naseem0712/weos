from unittest import TestCase
from unittest.mock import patch
from copy import deepcopy
from WEOS.factory.customer_markup_history import suggestions, customer_markup_history, _identity, product_key
from WEOS.factory.ventilator_engine import compute_ventilator

GST = "COMPANYTEST"
def make_doc(pid, phone="9999999999", name="Synthetic Buyer", company=GST, date="2026-05-01", lines=None, status="active"):
    return dict(projectId=pid, quotationId=pid, customer=name, customerMobile=phone,
                companyGst=company, createdAt=date, status=status, lines=lines or [])

def line(product="p", series="s", pct=25, rate=100, **extra):
    return dict(product=product, sectionSeries=series, quoteMarkupPct=pct, sellingRate=rate, saleUnit="sqft", **extra)

class CustomerMarkupTests(TestCase):
    def test_latest_per_product_even_when_dimensions_differ(self):
        docs=[make_doc("old",lines=[line(pct=30),line("other","s",pct=42)]),
              make_doc("recent",date="2026-06-01",lines=[line(pct=0,width=2000),line(pct=35,width=500),line("p","other",pct=20)])]
        orig=deepcopy(docs)
        out=suggestions(docs, _identity(docs[0]))["items"]
        self.assertEqual([(r["product"],r["series"],r["markup"]) for r in out],
                         [("p","s",0),("p","s",35),("p","other",20),("other","s",42)])
        self.assertEqual(orig,docs)

    def test_manual_price_never_guesses_markup_and_keeps_older_explicit(self):
        old=make_doc("old",lines=[line(pct=25)])
        newer=make_doc("recent",date="2026-07-01",lines=[line(pct=None,rate=200)])
        rows=suggestions([old,newer],_identity(old))["items"]
        self.assertEqual([r["markup"] for r in rows],[None,25])
        self.assertEqual([r["rate"] for r in rows],[200,100])

    def test_customer_collision_and_current_quote_exclusion(self):
        a=make_doc("a",lines=[line()])
        b=make_doc("b",phone="8888888888",lines=[line(pct=99)])
        self.assertTrue(suggestions([a,b],("", "", "synthetic buyer"))["ambiguous"])
        self.assertEqual(suggestions([a,b],_identity(a),exclude_project="a")["items"],[])
        self.assertEqual(suggestions([a,b],_identity(a))["items"][0]["markup"],25)

    def test_ignores_test_cancelled_and_archived(self):
        a=make_doc("a",lines=[line(cancelled=True)])
        b=make_doc("b",lines=[line()],status="archived")
        c=make_doc("c",name="WEOS Engineering Benchmark",lines=[line()])
        self.assertFalse(suggestions([a,b,c],_identity(a))["items"])

    def test_tenant_rechecked_and_batch_bounded(self):
        docs=[make_doc(str(i),lines=[line()]) for i in range(51)]
        docs[-1]["companyGst"]="OTHER"
        from WEOS.factory.project_store import _project_db_key
        data={_project_db_key(d["projectId"]):d for d in docs}
        with patch("WEOS.factory.company_index.query_projects",return_value={"items":docs}), patch("WEOS.db.durable_store.get_json_many",side_effect=lambda keys:{k:data[k] for k in keys}) as read:
            out=customer_markup_history(GST,"Synthetic Buyer","9999999999","")
            self.assertEqual(read.call_count,3)
            self.assertTrue(all(len(c.args[0])<=25 for c in read.call_args_list))
            self.assertFalse(any(r["quoteId"]=="50" for r in out["items"]))

    def test_gate_and_shower_variants_are_not_interchangeable(self):
        self.assertNotEqual(product_key(line("gates_privacy","",options={"gate":{"bayType":"fixed_louvers","frameSectionId":"al_rect_1"}})),
                            product_key(line("gates_privacy","",options={"gate":{"bayType":"fixed_louvers","frameSectionId":"ms_shs_1"}})))
        self.assertNotEqual(product_key(line("shower_partition","",options={"shower":{"frameKind":"profile"}})),
                            product_key(line("shower_partition","",options={"shower":{"frameKind":"frameless"}})))

    def test_vent_markup_actual_cost_and_hold(self):
        cfg=dict(widthMm=900,heightMm=1000,qty=2,saleUnit="opening",markupPercent=25,rates=dict(
                 glassPerSqft=300,outerPerRft=100,sashPerRft=100,mullionPerRft=100,handlePerPc=250,hingePerPc=100,louverPerSqft=200,fanOpeningPerPc=100))
        q=compute_ventilator(cfg)
        self.assertAlmostEqual(q["sellingTotal"],q["bomTotal"]*2*1.25,delta=.03)
        cfg["rates"]["glassPerSqft"]=0
        with self.assertRaisesRegex(ValueError,"incomplete"):
            compute_ventilator(cfg)

    def test_route_requires_workspace_and_never_caches(self):
        from fastapi import HTTPException, Response
        from WEOS.api.server import api_customer_markup_history
        with patch("WEOS.factory.company_workspace.require_company_gst",side_effect=HTTPException(401,"Login required")), patch("WEOS.factory.customer_markup_history.customer_markup_history") as history:
            with self.assertRaises(HTTPException):
                api_customer_markup_history(None,Response(),customer="Synthetic Buyer")
            history.assert_not_called()
        with patch("WEOS.factory.company_workspace.require_company_gst",return_value=GST), patch("WEOS.factory.customer_markup_history.customer_markup_history",return_value={"items":[]}) as history:
            response=Response()
            api_customer_markup_history(None,response,customer="Synthetic Buyer")
            history.assert_called_once_with(GST,"Synthetic Buyer","","","")
            self.assertEqual(response.headers["cache-control"],"private, no-store")
