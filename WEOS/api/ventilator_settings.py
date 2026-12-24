"""Authenticated vendor-owned ventilator defaults; root installs this router."""
from typing import Annotated
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter()


class VentilatorDefaults(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    sectionSeries: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")
    minimumBillingSqft: float = Field(ge=0, le=10000)
    rates: dict[str, Annotated[float, Field(ge=0)]] = Field(default_factory=dict, max_length=11)
    glassRates: dict[str, Annotated[float, Field(gt=0)]] | None = Field(default=None, max_length=1)
    handleRates: dict[str, Annotated[float, Field(gt=0)]] | None = Field(default=None, max_length=1)


@router.get("/api/company/ventilator-defaults")
def get_ventilator_defaults(request: Request):
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.ventilator_catalogue import read_defaults
    return read_defaults(require_company_gst(request))


@router.put("/api/company/ventilator-defaults")
def put_ventilator_defaults(body: VentilatorDefaults, request: Request):
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.ventilator_catalogue import save_defaults
    gst = require_company_gst(request)
    try:
        return save_defaults(gst, body.model_dump())
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(422, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc

class FoldingDefaults(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    hardwarePackagePerLeaf: float = Field(gt=0)


@router.get("/api/company/folding-defaults")
def get_folding_defaults(request: Request):
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.folding_policy import read_folding_defaults
    return read_folding_defaults(require_company_gst(request))


@router.put("/api/company/folding-defaults")
def put_folding_defaults(body: FoldingDefaults, request: Request):
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.folding_policy import save_folding_defaults
    try:
        return save_folding_defaults(require_company_gst(request), body.hardwarePackagePerLeaf)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc
