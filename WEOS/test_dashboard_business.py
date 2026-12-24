from datetime import date
from unittest.mock import patch
from WEOS.factory.dashboard_business import summarize_business
from WEOS.factory.order_account import prepare_terms

TODAY=date(2026,12,24)
def row(pid,status="approved",**kw):
    return dict(projectId=pid,quotationId="Q-"+pid,status=status,customer="Buyer "+pid,name=pid,**kw)
def approved(amount,received,dt,*,handed=None,extra=0,currency="INR"):
    return dict(state="approved",currency=currency,approved=amount,adjustments=extra,
                payable=amount+extra,received=received,balance=amount+extra-received,approvedAt=dt,
                handedOver=handed,adjustmentEvents=[{"date":"2026-12-01","amount":extra}] if extra else [])
def test_business_stages_dates_and_liabilities():
    rows=[row("D","draft",totalGrand=50000),row("R"),row("H"),row("OLD"),row("U"),row("USD"),row("CREDIT"),row("TEST ONLY","draft",totalGrand=1000000),row("LEGACY")]
    finance={"D":dict(state="not-approved",currency="INR",received=5000),
        "R":approved(100000,50000,"2026-11-30",extra=10000),
        "H":approved(240000,150000,"2026-12-03",handed="2026-12-24"),
        "OLD":approved(75000,50000,"2026-03-10",handed="2026-03-20"),
        "U":approved(50000,25000,None),"USD":approved(1000,100,"2026-12-15",currency="USD"),
        "CREDIT":approved(10000,15000,"2026-12-06"),"LEGACY":{"state":"review"}}
    workers=[{"currency":"INR","projects":[{"projectId":"R","agreed":25000,"paid":10000,"due":15000},{"projectId":"H","agreed":10000,"paid":10000,"due":0}]},
             {"currency":"INR","projects":[{"projectId":"R","agreed":12000,"paid":2000,"due":10000},{"projectId":"TEST ONLY","agreed":100000,"paid":0,"due":100000}]}]
    payments=[{"projectId":"H","quoteId":"Q-H","amount":150000,"paidAt":"2026-12-24"},
              {"projectId":"R","quoteId":"Q-R","amount":50000,"paidAt":"2026-11-30"}, {"projectId":"D","quoteId":"Q-D","amount":5000,"paidAt":"2026-12-15"}]
    b=summarize_business(rows,finance,workers,today=TODAY,advances=payments)
    g={x["currency"]:x for x in b["groups"]};i=g["INR"]
    assert i["expected"]=={"amount":50000,"count":1} and i["unapprovedReceipts"]["amount"]==5000
    assert i["running"]["amount"]==170000 and i["handover"]["amount"]==315000
    assert i["approved"]["amount"]==485000 and i["received"]["amount"]==290000
    assert i["receivable"]["amount"]==200000
    assert i["currentReceivable"]["amount"]==150000 and i["priorReceivable"]["amount"]==25000 and i["undatedReceivable"]["amount"]==25000 and i["customerCredit"]["amount"]==5000
    assert i["priorProjects"][0]["projectId"]=="OLD"
    assert i["labourAgreed"]["amount"]==47000 and i["labourPaid"]["amount"]==22000 and i["labourDue"]["amount"]==25000
    assert i["monthComparison"]["current"]==260000 and i["monthComparison"]["previous"]==100000 and i["monthComparison"]["trend"]=="green"
    assert i["yearComparison"]["current"]==360000 and i["yearComparison"]["previous"]==75000
    assert i["monthlySeries"][8]["collectionAmount"]==150000
    assert g["USD"]["approved"]["amount"]==1000 and g["USD"]["monthComparison"]["percent"] is None
    assert b["excludedTestCount"]==1 and b["reviewCount"]==1 and b["missingDateCount"]==1
    assert all(x["projectId"] not in {"D","TEST ONLY","LEGACY"} for x in b["approvedRows"])

def test_handover_explicit_supplementary_date():
    doc={"companyGst":"TEST","lastCalculation":{"commercialBreakdown":{"grandTotal":10000,"gstAmount":0}}}
    # Preserve old order amounts, and do not require installation for supply-only handover.
    with patch("WEOS.factory.company_store.workspace_gst_percent",return_value=18):
        terms=prepare_terms(doc,{"approvedAmount":10000,"includedGst":0,"deliveredAt":"2020-01-01","handoverAt":"2020-01-02"})
        assert terms["handoverAt"]=="2020-01-02" and terms["approvedAmount"]==10000
