"""Private business stages. No estimates treated as approved turnover."""
from collections import defaultdict
from datetime import date, datetime, timezone, timedelta
from decimal import Decimal
import re
from WEOS.factory.order_account import money, order_date
from WEOS.factory.saved_quote_financials import saved_quote_financials
from WEOS.factory.ledger_store import CONFIRMED_STATUSES, _norm_qid, is_any_quote_id
from WEOS.factory.currency import resolve_currency
from WEOS.factory.advance_costs import tenant_workers

IST=timezone(timedelta(hours=5,minutes=30))
D0=Decimal(0)
EXCLUDED={"archived","cancelled","canceled","rejected","superseded","lost","expired","unused"}
def _test(row):
    return bool(re.search(r"\bTEST[\s_-]*ONLY\b|\bWEOS Engineering Benchmark\b",str(row.get("name") or "")+" "+str(row.get("customer") or ""),re.IGNORECASE))
def _date(x):
    try:return order_date(x)
    except (ValueError,TypeError,OverflowError):return None
def _period(now):
    m=date(now.year,now.month,1)
    prev=date(now.year-(now.month==1),12 if now.month==1 else now.month-1,1)
    y=date(now.year if now.month>=4 else now.year-1,4,1)
    return m,prev,y,date(y.year-1,4,1)
def _metric():
    return {"amount":D0,"count":0}
def _add(g,key,amount):
    g[key]["amount"]+=money(amount)
    g[key]["count"]+=1
def _group():
    return {k:_metric() for k in ("expected","running","handover","approved","received","unapprovedReceipts","receivable","currentReceivable","priorReceivable","undatedReceivable","customerCredit","labourDue","labourAgreed","labourPaid","month","lastMonth","year","lastYear")}
def _comparison(current,previous):
    now,old=current["amount"],previous["amount"]
    return {"current":float(now),"previous":float(old),"difference":float(now-old),
            "percent":round(float((now-old)/old*100),2) if old>0 else None,
            "trend":"green" if now>old else "red" if now<old else "yellow",
            "currentCount":current["count"],"previousCount":previous["count"]}
def summarize_business(rows, finance, worker_rows, *, today, advances=()):
    groups=defaultdict(_group)
    review=missing_dates=excluded=0
    review_rows=[]
    m,prev,y,py=_period(today)
    approved_rows=[]
    prior_rows=defaultdict(list)
    series=defaultdict(lambda:defaultdict(lambda:{"ordersAmount":D0,"collectionAmount":D0,"ordersCount":0,"collectionCount":0}))
    currencies_by_pid={}
    for p in rows:
        status=str(p.get("status") or "").lower()
        if status in EXCLUDED or _test(p):
            if _test(p):excluded+=1
            continue
        pid=str(p["projectId"])
        f=finance.get(pid) or {}
        if f.get("state") not in {"approved","not-approved"}:
            review+=1
            review_rows.append({"projectId":pid,"name":p.get("name"),"quoteId":p.get("quotationId"),"reason":f.get("reason") or "Order amount or source unverified"})
            if f.get("currency") and not f.get("approved") and status not in CONFIRMED_STATUSES and f.get("received"):
                _add(groups[f["currency"]],"unapprovedReceipts",f["received"])
            continue
        g=groups[f["currency"]]
        if f["state"]=="not-approved":
            try:
                value=p["totalGrand"]
                if value is None or (money(value)<=0 and p.get("lineCount")):
                    review+=1;continue
            except (KeyError,TypeError,ValueError):
                review+=1;continue
            _add(g,"expected",value)
            if f.get("received"): _add(g,"unapprovedReceipts",f["received"])
            continue
        if status not in CONFIRMED_STATUSES:
            review+=1;continue
        currency=f["currency"]
        if f.get("scopeReview"):
            review+=1
            review_rows.append({"projectId":pid,"name":p.get("name"),"quoteId":p.get("quotationId"),"reason":f["scopeReview"]})
        currencies_by_pid[pid]=(currency,_norm_qid(p.get("quotationId")))
        total,paid,bal=map(money,(f["payable"],f["received"],f["balance"]))
        approved_at=_date(f.get("approvedAt"))
        if approved_at and approved_at>today:approved_at=None
        handed=_date(f.get("handedOver"))
        completed=bool(handed and handed<=today)
        _add(g,"approved",total)
        _add(g,"handover" if completed else "running",total)
        _add(g,"received",paid)
        if bal>0:
            _add(g,"receivable",bal)
            _add(g,"undatedReceivable" if approved_at is None else "priorReceivable" if approved_at<y else "currentReceivable",bal)
            if approved_at and approved_at<y:
                prior_rows[currency].append({"projectId":pid,"name":p.get("name"),"customer":p.get("customer"),
                    "quoteId":p.get("quotationId"),"approvedAt":approved_at.isoformat(),"received":float(paid),"balance":float(bal)})
        elif bal<0:_add(g,"customerCredit",-bal)
        # Turnover is recorded at actual approval, and later site changes at
        # their own dates. Do not move old work into the current month.
        events=[(approved_at, f["approved"])]
        events.extend((_date(e.get("date")),e["amount"]) for e in f.get("adjustmentEvents",[]))
        for dt,amt in events:
            if not dt or dt>today:
                missing_dates+=1;continue
            if m<=dt<=today:_add(g,"month",amt)
            elif prev<=dt<m:_add(g,"lastMonth",amt)
            if y<=dt<=today:
                _add(g,"year",amt)
                bucket=series[currency][(dt.year,dt.month)]
                bucket["ordersAmount"]+=money(amt);bucket["ordersCount"]+=1
            elif py<=dt<y:_add(g,"lastYear",amt)
        approved_rows.append({**{k:p.get(k) for k in ("projectId","quotationId","name","customer","status","updatedAt")},
                              "orderDate":approved_at.isoformat() if approved_at else None,"amount":float(total),"advance":float(paid),
                              "balance":float(bal),"currency":f["currency"],"reason":"handed over" if completed else "running"})
    for a in advances:
        pid=str(a.get("projectId") or "")
        if pid not in currencies_by_pid:continue
        code,qid=currencies_by_pid[pid]
        aq=a.get("quoteId")
        if _norm_qid(aq)!=qid:continue
        dt=_date(a.get("paidAt") or a.get("createdAt"))
        if not dt or not y<=dt<=today:continue
        bucket=series[code][(dt.year,dt.month)]
        bucket["collectionAmount"]+=money(a["amount"]);bucket["collectionCount"]+=1
    by_pid={str(p["projectId"]):p for p in rows}
    for w in worker_rows:
        currency=w.get("currency") or "INR"
        g=groups[currency]
        for project in w.get("projects") or []:
            p=by_pid.get(str(project.get("projectId")))
            if p is not None and _test(p):continue
            # Even archived/cancelled jobs may still have an actual labour
            # liability, so do not drop them merely for commercial status.
            for key,fld in (("labourAgreed","agreed"),("labourPaid","paid"),("labourDue","due")):
                _add(g,key,project.get(fld,0))
    packed=[]
    for currency,g in sorted(groups.items()):
        item={"currency":currency}
        item.update({k:{"amount":float(v["amount"]),"count":v["count"]} for k,v in g.items() if k not in {"month","lastMonth","year","lastYear"}})
        item["monthComparison"]=_comparison(g["month"],g["lastMonth"])
        item["yearComparison"]=_comparison(g["year"],g["lastYear"])
        item["priorProjects"]=sorted(prior_rows[currency],key=lambda p:p["approvedAt"])
        item["monthlySeries"]=[]
        for i in range(12):
            year,month=(y.year+(i+3)//12,(i+3)%12+1)
            bucket=series[currency][(year,month)]
            item["monthlySeries"].append({"label":date(year,month,1).strftime("%b %y"),**{k:float(v) if isinstance(v,Decimal) else v for k,v in bucket.items()}})
        packed.append(item)
    return {"groups":packed,"reviewCount":review,"missingDateCount":missing_dates,"excludedTestCount":excluded,
            "labourStatus":"available","reviewRows":review_rows,"monthLabel":m.strftime("%b %Y"),"lastMonthLabel":prev.strftime("%b %Y"),
            "fyLabel":f"{y.year}-{str(y.year+1)[2:]}","lastFyLabel":f"{py.year}-{str(py.year+1)[2:]}",
            "approvedRows":sorted(approved_rows,key=lambda p:p["orderDate"] or "",reverse=True)[:40]}

def dashboard_business(company, rows, *, now, advances=()):
    candidates=[p for p in rows if str(p.get("status") or "").lower() not in EXCLUDED and not _test(p)]
    money_data={}
    # Bound SQL parameter and expression count; avoid opening full design files
    # or any individual quote request. Deliberately report failures, not zeros.
    for pos in range(0,len(candidates),100):
        part=candidates[pos:pos+100]
        money_data.update(saved_quote_financials(company,part,timeline=True))
    try:
        workers=tenant_workers(company)["workers"]
        labour_status="available"
    except Exception:
        workers=[];labour_status="unverified"
    result=summarize_business(rows,money_data,workers,today=now.astimezone(IST).date(),advances=[a for a in advances if str(a.get("companyGst") or "").upper() in {"", str(company).upper()}])
    result["labourStatus"]=labour_status
    if not result["groups"] and not result["reviewCount"]:
        from WEOS.factory.company_store import load_company_by_gst
        cur=resolve_currency(load_company_by_gst(company) or {})
        result["groups"]=[{"currency":cur,**{k:{"amount":0,"count":0} for k in _group() if k not in {"month","lastMonth","year","lastYear"}},
                         "monthComparison":_comparison(_metric(),_metric()),"yearComparison":_comparison(_metric(),_metric())}]
        result["labourStatus"]=labour_status
    return result
