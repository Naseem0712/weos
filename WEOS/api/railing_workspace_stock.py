"""HTTP API for one verified workspace's editable railing stock and presets."""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints, field_validator, model_validator

from WEOS.factory import railing_workspace_stock as stock
from WEOS.factory.railing_materials import RAILING_MATERIAL_CATEGORIES, LINEAR_STOCK_CATEGORIES, stock_amount_per_bom_unit

router = APIRouter(prefix="/api/railing/workspace-stock", tags=["Railing workspace stock"])

Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
PrivateMaterialId = Annotated[str, StringConstraints(pattern=r"^wrm_[0-9a-f]{32}$")]
PrivatePresetId = Annotated[str, StringConstraints(pattern=r"^wrp_[0-9a-f]{32}$")]
SelectionId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.:-]{1,128}$")]


def _number_or_blank(value: Any) -> Any:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, bool):
        raise ValueError("Enter a number, not true or false.")
    return value


Amount = Annotated[Annotated[float, Field(ge=0, le=100_000_000, allow_inf_nan=False)] | None,
                   BeforeValidator(_number_or_blank)]
Dimension = Annotated[Annotated[float, Field(ge=0, le=100_000, allow_inf_nan=False)] | None,
                      BeforeValidator(_number_or_blank)]
Percent = Annotated[Annotated[float, Field(ge=0, le=10_000, allow_inf_nan=False)] | None,
                    BeforeValidator(_number_or_blank)]


class MaterialBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: PrivateMaterialId | None = None
    name: Name
    category: str = "block"
    sizeMm: Text = ""
    widthMm: Dimension = None
    heightMm: Dimension = None
    thicknessMm: Dimension = None
    diameterMm: Dimension = None
    color: Text = "natural"
    grade: Text = ""
    mountType: Literal["side_mount", "top_mount", "base_channel", "none"] = "none"
    unit: str | None = None
    rateUnit: str | None = None
    weightUnit: str | None = None
    billableWidthMm: Dimension = None
    anchorSpacingMm: Dimension = None
    anchorsPerPiece: Annotated[int, Field(ge=0, le=20)] | None = None
    depthMm: Dimension = None
    model: Text = ""
    rate: Amount = None
    weightKgPerUnit: Amount = None
    brand: Text = ""
    partNumber: Text = ""
    remarks: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""
    status: Literal["active", "inactive", "archived"] = "active"
    availableQty: Amount = None
    stockLengthMm: Dimension = None

    @field_validator("category")
    @classmethod
    def check_category(cls, value: str) -> str:
        value = value.strip().lower().replace("-", "_").replace(" ", "_")
        if value not in RAILING_MATERIAL_CATEGORIES:
            raise ValueError("Choose a railing component category.")
        return value

    @field_validator("unit", "rateUnit", "weightUnit")
    @classmethod
    def check_unit(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        unit = {"rft": "RFT", "rmt": "RMT", "pc": "pc", "piece": "pc",
                "sqft": "sqft", "rsft": "sqft", "sqm": "sqm"}.get(value.strip().lower())
        if not unit:
            raise ValueError("Choose RFT, RMT, pc, sqft or sqm.")
        return unit

    @model_validator(mode="after")
    def check_material_basis(self) -> MaterialBody:
        linear = self.category in LINEAR_STOCK_CATEGORIES
        self.unit = self.unit or ("RFT" if linear else "pc")
        self.rateUnit = self.rateUnit or self.unit
        self.weightUnit = self.weightUnit or self.unit
        for field, unit in (("rateUnit", self.rateUnit), ("weightUnit", self.weightUnit)):
            if stock_amount_per_bom_unit(1.0, unit, "rft" if linear else "pc", self.billableWidthMm) is None:
                if linear and unit in ("sqft", "sqm"):
                    raise ValueError(f"{field}: enter a positive billable width for area pricing or weight.")
                if linear:
                    raise ValueError(f"{field}: choose a linear or area unit for this profile.")
                raise ValueError(f"{field}: choose pc for this discrete fitting.")
        if self.anchorSpacingMm is not None:
            if self.category not in {"anchor", "bottom_rail", "u_channel", "wall_connector", "block", "stud"}:
                raise ValueError("Anchor spacing applies only to anchors, bottom rails and mounting fittings.")
            if not 10 <= self.anchorSpacingMm <= 30_000:
                raise ValueError("Anchor spacing must be between 10 and 30000 mm.")
        if self.anchorsPerPiece is not None and self.category not in {"block", "ss_pillar", "stud", "wall_connector"}:
            raise ValueError("Anchors per piece applies only to discrete mounting fittings.")
        return self


class MaterialRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: SelectionId


class PresetConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rates: dict[str, Amount] = Field(default_factory=dict, max_length=30)
    materialSelections: dict[str, SelectionId | MaterialRef] = Field(default_factory=dict, max_length=20)
    colorMode: Literal["global", "per_part"] = "global"
    systemColor: Text = ""
    glassThicknessMm: Dimension = None
    glassType: Text = "clear"
    overheadPercent: Percent = None
    markupPercent: Percent = None
    mountType: Literal["", "side_mount", "top_mount", "base_channel", "none"] = ""
    manualRatePerUnit: Amount = None
    pricingMode: Text = ""
    saleUnit: Text = ""
    basis: Text = ""
    measurementBasis: Text = ""
    installation: Amount = None
    transport: Amount = None
    hardwareBrand: Text = ""
    stockTermsOverride: bool | None = None
    anchorSpacingMm: Dimension = None
    anchorSpacingFt: Dimension = None
    bottomRailStockLengthMm: Dimension = None
    handrailStockLengthMm: Dimension = None
    handrailEnds: dict[Literal["start", "end"], Literal["auto", "end_cap", "wall_connector", "none"]] | None = None
    supportSystem: Literal["block", "bracket", "continuous"] | None = None
    blocksPerGlass: Annotated[int, Field(ge=0, le=20)] | None = None
    extraBlocksAbove4Ft: Annotated[int, Field(ge=0, le=20)] | None = None
    fittingQuantities: dict[Literal["endCap", "connector90", "connector180"], Annotated[int, Field(ge=0, le=10000)]] = Field(default_factory=dict)

    @field_validator("rates", "materialSelections")
    @classmethod
    def check_map_keys(cls, value: dict) -> dict:
        if any(not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,45}", key)
               or key in {"constructor", "prototype"} for key in value):
            raise ValueError("Unrecognized railing preset field.")
        return value


class PresetBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: PrivatePresetId | None = None
    name: Name
    config: PresetConfig


def _call(operation, *args):
    if not stock.authenticated_workspace():
        raise HTTPException(401, detail="Sign in to your company workspace.")
    try:
        return operation(*args)
    except stock.StockRecordMissing:
        raise HTTPException(404, detail="Railing stock item or preset not found.") from None
    except stock.StockConflict as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    except PermissionError:
        raise HTTPException(401, detail="Sign in to your company workspace.") from None
    except Exception as exc:
        raise HTTPException(503, detail="Railing workspace stock is temporarily unavailable.") from exc


@router.get("")
def get_workspace_stock() -> dict[str, Any]:
    return _call(stock.read_stock)


@router.post("/materials")
def upsert_workspace_material(body: MaterialBody) -> dict[str, Any]:
    return {"ok": True, "material": _call(stock.save_material, body.model_dump(exclude_none=True))}


@router.post("/presets")
def upsert_workspace_preset(body: PresetBody) -> dict[str, Any]:
    return {"ok": True, "preset": _call(stock.save_preset, body.model_dump(exclude_none=True))}
