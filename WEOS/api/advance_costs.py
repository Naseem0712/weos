"""Workspace-only Advance accounting endpoints."""
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, StringConstraints

from WEOS.factory import advance_costs as costing

router = APIRouter()
MoneyInput = Annotated[str, StringConstraints(max_length=36)] | StrictFloat | StrictInt


class AdvanceExpenseItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=200)
    amount: MoneyInput


class AdvanceCostEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quoteId: str = Field(min_length=1, max_length=120)
    requestId: str = Field(pattern=r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    currency: str | None = Field(default=None, pattern=r"^[A-Za-z]{3}$")
    kind: Literal["expense","labour-deal","labour-payment","overhead","extra-income","revenue-deduction"]
    category: str = Field("", max_length=80)
    name: str = Field("", max_length=200)
    amount: MoneyInput | None = None
    worker: str = Field("", max_length=160)
    area: MoneyInput | None = None
    rate: MoneyInput | None = None
    scope: Literal["supply","installation","both"] | None = None
    installer: str = Field("", max_length=160)
    note: str = Field("", max_length=1000)
    dealId: str | None = Field(default=None, max_length=36)
    items: list[AdvanceExpenseItem] | None = Field(default=None, max_length=50)


def _invoke(call):
    try:
        return call()
    except costing.AdvanceConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        # Never turn an unavailable expense ledger into an apparent zero expense or profit.
        import logging
        logging.getLogger(__name__).warning("Private Advance storage unavailable: %s", type(exc).__name__)
        raise HTTPException(503, "Advance ledger temporarily unavailable. Check your connection and retry.") from None


@router.get("/api/projects/{project_id}/advance-costs")
def get_project_advance_costs(project_id: str, request: Request,
                              quoteId: str = Query(..., min_length=1,max_length=120)):
    from WEOS.api.server import _require_owned_project
    company, doc = _require_owned_project(project_id, request)
    return _invoke(lambda: costing.quote_costs(company, doc, quoteId))


@router.post("/api/projects/{project_id}/advance-costs")
def add_project_advance_cost(project_id: str, request: Request, body: AdvanceCostEntry):
    from WEOS.api.server import _require_owned_project
    company, doc = _require_owned_project(project_id, request)
    def save():
        entries = costing.record_entry(company, doc, body.model_dump())
        return costing.quote_costs(company, doc, body.quoteId, entries=entries)
    return _invoke(save)


@router.get("/api/advance-costs/workers")
def get_advance_worker_accounts(request: Request):
    from WEOS.factory.company_workspace import require_company_gst
    company = require_company_gst(request)
    return _invoke(lambda: costing.tenant_workers(company))
