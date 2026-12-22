"""Audited, explicit bill-to correction on one approved WEOS order.

Do not call the ordinary save_project path: it deliberately prohibits changing
approved identities. The dedicated transaction changes identity only; the
financial contract, approval, quote ID, stock, share URL and attachments stay
unchanged. It moves only receipts already linked to this exact project/quote.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
import logging
import os
import tempfile

from sqlalchemy import select, update

from WEOS.db.engine import init_db, session_scope
from WEOS.db.models import CustomerAdvance, DurableRecord
from WEOS.factory.company_index import index_key
from WEOS.factory.customer_store import (
    _empty, _slug, _account_phone, customer_key as profile_key, profile_path,
)
from WEOS.factory.ledger_store import CONFIRMED_STATUSES, customer_key as receipt_key
from WEOS.factory.project_store import (
    _belongs_to_company, _project_db_key, _stamp_quote_identity, project_path,
    ensure_projects_dir,
)

log = logging.getLogger(__name__)
FIELDS = ("name", "customer", "architectContact")


class CorrectionConflict(ValueError):
    pass


def _canonical(value):
    return " ".join(str(value or "").strip().split()).casefold()


def _atomic_cache(path, doc):
    """Refresh a disposable cache only after durable transaction committed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".identity-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(doc, f, indent=2, ensure_ascii=False)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def correct_approved_identity(project_id: str, *, company_gst: str,
                              expected_revision: str, expected_customer: str,
                              expected_quote_id: str, customer: str,
                              name: str, architect: str, reason: str,
                              confirm: str) -> dict:
    gst = str(company_gst or "").strip().upper()
    pid = str(project_id or "").strip()
    customer, name, architect, reason = (str(x or "").strip() for x in (customer, name, architect, reason))
    if not gst or not pid:
        raise PermissionError("Company and project must be selected.")
    if confirm != "CORRECT BILL-TO":
        raise PermissionError("Type CORRECT BILL-TO to confirm this identity correction.")
    if not customer or not name or not reason or not expected_revision or not expected_quote_id:
        raise CorrectionConflict("Corrected customer, project title, reason and current quote revision are required.")
    if not any(c.isalpha() for c in customer) or len(customer) > 120 or len(name) > 120 or len(architect)>120 or len(reason)>500:
        raise CorrectionConflict("Invalid customer, title, contact or reason.")
    if len(receipt_key(customer)) > 200:
        raise CorrectionConflict("Customer name is too long.")
    if not init_db().get("ok"):
        raise RuntimeError("Durable storage unavailable; nothing was changed.")
    key = _project_db_key(pid)
    with session_scope() as s:
        # Mirrors lock_payment_project; SQLite serializes writes and PostgreSQL
        # holds the same project row lock as advance creation/deletion.
        if s.get_bind().dialect.name == "sqlite":
            s.execute(update(DurableRecord).where(DurableRecord.key == key).values(key=DurableRecord.key))
        row = s.scalar(select(DurableRecord).where(DurableRecord.key == key).with_for_update())
        old = deepcopy(row.payload) if row is not None and isinstance(row.payload, dict) else None
        if not old or not _belongs_to_company(old, gst, include_unscoped=False) or str(old.get("projectId"))!=pid:
            raise FileNotFoundError("Project not found")
        qid = str(old.get("quotationId") or "")
        if str(old.get("status") or "").lower() not in CONFIRMED_STATUSES:
            raise CorrectionConflict("Only an approved, non-cancelled order can use this correction.")
        if (old.get("updatedAt") != expected_revision or old.get("customer") != expected_customer
                or qid != expected_quote_id):
            raise CorrectionConflict("Order changed. Reopen and review its current details before correcting.")
        updated = deepcopy(old)
        updated.update(name=name, customer=customer, architectContact=architect)
        if all(old.get(k) == updated.get(k) for k in FIELDS):
            raise CorrectionConflict("The proposed identity is unchanged.")
        # Customer profile of the corrected bill-to is scoped to this company.
        # Reuse it instead of creating another profile; refuse name/phone/GST
        # clashes rather than silently merging separate businesses.
        pkey = profile_key(customer, gst)
        profrow = s.scalar(select(DurableRecord).where(DurableRecord.key == pkey).with_for_update())
        profile = deepcopy(profrow.payload) if profrow is not None and isinstance(profrow.payload, dict) else _empty(customer)
        if profrow is not None and (not _belongs_to_company(profile, gst, include_unscoped=False)
                or _canonical(profile.get("name")) != _canonical(customer)):
            raise CorrectionConflict("Corrected customer name conflicts with an existing profile.")
        for pfield, dfield, normalize in (("phone","customerMobile",_account_phone),
                                         ("gstNo","customerGst",lambda x: str(x or "").strip().upper()),
                                         ("email","customerEmail",_canonical)):
            a,b=normalize(profile.get(pfield)),normalize(old.get(dfield))
            if a and b and a!=b:
                raise CorrectionConflict("Corrected customer profile has different contact/GST details. Resolve it explicitly before moving this order.")
        # Preserve original profile/address etc. Existing target profile is not
        # overwritten apart from the owner-confirmed contact person's name.
        for pfield,dfield in (("phone","customerMobile"),("address","customerAddress"),
                              ("gstNo","customerGst"),("email","customerEmail")):
            if not profile.get(pfield) and old.get(dfield): profile[pfield]=old[dfield]
        now=datetime.now(timezone.utc).isoformat()
        profile.update(name=customer,slug=_slug(customer),companyGst=gst,contactPerson=architect,updatedAt=now)
        # No migration of unallocated, other-project or cross-tenant money.
        # Old records with no company are included only when explicitly bound
        # to this project and quote; refuse ambiguous linkage for manual review.
        receipts = list(s.scalars(select(CustomerAdvance).where(CustomerAdvance.project_id == pid).with_for_update()))
        moved=[]
        for receipt in receipts:
            rg=str(receipt.company_gst or "").strip().upper()
            if rg and rg != gst: continue
            if str(receipt.quote_id or "").strip().upper() != qid.strip().upper():
                raise CorrectionConflict("A payment on this order has ambiguous quote linkage. Review it before correcting identity.")
            if receipt.customer_key not in {receipt_key(old.get("customer") or ""),receipt_key(customer)}:
                raise CorrectionConflict("A payment on this order belongs to another customer. Review it before correcting identity.")
            moved.append(receipt.id)
            receipt.customer_key=receipt_key(customer)
            receipt.customer_name=customer
            # Amount, mode, reference, note, date, quote version, ID and scope remain untouched.
        # Project + index + target profile + receipt reassignment in one commit.
        # Existing index money and quote summaries are not recalculated.
        ikey=index_key(gst)
        irow=s.scalar(select(DurableRecord).where(DurableRecord.key==ikey).with_for_update())
        idx=deepcopy(irow.payload) if irow is not None and isinstance(irow.payload,dict) else None
        if not idx or idx.get("gstNo")!=gst or not isinstance(idx.get("projects"),list):
            raise CorrectionConflict("Company project index unavailable. Refresh workspace before correcting identity.")
        matches=[p for p in idx["projects"] if str(p.get("projectId"))==pid]
        if len(matches)!=1 or matches[0].get("companyGst")!=gst or matches[0].get("quotationId")!=qid:
            raise CorrectionConflict("Project index needs reconciliation. Refresh workspace before correcting identity.")
        matches[0].update(name=name,customer=customer,updatedAt=now)
        customers=idx.get("customers") or []
        idx["customers"]=[c for c in customers if _canonical(c.get("name"))!=_canonical(customer)]
        idx["customers"].append({"name":customer,"slug":profile["slug"],"phone":profile.get("phone") or "",
            "email":profile.get("email") or "","gstNo":profile.get("gstNo") or "","companyGst":gst,"updatedAt":now})
        idx["updatedAt"]=now
        irow.payload=idx
        if profrow is None:
            s.add(DurableRecord(key=pkey,kind="customer",payload=profile))
        else:
            profrow.payload=profile
        history=list(old.get("identityCorrections") or [])
        history.append({"at":now,"reason":reason,"actor":"authenticated company workspace",
                        "previous":{k:old.get(k) for k in FIELDS},"corrected":{k:updated.get(k) for k in FIELDS},
                        "receiptIds":moved,"quoteId":qid,"version":old.get("version")})
        updated["identityCorrections"]=history
        updated["updatedAt"]=now
        _stamp_quote_identity(updated)
        row.payload=updated
        # Ensure every constraint check and write succeeds before any cache mutation.
        s.flush()
    # Cache is not an alternative write path. Durable data always wins for
    # approved documents, including when another replica has a stale cache.
    try:
        ensure_projects_dir()
        _atomic_cache(project_path(pid),updated)
        _atomic_cache(profile_path(customer,gst),profile)
    except Exception:
        log.exception("Identity correction committed; cache refresh failed")
    return {"ok":True,"projectId":pid,"quotationId":qid,"customer":customer,
            "name":name,"architectContact":architect,"updatedAt":now,"receiptsUpdated":len(moved)}
