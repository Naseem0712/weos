"""Immutable source review sidecar; never mutate an approved/project/payment ledger."""
from decimal import Decimal
from collections.abc import Mapping
from hashlib import sha256
import json
from WEOS.db import durable_store
from WEOS.factory.package_quote import store_package_file,load_package_file
from WEOS.factory.structured_quote_import import number

def _money(v):
    raw=number(v)
    if not raw:raise ValueError("Old quotation contains unverified monetary value.")
    d=Decimal(raw)
    if d!=d.quantize(Decimal(".01")):raise ValueError("Old quotation contains sub-cent value.")
    return d

def _contract(q):
    grand=_money(q.get("totalGrand",q.get("projectValue")));taxable=_money(q.get("totalTaxable"));gst=_money(q.get("gstAmount"))
    lines=tuple(_money(it.get("amount")) for it in q.get("items") or [] if isinstance(it,Mapping))
    if not lines or taxable+gst!=grand:raise ValueError("Old quotation totals need reconciliation before enrichment.")
    return taxable,gst,grand,lines

def signature(q):
    a,b,c,rows=_contract(q)
    return sha256(json.dumps([q.get("id"),q.get("quotationId"),str(a),str(b),str(c),list(map(str,rows))],default=str).encode()).hexdigest()

def reconcile(existing,reviewed):
    old_sub,old_tax,old_total,old_lines=_contract(existing)
    details=tuple(_money(it.get("amount")) for it in reviewed.get("items") or [])
    if not details or (old_sub,old_tax,old_total)!=tuple(_money(reviewed.get(k)) for k in ("originalSubtotal","gstAmount","totalGrand")):
        raise ValueError("Source subtotal, GST and original quoted total must exactly match old record; payments and approved value untouched.")
    if sum(old_lines)!=sum(details):raise ValueError("Source item amounts do not exactly reconcile with old quote.")
    if len(old_lines)>1 and sorted(old_lines)!=sorted(details):raise ValueError("Old quote has different itemized amounts; review manually. No old record changed.")
    if str(existing.get("gstMode") or "")!=str(reviewed.get("gstMode") or ""):raise ValueError("Original and saved GST treatment differ; review manually.")

def _key(scope,project_id,quote_id):
    return "outside-source-enrichment:"+sha256(json.dumps([scope,project_id,quote_id]).encode()).hexdigest()

def get_enrichment(scope,project_id,existing):
    data=durable_store.get_json(_key(scope,project_id,existing["id"]),strict=True)
    if data is None:return None
    if data.get("scope")!=scope or data.get("projectId")!=project_id or data.get("quoteId")!=existing["id"]:raise RuntimeError("Source belongs to another workspace.")
    if data.get("originalSignature")!=signature(existing):raise ValueError("Old quote changed after source review. Reconcile before printing.")
    return data

def save_enrichment(scope,project_id,existing,reviewed,raw,filename,content_type):
    reconcile(existing,reviewed)
    previous=get_enrichment(scope,project_id,existing)
    if previous:
        old=previous["review"]["structuredImport"];new=reviewed["structuredImport"]
        if (old["sourceHash"],old["sourceSheet"])==(new["sourceHash"],new["sourceSheet"]):return previous
        raise ValueError("A different reviewed source already exists. Existing source not changed.")
    key=_key(scope,project_id,existing["id"]);source=None
    for prior in existing.get("attachments") or []:
        if not isinstance(prior,Mapping) or not prior.get("id"):continue
        try:old_raw,_,_=load_package_file(project_id,existing["id"],prior["id"])
        except Exception:continue
        if old_raw is not None and sha256(old_raw).hexdigest()==reviewed["structuredImport"]["sourceHash"]:source=dict(prior);break
    if source is None:source=store_package_file(project_id=project_id,quote_id=existing["id"],raw=raw,filename=filename,content_type=content_type)
    entry={"scope":scope,"projectId":project_id,"quoteId":existing["id"],"originalSignature":signature(existing),"review":reviewed,"sourceAttachment":source}
    def save(old,_):
        if old is not None:
            old_meta=old["review"]["structuredImport"];new=reviewed["structuredImport"]
            if old.get("originalSignature")==entry["originalSignature"] and (old_meta["sourceHash"],old_meta["sourceSheet"])==(new["sourceHash"],new["sourceSheet"]):return old
            raise ValueError("A reviewed source already exists. Refresh before retrying.")
        return entry
    return durable_store.mutate_json(key,"outside-source-enrichment",save,create=True)

def presentation_quote(scope,project_id,existing):
    if existing.get("structuredImport"):return dict(existing)
    record=get_enrichment(scope,project_id,existing)
    if not record:return dict(existing)
    reviewed=record["review"]
    return {**existing,"sourceQuotationReference":reviewed.get("quotationId"),"description":reviewed.get("description"),
            "terms":reviewed.get("terms"),"originalSubtotal":existing["totalTaxable"],"items":reviewed["items"],
            "structuredImport":reviewed["structuredImport"],"enrichedOriginal":True,"sourceAttachment":record["sourceAttachment"]}
