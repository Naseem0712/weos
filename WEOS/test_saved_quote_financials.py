from copy import deepcopy
from unittest.mock import patch
import os
from uuid import uuid4
import pytest
from WEOS.factory import saved_quote_financials as fin, advance_costs as costs
from WEOS.db import engine
from WEOS.db.models import DurableRecord, CustomerAdvance

def test_batch_balances_sqlite(tmp_path):
    # Isolated real DB, never the live workspace.
    names=("_engine","_SessionFactory","_resolved_url","_initialised","_backend")
    old={k:getattr(engine,k) for k in names}
    company="TEST-COMPANY"
    try:
        with patch.object(engine,"resolve_database_url",lambda:(f"sqlite:///{tmp_path}/finance.db","test")),patch.dict(os.environ,{"WEOS_DATA_DIR":str(tmp_path)}):
            engine._engine=engine._SessionFactory=engine._resolved_url=None
            engine._initialised=False
            assert engine.init_db()["ok"]
            with engine.session_scope() as db:
                for pid,c,status,terms in [
                    ("P1",company,"approved",{"approvedAmount":240000,"includedGst":0,"installedAt":"2026-12-24"}),
                    ("P2",company,"draft",{}),("FOREIGN","OTHER","approved",{"approvedAmount":999000,"includedGst":0})]:
                    d=dict(projectId=pid,companyGst=c,status=status,quotationId="Q-"+pid,currency="INR",orderTerms=terms)
                    db.add(DurableRecord(key="project:"+pid,kind="project",payload=d))
                for pid,qid,amount,c in [("P1","Q-P1",150000,company),("P1","Q-P1",-1000,company),("P1","Q-OTHER",9000,company),("P1","Q-P1",50000,"OTHER"),("P2","Q-P2",2000,company)]:
                    db.add(CustomerAdvance(project_id=pid,quote_id=qid,amount=amount,company_gst=c,customer_key="fixture"))
                db.add(DurableRecord(key="order-addition:P1:a",kind="order_addition",payload={"quoteId":"Q-P1","amount":5000}))
                db.add(DurableRecord(key="order-addition:P1:b",kind="order_addition",payload={"quoteId":"Q-OTHER","amount":50000}))
            rows=[{"projectId":pid,"quotationId":"Q-"+pid,"status":st} for pid,st in [("P1","approved"),("P2","draft"),("FOREIGN","approved")]]
            data=fin.saved_quote_financials(company,rows)
            assert data["P1"]==dict(state="approved",approved=240000,adjustments=5000,payable=245000,received=149000,balance=96000,currency="INR",handedOver="2026-12-24")
            assert data["P2"]["state"]=="not-approved" and data["P2"]["received"]==2000
            assert data["FOREIGN"]["state"]=="unverified"
    finally:
        if engine._engine is not None and engine._engine is not old["_engine"]: engine._engine.dispose()
        for k,v in old.items():setattr(engine,k,v)

def test_running_profit_multiple_labour_and_closure():
    company="TEST"
    doc={"projectId":"P","quotationId":"Q","companyGst":company,"currency":"INR","status":"approved","orderTerms":{"approvedAmount":100000,"includedGst":0}}
    journal=[]
    def row(kind,**kw):
        return {"kind":kind,"id":str(uuid4()),"date":"2026-12-24",**kw}
    a,b=str(uuid4()),str(uuid4())
    d1=row("labour-deal",worker="Iron",workerId=a,scope="supply",name="Iron fabrication",amount=15000)
    d2=row("labour-deal",worker="Glass",workerId=b,scope="both",name="Glass",amount=10000)
    with patch("WEOS.factory.order_account.additions",return_value=[]):
        def result(): return costs.quote_costs(company,doc,"Q",entries=journal)
        assert result()["runningProfit"]==100000
        journal.extend([d1,d2,row("expense",name="Materials",amount=20000)])
        journal.append(row("labour-payment",worker="Iron",workerId=a,dealId=d1["id"],paymentStage="advance",amount=5000))
        x=result()
        assert (x["runningProfit"],x["profit"],x["labourDue"],x["profitState"])==(75000,55000,20000,"provisional")
        assert sorted(w["due"] for w in x["workers"])==[10000,10000]
        doc["orderTerms"]["installedAt"]="2026-12-24"
        assert not result()["canCloseProfit"]
        for deal,worker,wid in [(d1,"Iron",a),(d2,"Glass",b)]:
            journal.append(row("labour-handover",worker=worker,workerId=wid,dealId=deal["id"]))
            journal.append(row("labour-payment",worker=worker,workerId=wid,dealId=deal["id"],paymentStage="final",amount=10000))
        x=result()
        assert x["canCloseProfit"] and x["runningProfit"]==x["profit"]==55000
        journal.append(row("profit-close",closeRevenue=x["revenue"],closeCost=x["totalCost"],closeHandover=x["projectHandover"]))
        assert result()["profitState"]=="matured"
        journal.append(row("expense",name="Late freight",amount=500))
        x=result()
        assert x["profitState"]=="provisional" and x["profit"]==54500 and x["canCloseProfit"]

def test_close_requires_handover_and_reopens_on_new_entry():
    from datetime import date
    from WEOS.factory.advance_costs import AdvanceConflict
    d={"projectId":"P","quotationId":"Q","companyGst":"TEST","currency":"INR","status":"approved","orderTerms":{"approvedAmount":10000,"includedGst":0}}
    data={}
    def mutate(key,kind,edit,create):
        result=edit(deepcopy(data.get(key)),None)
        data[key]=deepcopy(result)
        return result
    def request(kind,**kw):
        return {"quoteId":"Q","requestId":str(uuid4()),"date":date.today().isoformat(),"kind":kind,"currency":"INR",**kw}
    close=request("profit-close",note="All costs confirmed")
    with patch.object(costs.durable_store,"mutate_json",side_effect=mutate),patch("WEOS.factory.order_account.additions",return_value=[]):
        with pytest.raises(AdvanceConflict):
            costs.record_entry("TEST",d,close)
        d["orderTerms"]["installedAt"]=date.today().isoformat()
        entries=costs.record_entry("TEST",d,close)
        assert costs.quote_costs("TEST",d,"Q",entries=entries)["profitState"]=="matured"
        assert costs.record_entry("TEST",d,close)==entries
        entries=costs.record_entry("TEST",d,request("expense",amount=125,name="Freight",category="transportation"))
        assert costs.quote_costs("TEST",d,"Q",entries=entries)["profitState"]=="provisional"

def test_signed_import_is_not_excluded_or_double_counted():
    p={"projectId":"P","quotationId":"Q-1","status":"approved","packageQuoteCount":1,"lineCount":0}
    doc={"projectId":"P","companyGst":"TEST","quotationId":"Q-1","status":"approved","currency":"INR","orderTerms":{"approvedAmount":12000,"includedGst":0}}
    f=fin._summarize(p,doc,[("Q-1",3000),("Q-OTHER",2000),("Any",900)],[{"quoteId":"Q-1","amount":500}], "TEST")
    assert f["payable"]==12500 and f["received"]==3000 and f["balance"]==9500 and f["unallocatedReceipts"]==900
    assert f["state"]=="approved" and "scopeReview" not in f
    p["packageQuoteCount"]=2
    assert fin._summarize(p,doc,[],[],"TEST")["scopeReview"]
    p["status"]=doc["status"]="draft"
    f=fin._summarize(p,doc,[("Q-1",3000),("Q-OTHER",2000)],[],"TEST")
    assert f["state"]=="review" and f["received"]==5000 and not f["approved"]
