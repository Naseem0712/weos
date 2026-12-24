"""Shared-screen-only mixed stock optimizer; exact for equal repeated lengths."""
import math
from collections import Counter

from WEOS.factory.fmt import money_n
from WEOS.factory.structural_catalogue import resolve_kg_per_m

MM_PER_FT=304.8

def mixed_screen_nest(batch,p,qty):
    from WEOS.factory.gate_engine import _nest_by_section
    sid=p["sectionId"]
    lengths=sorted({round(float(x),4) for x in p.get("stockLengthsMm") or [p.get("stockLengthMm")] if x and float(x)>0})
    if not lengths:
        raise ValueError(f"{p['name']}: exact stock length required")
    # Preserve the existing gate kerf + trim per individual cut.
    pieces=[(float(c["cutLengthMm"])+8,c["designId"]) for c in batch for _ in range(c["pieces"]*qty)]
    if len(pieces)>25000:
        raise ValueError("Split screen estimate into smaller quantities for stock planning")
    if any(n > lengths[-1]+1e-8 for n,_ in pieces):
        n=_nest_by_section(batch,sections={sid:p},kerf_mm=3,trim_mm=5,qty=qty)[sid]
        n.update(incomplete=True,missing=list(n.get("missing") or [])+["Oversize screen profile requires verified stock length"])
        return n
    # A full-bar rate for two lengths is ambiguous without independent price.
    unit=str(p.get("purchaseRateUnit") or "kg").lower()
    if len(lengths)>1 and unit not in ("kg","per_kg","rft","per_rft","ft","m","rm","rmt","per_m","metre","meter"):
        lengths=[float(p["stockLengthMm"])] if p.get("stockLengthMm") else lengths[-1:]
    def pack(stock):
        bars=[]
        for length,label in sorted(pieces,reverse=True):
            viable=[b for b in bars if b["remainingMm"]>=length-1e-8]
            if viable: b=min(viable,key=lambda a:a["remainingMm"])
            else:
                chosen=next((x for x in (lengths if stock=="short" else reversed(lengths)) if x>=length-1e-8))
                b={"lengthMm":chosen,"remainingMm":chosen,"cuts":[]};bars.append(b)
            b["remainingMm"]-=length;b["cuts"].append({"member":label,"lengthMm":length-8})
        for b in bars:
            consumed=b["lengthMm"]-b["remainingMm"]
            chosen=next(x for x in lengths if x>=consumed-1e-8);b["lengthMm"]=chosen;b["remainingMm"]=chosen-consumed
        return bars
    if len({n for n,_ in pieces})==1:
        need=pieces[0][0];count=len(pieces)
        # Dynamic programming by remaining equal cuts, minimising full stock length.
        caps=[(int((v+1e-8)//need),v) for v in lengths if v>=need-1e-8]
        dp=[(0,0,None)] + [(math.inf,math.inf,None)]*count
        for i in range(1,count+1):
            dp[i]=min((dp[max(0,i-cap)][0]+length,dp[max(0,i-cap)][1]+1,(cap,length)) for cap,length in caps)
        bars=[];left=count;idx=0
        while left:
            cap,length=dp[left][2];take=min(left,cap)
            bars.append({"lengthMm":length,"remainingMm":length-take*need,"cuts":[{"member":label,"lengthMm":n-8} for n,label in pieces[idx:idx+take]]});left-=take;idx+=take
        optimization="Exact identical-cut minimum purchased length"
    else:
        bars=min((pack("short"),pack("long")),key=lambda bs:(sum(b["lengthMm"] for b in bs),len(bs)))
        optimization="Best-fit estimates, shortest/longest stock candidates"
    counts=Counter(b["lengthMm"] for b in bars)
    wr=resolve_kg_per_m(p);kgm=wr.get("weightKgPerM")
    purchased=sum(b["lengthMm"] for b in bars)
    used=sum(c["cutLengthMm"]*c["pieces"]*qty for c in batch)
    used_kg=used/1000*kgm if kgm else None
    purchase_kg=purchased/1000*kgm if kgm else None
    rate=p.get("purchaseRate");missing=list(wr.get("missing") or [])
    if rate is None: missing.append(f"{p['name']}: purchase rate")
    def charge(mm,kg,n):
        if rate is None:return None
        if unit in ("kg","per_kg"):return money_n(kg*float(rate)) if kg is not None else None
        if unit in ("rft","per_rft","ft"):return money_n(mm/MM_PER_FT*float(rate))
        if unit in ("m","rm","rmt","per_m","metre","meter"):return money_n(mm/1000*float(rate))
        return money_n(n*float(rate))
    breakdown=[]
    for mm,cnt in sorted(counts.items()):
        bs=[b for b in bars if b["lengthMm"]==mm];net=sum(v["lengthMm"] for b in bs for v in b["cuts"])
        kg=cnt*mm/1000*kgm if kgm else None
        breakdown.append({"stockLengthMm":mm,"stockLengthFt":mm/MM_PER_FT,"bars":cnt,"purchaseKg":kg,"usedKg":net/1000*kgm if kgm else None,"usedM":net/1000,
                          "purchaseM":cnt*mm/1000,"purchaseAmount":charge(cnt*mm,kg,cnt)})
    base=charge(purchased,purchase_kg,len(bars))
    return {"sectionId":sid,"sectionName":p["name"],"material":p["material"],"stockLengthMm":next(iter(counts)) if len(counts)==1 else None,
            "stockLengthFt":next(iter(counts))/MM_PER_FT if len(counts)==1 else None,"bars":len(bars),"stockBreakdown":breakdown,
            "purchaseM":purchased/1000,"usedM":used/1000,"purchaseKg":purchase_kg,"usedKg":used_kg,"wastageM":(purchased-used)/1000,
            "purchaseRate":rate,"purchaseRateUnit":unit,"purchaseAmount":base,"purchase":{"amount":base,"rate":rate},"costAmount":base,
            "nest":{"bars":bars},"optimization":optimization,"missing":missing,"incomplete":bool(missing)}
