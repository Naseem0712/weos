"""WEOS FastAPI V2 — Manufacturing Operating System API.

Exact project routes for websites + ERP frontend.
Engines are never duplicated — always call factory pipeline.
"""

from __future__ import annotations

from collections import OrderedDict
from threading import Lock
from time import monotonic

import json
import logging
import os
import platform
import re
import sys
from collections.abc import Mapping
from typing import Any, Literal

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from WEOS import TAGLINE, __version__, BUILD_REVISION
from WEOS.factory.tenant_catalogue import memoize_export_catalogue_reads
from WEOS.factory.woodenmax_gate_preview import WoodenMaxGatePreviewBody
from WEOS.factory.woodenmax_telescopic import WoodenMaxTelescopicPreviewBody, WoodenMaxTelescopicDesignBody
from WEOS.factory.woodenmax_cnc_louver_estimate import CNCRatesUnavailable, WoodenMaxCNCLouverEstimateBody, woodenmax_cnc_louver_estimate
from WEOS.factory.woodenmax_louver_gate_estimate import (
    LouverGeometryUnavailable, WoodenMaxLouverGateEstimateBody, woodenmax_louver_gate_estimate,
)
from WEOS.factory.woodenmax_swing_estimate import SwingRatesUnavailable, WoodenMaxSwingEstimateBody, woodenmax_swing_estimate
from WEOS.api.calculate import build_api_response, get_product_detail, products_catalog
from WEOS.api.domain_access import BlockRailwayDomainsMiddleware
from WEOS.factory.formula import (
    DEFAULT_QTY_FORMULA_BY_UNIT,
    FORMULA_VARIABLE_HELP,
    MATERIAL_UNITS,
)
from WEOS.factory.import_engine import import_bytes
from WEOS.factory.pdf_engine import build_customer_pdf_bytes, build_factory_pdf_bytes
from WEOS.factory.product_admin import create_product, delete_product, get_admin_product, update_product
from WEOS.factory.project_engine import calculate_project
from WEOS.factory.project_store import (
    archive_project,
    dashboard_stats,
    delete_project,
    duplicate_project,
    empty_project,
    list_projects,
    load_project,
    project_history,
    redo_project,
    restore_project,
    save_project,
    undo_project,
)
from WEOS.factory.svg_export import render_svg_string
from WEOS.factory.pipeline import generate_job
from WEOS.factory.template_store import (
    BRANDS,
    create_template,
    delete_template,
    list_templates,
    load_template,
    save_template,
)
from WEOS.paths import PACKAGE_ROOT, WORKSPACE_ROOT, data_dir, website_dir

WEBSITE_DIR = website_dir()

_log = logging.getLogger("weos.api")
if _log.level == logging.NOTSET:
    _log.setLevel(logging.INFO)

app = FastAPI(
    title="CutList API",
    description="CutList — Design • Calculate • Manufacture • Quote",
    version=__version__,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "X-Quote-Profile-Warnings", "X-Quote-Scan-Status"],
)
app.add_middleware(BlockRailwayDomainsMiddleware)


@app.middleware("http")
async def bind_workspace(request: Request, call_next):
    from starlette.concurrency import run_in_threadpool
    from WEOS.factory.company_store import gst_for_session_token
    from WEOS.factory.railing_workspace_stock import verified_stock_workspace
    from WEOS.factory.tenant_catalogue import http_request, vendor_gst

    from WEOS.api.workspace_boundary import is_public_api

    path = request.url.path.rstrip("/") or "/"
    anonymous_only = (path == "/api/cutlist/demo"
                      or path.startswith(("/api/public/woodenmax/", "/api/public/v1/"))
                      or path == "/api/public/package-quote"
                      or (path.startswith("/api/public/package-quote/") and path != "/api/public/package-quote/save"))
    token = None if anonymous_only else request.headers.get("X-WEOS-Session")
    if not anonymous_only and not token and request.method in {"GET", "HEAD"}:
        token = request.cookies.get("weos_workspace")
    gst = await run_in_threadpool(gst_for_session_token, token) if token else None
    public_window_path = request.url.path.rstrip("/") in {
        "/api/public/woodenmax/domal-preview",
        "/api/public/woodenmax/window-options",
        "/api/public/woodenmax/window-preview",
        "/api/public/woodenmax/minimul-preview",
        "/api/public/woodenmax/gate-preview",
    }
    scope = vendor_gst.set(None if public_window_path else gst)
    request_scope = http_request.set(True)
    write = request.method in {"POST", "PUT", "PATCH", "DELETE"}
    project_parts = path.strip("/").split("/")
    project_route = path == "/api/projects" or path.startswith("/api/projects/")
    project_id = project_parts[2] if project_route and len(project_parts) > 2 else None
    if project_id in {"import", "import-pack"} or (request.method == "POST" and path == "/api/projects/reuse-canvas"):
        project_id = None
    private_resource = not is_public_api(request.method, path)
    shared_edit = write and path.startswith((
        "/api/sections/", "/api/structural/sections/", "/api/profiles/import-hardware", "/api/glass/library",
        "/api/hardware/library", "/api/railing/materials", "/api/templates",
    ))
    unavailable_edit = (write and (
        path in {
            "/api/profiles/consolidate",
            "/api/glass/seed", "/api/glass/sync-products", "/api/hardware/seed",
            "/api/railing/materials/seed", "/api/commercial/defaults",
            "/api/commercial/apply-glass-defaults",
        }
    )) or (
        path.startswith(("/api/quotes", "/api/auth/login"))
    )
    # Private stock may never be read on a public quote/scan path, even if the
    # customer renderer temporarily chooses the project owner's catalogue.
    rail_stock_scope = verified_stock_workspace.set(
        gst if path.startswith("/api/") and not path.startswith("/api/public/") else None
    )
    try:
        if unavailable_edit:
            return JSONResponse({"detail": "Shared catalogue maintenance requires an operator."}, status_code=403)
        if path.startswith(("/q/", "/scan/", "/api/public/quote/")):
            gate = await run_in_threadpool(_customer_qr_gate, request)
            if gate is not None:
                return gate
        if (private_resource or shared_edit) and not gst:
            return JSONResponse({"detail": "Sign in to your company workspace."}, status_code=401,
                                headers={"Cache-Control": "private, no-store"})
        if project_id:
            from WEOS.factory.project_store import _belongs_to_company

            try:
                project = await run_in_threadpool(load_project, project_id)
            except FileNotFoundError:
                project = None
            if not project or not _belongs_to_company(project, gst, include_unscoped=False):
                return JSONResponse({"detail": "Project not found"}, status_code=404)
        response = await call_next(request)
        if path.startswith(("/q/", "/scan/", "/api/public/quote/")):
            response.headers.update(_PUBLIC_QUOTE_HEADERS)
        if gst and path.startswith("/api/"):
            response.headers["Cache-Control"] = "private, no-store"
            if 200 <= response.status_code < 300:
                from WEOS.factory.platform_usage import is_meaningful_use, owner_gst, record_workspace_day
                from WEOS.factory.platform_vendor_activity import output_kind
                if path.startswith("/api/quote/customer-pdf-jobs/"):
                    meaningful = request.method == "GET" and response.status_code == 200
                    output = "quotePdfs" if meaningful else None
                else:
                    meaningful = is_meaningful_use(request.method, path)
                    output = output_kind(request.method, path)
                if owner_gst() and (meaningful or output):
                    from starlette.background import BackgroundTasks

                    def log_usage() -> None:
                        try:
                            if meaningful:
                                record_workspace_day(gst)
                            from WEOS.factory.platform_vendor_activity import record
                            record(gst, "work", output=output)
                        except Exception:
                            _log.warning("CutList daily activity could not be written.")

                    tasks = BackgroundTasks()
                    if response.background is not None:
                        tasks.add_task(response.background)
                    tasks.add_task(log_usage)
                    response.background = tasks
        return response
    finally:
        verified_stock_workspace.reset(rail_stock_scope)
        vendor_gst.reset(scope)
        http_request.reset(request_scope)


@app.get("/api/platform/usage")
def api_platform_usage():
    """Platform-owner session only. A company header or query never grants access."""
    from WEOS.factory.platform_usage import owner_gst, usage_summary
    from WEOS.factory.tenant_catalogue import vendor_gst

    owner = owner_gst()
    if not owner or vendor_gst.get() != owner:
        raise HTTPException(status_code=404, detail="Not found")
    try:
        return usage_summary()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Usage data is temporarily unavailable") from exc


@app.get("/api/platform/public-tool-usage")
def api_platform_public_tool_usage(days: int = Query(30, ge=1, le=30)):
    """Anonymous aggregate report, restricted to the existing platform-owner session."""
    from WEOS.factory.platform_usage import owner_gst
    from WEOS.factory.tenant_catalogue import vendor_gst
    from WEOS.factory.public_tool_usage import summary

    owner = owner_gst()
    if not owner or vendor_gst.get() != owner:
        raise HTTPException(status_code=404, detail="Not found")
    try:
        return summary(days=days)
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Public tool usage is temporarily unavailable") from exc


def _owner_public_tool_report(period, start, end, traffic, channel):
    from WEOS.factory.platform_usage import owner_gst
    from WEOS.factory.tenant_catalogue import vendor_gst
    from WEOS.factory.public_tool_report import build_report
    owner=owner_gst()
    if not owner or vendor_gst.get()!=owner:
        raise HTTPException(status_code=404,detail="Not found")
    try:
        report = build_report(period,start,end,traffic,channel)
        # Release engineering benchmark is a separately labelled, checked-in
        # aggregate measured in an isolated test environment. It is not counted
        # as live production telemetry or customer activity.
        from pathlib import Path
        benchmark_file = Path(__file__).resolve().parents[1] / "factory" / "public_release_benchmark.json"
        if benchmark_file.is_file():
            report["releaseBenchmark"] = json.loads(benchmark_file.read_text(encoding="utf-8"))
        return report
    except ValueError as exc:
        raise HTTPException(status_code=422,detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503,detail="Public tool report temporarily unavailable") from exc


@app.get("/api/platform/public-tool-report")
def api_platform_public_tool_report(period: str = Query("last30",max_length=16), start: str | None = Query(None,max_length=10),
        end: str | None = Query(None,max_length=10), traffic: str = Query("all",max_length=10), channel: str = Query("all",max_length=8)):
    return JSONResponse(_owner_public_tool_report(period,start,end,traffic,channel),headers={"Cache-Control":"private, no-store"})


@app.get("/api/platform/public-tool-report/export")
def api_platform_public_tool_report_export(format: Literal["pdf","xlsx"], period: str = Query("last30",max_length=16),
        start: str | None = Query(None,max_length=10), end: str | None = Query(None,max_length=10),
        traffic: str = Query("all",max_length=10), channel: str = Query("all",max_length=8)):
    report=_owner_public_tool_report(period,start,end,traffic,channel)
    try:
        from WEOS.factory.public_tool_report_export import render_pdf,render_xlsx
        content=render_pdf(report) if format=="pdf" else render_xlsx(report)
    except Exception as exc:
        raise HTTPException(status_code=503,detail="Report export temporarily unavailable") from exc
    mime="application/pdf" if format=="pdf" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    filename=f'WEOS-MCP-API-{report["startDate"]}-to-{report["endDate"]}.{format}'
    return Response(content,media_type=mime,headers={"Cache-Control":"private, no-store",
        "Content-Disposition":f'attachment; filename="{filename}"',"X-Content-Type-Options":"nosniff"})


@app.post("/api/platform/public-tool-test-token")
def api_platform_public_tool_test_token(kind: Literal["internal", "external"] = "internal"):
    """Owner-only, temporary credential; grants no workspace or pricing access."""
    from WEOS.factory.platform_usage import owner_gst
    from WEOS.factory.tenant_catalogue import vendor_gst
    from WEOS.factory.public_tool_usage import issue_test_credential
    owner = owner_gst()
    if not owner or vendor_gst.get() != owner:
        raise HTTPException(status_code=404, detail="Not found")
    try:
        return JSONResponse(issue_test_credential(kind), headers={"Cache-Control": "private, no-store"})
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Test credential temporarily unavailable") from exc


from WEOS.factory.approved_quote_guard import ApprovedQuoteConflict


@app.exception_handler(ApprovedQuoteConflict)
async def _weos_locked_quote(_request: Request, exc: ApprovedQuoteConflict) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, status_code=409)


@app.exception_handler(Exception)
async def _weos_unhandled_exception(request: Request, exc: Exception) -> JSONResponse:
    """Log the full traceback for any unhandled error so production 500s on
    Railway are diagnosable (uvicorn shows this in the deploy logs)."""
    _log.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal Server Error", "path": request.url.path},
    )


class CalculateRequest(BaseModel):
    product: str = "29mm_sliding"
    profile: str | None = None
    width: float
    height: float
    glass: str = "5mm_clear"
    colour: str = "white"
    handle: str = "standard"
    includeQuote: bool = True
    includePdf: bool = False
    includeSvg: bool = True
    includePng: bool = False
    includeJson: bool = True
    includeBom: bool = True
    includeDxf: bool = False
    persist: bool = False


class CartLine(BaseModel):
    model_config = {"extra": "allow"}

    lineId: str | None = None
    product: str = "29mm_sliding"
    width: float
    height: float
    qty: int = 1
    glass: str = "5mm_clear"
    colour: str = "white"
    handle: str = "standard"
    category: str | None = None
    sectionSeries: str | None = None
    saleUnit: str | None = "sqft"
    sellingRate: float | None = None
    description: str | None = None
    terms: str | None = None
    partitions: list[dict[str, Any]] | None = None
    mesh: bool | None = None
    trackCount: float | None = None
    glassShutters: int | None = None
    meshShutters: int | None = None
    fixShutters: Any = None
    opening: str | None = None
    openingSide: str | None = None
    openingExplicit: bool | None = None
    system: str | None = None
    foldLeft: int | None = None
    foldRight: int | None = None
    sectionSizes: dict[str, Any] | None = None
    handleFinish: str | None = None
    handleStyle: str | None = None
    handleLevel: float | None = None
    handleOverrides: dict[str, Any] | None = None
    grid: dict[str, Any] | None = None
    handleName: str | None = None
    meshName: str | None = None
    powderCoatName: str | None = None
    productType: str | None = None
    casementPanels: list[dict[str, Any]] | None = None
    casementLayout: dict[str, Any] | None = None
    sashOverlapMm: float | None = None
    mullionGapMm: float | None = None
    shower: dict[str, Any] | None = None
    options: dict[str, Any] | None = None


class WindowServiceRatesBody(BaseModel):
    labourPerSft: float = Field(ge=0, allow_inf_nan=False, strict=True)
    installationPerSft: float = Field(ge=0, allow_inf_nan=False, strict=True)


class LivePriceRequest(BaseModel):
    windowServiceRates: WindowServiceRatesBody | None = None
    model_config = {"extra": "allow"}

    product: str = "29mm_sliding"
    width: float = 1440
    height: float = 1800
    qty: int = 1
    glass: str = "5mm_clear"
    colour: str = "white"
    handle: str = "standard"
    handleStyle: str | None = None
    sectionSeries: str | None = None
    saleUnit: str | None = "sqft"
    sellingRate: float | None = None
    customer: str | None = None
    description: str | None = None
    lookupSavedRate: bool = True
    partitions: list[dict[str, Any]] | None = None
    mesh: bool | None = None
    trackCount: float | None = None
    productType: str | None = None
    system: str | None = None
    handleOverrides: dict[str, Any] | None = None
    casementPanels: list[dict[str, Any]] | None = None
    casementLayout: dict[str, Any] | None = None
    sashOverlapMm: float | None = None
    mullionGapMm: float | None = None
    shower: dict[str, Any] | None = None
    options: dict[str, Any] | None = None


class CustomerRateBody(BaseModel):
    customer: str
    product: str
    sellingRate: float
    saleUnit: str = "sqft"
    sectionSeries: str | None = None
    notes: str | None = None


class MaterialWeightBody(BaseModel):
    material: str = "aluminium_section"
    formulaKey: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)


class ProjectCreate(BaseModel):
    model_config = {"extra": "allow"}

    name: str = "Untitled Project"
    customer: str = ""
    status: str = "draft"
    # dicts — CartLine validation was dropping railing/shower/vent (missing width etc).
    # list[Any] so leftover line-id strings do not 422; _coerce_cart_lines resolves them.
    lines: list[Any] = Field(default_factory=list)
    # Bill-to (from Project Setup — mobile/name identify the customer) + quote text.
    customerMobile: str | None = None
    customerAddress: str | None = None
    customerEmail: str | None = None
    customerGst: str | None = None
    architectContact: str | None = Field(default=None, max_length=120)
    description: str | None = None
    terms: str | None = None
    quotationId: str | None = None
    companyGst: str | None = None
    packageQuotes: list[Any] | None = None
    masterJobId: str | None = None
    quoteKind: str | None = None
    quoteDiscount: dict[str, Any] | None = None
    quoteCharges: dict[str, Any] | None = None


class ProjectUpdate(BaseModel):
    model_config = {"extra": "allow"}

    name: str | None = None
    customer: str | None = None
    status: str | None = None
    lines: list[Any] | None = None
    customerMobile: str | None = None
    customerAddress: str | None = None
    customerEmail: str | None = None
    customerGst: str | None = None
    architectContact: str | None = Field(default=None, max_length=120)
    description: str | None = None
    terms: str | None = None
    quotationId: str | None = None
    companyGst: str | None = None
    packageQuotes: list[Any] | None = None
    masterJobId: str | None = None
    quoteKind: str | None = None
    quoteDiscount: dict[str, Any] | None = None
    quoteCharges: dict[str, Any] | None = None
    issueOfflineDraft: bool = False


class PackageQuoteBody(BaseModel):
    model_config = {"extra": "allow"}

    id: str | None = None
    quotationId: str | None = None
    gstMode: str | None = "exclude"
    gstPercent: float | None = 18
    note: str | None = None
    items: list[Any] = Field(default_factory=list)
    attachments: list[Any] | None = None


class ProjectCalculateOpts(BaseModel):
    model_config = {"extra": "allow"}
    optimize: bool = True
    quotationId: str | None = None
    lines: list[Any] | None = None
    persist: bool = True


class PdfExportBody(BaseModel):
    """In-memory cart snapshot for Quote PDF — do not rely on a stale saved project."""

    model_config = {"extra": "allow"}

    lines: list[Any] | None = None
    customer: str | None = None
    name: str | None = None
    customerMobile: str | None = None
    customerAddress: str | None = None
    customerEmail: str | None = None
    customerGst: str | None = None
    architectContact: str | None = Field(default=None, max_length=120)
    description: str | None = None
    terms: str | None = None
    quotationId: str | None = None
    companyGst: str | None = None
    brand: str | None = None
    templateId: str | None = None
    persist: bool = False


class CartPdfExportBody(PdfExportBody):
    """Render current cart contents without creating or updating a quote."""

    sourceProjectId: str | None = None
    sourceProjectRevision: str | None = None
    includeQuoteQr: bool | None = None
    pdfPriceDisplay: str = "rate"
    pdfLineUnits: dict[str, str] | None = Field(default=None, max_length=500)
    quoteDiscount: dict[str, Any] | None = None
    quoteCharges: dict[str, Any] | None = None
    cartQuoteGroups: list[Any] | None = None
    activeQuoteGroup: str | None = None


class PreviewRequest(BaseModel):
    model_config = {"extra": "allow"}

    product: str = "29mm_sliding"
    width: float = 1440
    height: float = 1800
    qty: int = 1
    colour: str = "white"
    cadPreview: bool = False
    frameMaterial: str | None = None
    glass: str = "5mm_clear"
    handle: str = "standard"
    partitions: list[dict[str, Any]] | None = None
    mesh: bool | None = None
    trackCount: float | None = None
    glassShutters: int | None = None
    meshShutters: int | None = None
    fixShutters: Any = None
    opening: str | None = None
    openingSide: str | None = None
    openingExplicit: bool | None = None
    system: str | None = None
    foldLeft: int | None = None
    foldRight: int | None = None
    sectionSizes: dict[str, Any] | None = None
    handleFinish: str | None = None
    handleStyle: str | None = None
    options: dict[str, Any] | None = None
    handleLevel: float | None = None
    handleOverrides: dict[str, Any] | None = None
    handleName: str | None = None
    meshName: str | None = None
    powderCoatName: str | None = None
    sectionSeries: str | None = None
    grid: Any = None
    railing: dict[str, Any] | None = None
    shower: dict[str, Any] | None = None
    ventilator: dict[str, Any] | None = None
    gate: dict[str, Any] | None = None
    productType: str | None = None
    category: str | None = None
    panelFill: dict[str, Any] | None = None
    features: list[dict[str, Any]] | None = None
    casementPanels: list[dict[str, Any]] | None = None
    casementLayout: dict[str, Any] | None = None
    sashOverlapMm: float | None = None
    mullionGapMm: float | None = None
    hingeQty: int | None = None
    sideSwingOpenHw: str | None = None
    topShape: str | None = None
    curveRiseMm: float | None = None


class ProductAdminBody(BaseModel):
    id: str | None = None
    displayName: str | None = None
    productType: str | None = None
    category: str | None = None
    units: str | None = None
    version: int | None = None
    status: str | None = None
    description: str | None = None
    tagline: str | None = None
    warranty: str | None = None
    heroImage: str | None = None
    gallery: list[str] | None = None
    sectionDrawings: list[str] | None = None
    specifications: dict[str, Any] | None = None
    materials: list[dict[str, Any]] | None = None
    formulas: dict[str, Any] | None = None
    pdfLayout: dict[str, Any] | None = None
    brand: str | None = None
    rules: dict[str, Any] | None = None
    catalogue: dict[str, Any] | None = None
    sectionSeries: str | None = None
    linkedProductId: str | None = None
    setup: dict[str, Any] | None = None
    fabricationInputs: dict[str, Any] | None = None
    syncHardware: bool = True
    bumpVersion: bool = True
    manualRatePerOpening: float | None = None


class CompanyBody(BaseModel):
    taxId: str | None = Field(None, max_length=80)
    companyName: str | None = None
    address: str | None = None
    website: str | None = None
    gstNo: str | None = None
    phone: str | None = None
    email: str | None = None
    tagline: str | None = None
    state: str | None = None
    stateCode: str | None = None
    pan: str | None = None
    bankDetails: str | None = None
    cin: str | None = None
    terms: str | None = None
    pdfBrand: str | None = None
    currency: str | None = None
    quoteWorkType: str | None = None
    deletePin: str | None = None
    loginPin: str | None = None
    oldLoginPin: str | None = None
    clearDeletePin: bool = False
    clearLoginPin: bool = False


class FollowUpBody(BaseModel):
    channel: str
    note: str | None = None


class CustomerProfileBody(BaseModel):
    name: str | None = None
    address: str | None = None
    gstNo: str | None = None
    phone: str | None = None
    email: str | None = None
    contactPerson: str | None = None
    state: str | None = None
    stateCode: str | None = None
    site: str | None = None
    notes: str | None = None
    companyGst: str | None = None


class AdvanceBody(BaseModel):
    amount: float
    paymentMode: str | None = "cash"
    reference: str | None = None
    note: str | None = None
    projectId: str | None = None
    quoteId: str | None = None
    quoteVersion: int | None = None
    paidAt: str | None = None
    customerName: str | None = None
    entryType: str | None = None  # advance | refund
    approveQuote: bool | None = None  # ledger checkbox; omit = approve on advance


class OrderTermsBody(BaseModel):
    approvedAmount: float | None = None
    includedGst: float | None = None
    percentages: list[float] | None = None
    deliveryDays: list[int] | None = None
    deliveryPaymentTiming: str | None = None
    deliveryAnchor: str | None = None
    installationDays: list[int] | None = None
    manufacturingAt: str | None = None
    deliveredAt: str | None = None
    installedAt: str | None = None
    handoverAt: str | None = None


class OrderAdjustmentBody(BaseModel):
    requestId: str
    quoteId: str = Field(min_length=1, max_length=120)
    kind: Literal["charge", "deduction"]
    reason: str = Field(min_length=1, max_length=120)
    amount: str = Field(min_length=1, max_length=16)


class OrderAdditionBody(BaseModel):
    requestId: str
    productType: str
    size: str
    qty: float
    rate: float
    date: str
    note: str = ""


class QuoteDecisionTarget(BaseModel):
    expectedCustomer: str | None = None
    expectedQuoteId: str | None = None
    expectedUpdatedAt: str | None = None


def _check_quote_decision_target(doc: Mapping[str, Any], body: QuoteDecisionTarget) -> None:
    if all(field is None for field in (body.expectedCustomer, body.expectedQuoteId, body.expectedUpdatedAt)):
        return  # Existing explicitly addressed API integrations.
    owner = str(doc.get("customer") or "").strip()
    quote_id = str(doc.get("quotationId") or doc.get("quoteNumber") or doc.get("projectId") or "")
    if (not owner or owner != body.expectedCustomer or quote_id != body.expectedQuoteId
            or str(doc.get("updatedAt") or "") != body.expectedUpdatedAt):
        raise HTTPException(409, detail="The saved quote changed. Close approval and reopen the intended quote.")


class QuoteApproveBody(QuoteDecisionTarget):
    orderTerms: OrderTermsBody | None = None
    quoteVersion: int | None = None
    note: str | None = None


class ProjectStatusBody(BaseModel):
    status: str


class QuoteRejectBody(QuoteDecisionTarget):
    confirm: bool = False
    note: str | None = None


class QuoteDeleteBody(BaseModel):
    gstNo: str | None = None
    pin: str | None = None
    confirm: str | None = None
    hard: bool = True


class PackUpdateBody(BaseModel):
    text: str
    date: str | None = None
    gstNo: str | None = None


class TemplateBody(BaseModel):
    model_config = {"extra": "allow"}

    id: str | None = None
    brand: str | None = None
    kind: str | None = None
    name: str | None = None
    pageSize: str = "A4"
    layoutStyle: str | None = None
    branding: dict[str, Any] | None = None
    blocks: list[dict[str, Any]] | None = None


class TemplatePreviewRequest(BaseModel):
    templateId: str | None = None
    brand: str = "woodenmax"
    kind: str = "customer"
    projectId: str | None = None
    template: dict[str, Any] | None = None


class ProductBuilderPublishBody(BaseModel):
    overwrite: bool = False


class SizeCompareBody(BaseModel):
    small: dict[str, Any]
    large: dict[str, Any]
    seriesId: str | None = None
    productType: str | None = None
    profilesUsed: list[Any] = Field(default_factory=list)
    jointTypes: list[Any] = Field(default_factory=list)
    designWhy: str = ""
    saveObservation: bool = True


class TeachUploadBody(BaseModel):
    seriesId: str | None = None
    productType: str | None = None
    profilesUsed: list[Any] = Field(default_factory=list)
    jointTypes: list[Any] = Field(default_factory=list)
    designWhy: str = ""
    sizes: list[dict[str, Any]] = Field(default_factory=list)
    source: dict[str, Any] = Field(default_factory=dict)


class ConflictSaveBody(BaseModel):
    rule: dict[str, Any] = Field(default_factory=dict)
    asApproved: bool = False
    approvedBy: str = "admin"


class CompatibilitySaveBody(BaseModel):
    rule: dict[str, Any] = Field(default_factory=dict)
    asApproved: bool = False
    approvedBy: str = "admin"


class GlassSpecBody(BaseModel):
    model_config = {"extra": "allow"}

    id: str | None = None
    name: str | None = None
    makeup: str = "single"
    thicknessMm: float | None = None
    overallMm: float | None = None
    glass1Mm: float | None = None
    glass2Mm: float | None = None
    airGapMm: float | None = None
    pvbMm: float | None = None
    glass3Mm: float | None = None
    colour: str = "clear"
    brand: str = ""
    toughened: bool = False
    rate: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    rateUnit: str = "sqft"
    fillGas: Literal["air", "argon"] | None = None
    argon: bool | None = None
    densityKgPerM3: float = 2500.0
    status: str = "active"


class GlassComputeBody(BaseModel):
    spec: dict[str, Any] = Field(default_factory=dict)
    clearWidthMm: float = 650
    clearHeightMm: float = 1700
    glassRules: dict[str, Any] | None = None
    qty: float = 1.0
    interlockLeft: bool = False
    interlockRight: bool = False


class GlassSizeBody(BaseModel):
    clearWidthMm: float
    clearHeightMm: float
    glassRules: dict[str, Any] | None = None
    insertion: dict[str, Any] | None = None
    interlockLeft: bool = False
    interlockRight: bool = False
    label: str = "glass"


class RailingMaterialBody(BaseModel):
    model_config = {"extra": "allow"}

    id: str | None = None
    name: str
    category: str = "block"
    sizeMm: str = ""
    widthMm: float | None = None
    heightMm: float | None = None
    thicknessMm: float | None = None
    diameterMm: float | None = None
    color: str = "natural"
    grade: str = ""
    mountType: str = "none"
    unit: str = "pc"
    rate: float | None = None
    weightKgPerUnit: float | None = None
    brand: str = ""
    remarks: str = ""
    status: str = "active"


class HardwareItemBody(BaseModel):
    model_config = {"extra": "allow"}

    id: str | None = None
    name: str
    category: str = "accessory"
    brand: str = ""
    origin: str = ""  # indian → HIVIC · imported → CMECH · ette → ETTE
    partNumber: str = ""
    unit: str = "PC"
    rate: float | None = None
    weightKg: float | None = None
    weightCapacityKg: float | None = None
    supplier: str = ""
    compatibleProducts: list[str] = Field(default_factory=list)
    compatibleSeries: list[str] = Field(default_factory=list)
    remarks: str = ""
    status: str = "active"
    editableRate: bool = True


class HardwareRulesApplyBody(BaseModel):
    rules: list[dict[str, Any]] = Field(default_factory=list)
    context: dict[str, Any] = Field(default_factory=dict)
    leafWeightsKg: list[float] = Field(default_factory=list)


def _pdf_filename(quote_no: Any, customer: Any, project_id: str, kind: str, project_name: Any = None) -> str:
    from WEOS.factory.export_names import export_stem

    party = str(customer or "").strip()
    if party == "—":
        party = ""
    return export_stem(kind, customer=party, number=quote_no or project_id,
                       fallback=project_name or project_id) + ".pdf"


def _pdf_disposition(disposition: str, name: str) -> str:
    from WEOS.factory.export_names import export_disposition

    return export_disposition(disposition, name)


def _public_base_url(request: Request | None) -> str:
    """Absolute base URL for QR/share links. Prefers explicit env, then Railway
    public domain, then the incoming request base URL (proxy-aware)."""
    env = (os.environ.get("WEOS_PUBLIC_BASE_URL") or "").strip()
    if env:
        return env.rstrip("/")
    dom = (os.environ.get("RAILWAY_PUBLIC_DOMAIN") or "").strip()
    if dom:
        if not dom.startswith("http://") and not dom.startswith("https://"):
            dom = "https://" + dom
        return dom.rstrip("/")
    if request is not None:
        try:
            return str(request.base_url).rstrip("/")
        except Exception:
            return ""
    return ""


def _coerce_cart_lines(
    raw: Any, existing: Any = None, *, keep_preview_svg: bool = False
) -> list[dict[str, Any]]:
    """Keep every cart row. Saves strip giant preview.svg; Quote PDF keeps it.

    Frontend must send full line dicts. If a slot is accidentally a line-id string,
    resolve it from existing project lines instead of dropping the row or 422-ing.
    """
    by_id: dict[str, dict[str, Any]] = {}
    for prev_ln in existing or []:
        if not isinstance(prev_ln, Mapping):
            continue
        d0 = dict(prev_ln)
        for key in ("lineId", "id"):
            lid = str(d0.get(key) or "").strip()
            if lid:
                by_id[lid] = d0
    out: list[dict[str, Any]] = []
    for ln in raw or []:
        if isinstance(ln, str):
            hit = by_id.get(ln.strip())
            if not hit:
                _log.warning("Dropped cart line id with no matching object: %s", ln)
                continue
            d = dict(hit)
        elif isinstance(ln, Mapping):
            d = dict(ln)
        else:
            continue
        prev = d.get("preview")
        if isinstance(prev, Mapping):
            p = dict(prev)
            if not keep_preview_svg:
                p.pop("svg", None)
                p.pop("pdfSvg", None)
            d["preview"] = p
        if not d.get("product") and d.get("productId"):
            d["product"] = d.get("productId")
        out.append(d)
    return out


def _merge_calc_lines(doc_lines: list[Any], calc_lines: list[Any], *, customer_pdf: bool = False) -> list[dict[str, Any]]:
    """Keep every cart row — overlay calculated prices/specs by lineId or index."""
    if not doc_lines:
        return [dict(ln) for ln in calc_lines if isinstance(ln, Mapping)]
    if not calc_lines:
        return [dict(ln) for ln in doc_lines if isinstance(ln, Mapping)]
    calc_by_id: dict[str, dict[str, Any]] = {}
    for ln in calc_lines:
        if not isinstance(ln, Mapping):
            continue
        lid = str(ln.get("lineId") or ln.get("id") or "").strip()
        if lid:
            calc_by_id[lid] = dict(ln)
    merged: list[dict[str, Any]] = []
    for i, raw in enumerate(doc_lines):
        if not isinstance(raw, Mapping):
            continue
        src = dict(raw)
        lid = str(src.get("lineId") or src.get("id") or "").strip()
        hit = calc_by_id.get(lid) if lid else None
        if hit is None and i < len(calc_lines) and isinstance(calc_lines[i], Mapping):
            cand = calc_lines[i]
            cand_id = str(cand.get("lineId") or cand.get("id") or "").strip()
            if not lid or not cand_id or cand_id == lid:
                hit = dict(cand)
        if hit:
            out = dict(hit)
            for key in ("designPhoto", "locationName", "positionName", "description"):
                if src.get(key) and not out.get(key):
                    out[key] = src[key]
            if customer_pdf:
                source_options = src.get("options") or {}
                # The latest engine may leave a legacy line unpriced or strip
                # the saved configuration. Retain user-entered quote inputs.
                for key in ("sellingRate", "saleUnit", "system", "sectionSeries",
                            "trackCount", "glassShutters", "casementLayout", "partitions", "opening"):
                    value = src.get(key)
                    if value not in (None, ""):
                        out[key] = value
                if isinstance(source_options, Mapping):
                    calculated_options = out.get("options") if isinstance(out.get("options"), Mapping) else {}
                    out["options"] = {**calculated_options, **source_options}
                out["pdfHardwareSelections"] = {
                    key: src.get(key) or source_options.get(key)
                    for key in ("hardwareType", "handleName", "hardwareColour", "hardwareColor",
                                "handleFinish", "handleColour", "hardwareBrand", "handleBrand")
                    if src.get(key) or source_options.get(key)
                }
                if src.get("sellingRate") not in (None, ""):
                    out["pdfSellingRate"] = src["sellingRate"]
                if src.get("sectionSpecs"):
                    out["pdfSavedSectionSpecs"] = src["sectionSpecs"]
                if src.get("fixedPanelProfileId"):
                    out["fixedPanelProfileId"] = src["fixedPanelProfileId"]
            merged.append(out)
        else:
            merged.append(src)
    if len(merged) < len(calc_lines):
        seen = {str(ln.get("lineId") or ln.get("id") or "") for ln in merged}
        for ln in calc_lines:
            if not isinstance(ln, Mapping):
                continue
            lid = str(ln.get("lineId") or ln.get("id") or "").strip()
            if lid and lid in seen:
                continue
            merged.append(dict(ln))
            if lid:
                seen.add(lid)
    return merged


def _pdf_response(project_id: str, kind: str, *args: Any, **kwargs: Any) -> Response:
    from WEOS.factory.company_store import normalise_gstin
    from WEOS.factory.tenant_catalogue import vendor_gst

    doc = load_project(project_id)
    if doc.get("offlineUnissued"):
        raise HTTPException(409, detail="Add a real bill-to and use Save Quote before exporting this draft.")
    scope = vendor_gst.set(normalise_gstin(doc.get("companyGst")) or None)
    try:
        return _render_project_pdf(doc, project_id, kind, *args, **kwargs)
    finally:
        vendor_gst.reset(scope)


@memoize_export_catalogue_reads
def _render_project_pdf(
    doc: dict[str, Any],
    project_id: str,
    kind: str,
    brand: str | None = None,
    template_id: str | None = None,
    *,
    request: Request | None = None,
    inline: bool = False,
    overlay: dict[str, Any] | None = None,
    scanner: bool = False,
    read_only: bool = False,
    unpublished: bool = False,
    include_quote_qr: bool = True,
) -> Response:
    if scanner:
        from WEOS.factory.quote_line_versions import presentation_doc
        doc = presentation_doc(doc)
    if overlay:
        # PDF must print the live cart payload, not a stale autosave snapshot.
        if overlay.get("lines") is not None:
            overlay_lines = _coerce_cart_lines(
                overlay["lines"], existing=doc.get("lines"), keep_preview_svg=True
            )
            # Empty overlay must not wipe a saved cart. Non-empty overlay is the live cart (incl. deletes).
            if overlay_lines:
                doc["lines"] = overlay_lines
        for _fld in (
            "customer",
            "name",
            "customerMobile",
            "customerAddress",
            "customerEmail",
            "customerGst",
            "description",
            "terms",
            "quotationId",
            "companyGst",
            "cartQuoteGroups",
            "activeQuoteGroup",
        ):
            if kind == "customer" and _fld in {
                "customer", "customerMobile", "customerAddress", "customerEmail", "customerGst", "quotationId", "companyGst",
            }:
                continue
            if overlay.get(_fld) is not None:
                # Live cart may still carry the HTML placeholder "WEOS Project".
                # Never let that clobber a real Project Setup name already on the quote.
                if _fld == "name":
                    from WEOS.factory.pdf_engine import is_placeholder_project_name

                    incoming = str(overlay.get("name") or "").strip()
                    existing = str(doc.get("name") or "").strip()
                    if is_placeholder_project_name(incoming) and existing and not is_placeholder_project_name(existing):
                        continue
                doc[_fld] = overlay[_fld]
        # Customer export persists the same live design in lastPdfExport below;
        # avoid a duplicate write before PDF generation so the button responds faster.
        if not read_only and kind == "factory" and overlay.get("persist") and overlay.get("lines") is not None:
            try:
                save_project(doc, action="pdf-flush")
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            except Exception:
                _log.exception("pdf-flush save failed for %s; continuing with in-memory lines", project_id)
    outside_packages=list(doc.get("packageQuotes") or []) if kind=="customer" else []
    if outside_packages and not any(isinstance(row,Mapping) and not row.get("cancelled") and not row.get("isCancelled") for row in doc.get("lines") or []):
        pdf=_render_outside_pdf(doc,outside_packages,request=request,include_quote_qr=include_quote_qr and not unpublished)
        name=_pdf_filename(doc.get("quotationId"),doc.get("customer"),project_id,kind,doc.get("name"))
        return Response(content=pdf,media_type="application/pdf",headers={"Content-Disposition":_pdf_disposition("inline" if inline else "attachment",name),
            "Cache-Control":"private,no-store","X-Quote-Profile-Warnings":"0"})
    src_n = len(doc.get("lines") or [])
    calc_start = monotonic()
    try:
        # Customer PDF does not need factory cut/glass nesting — that was a multi-second wait.
        result = calculate_project(
            doc,
            optimize=(kind == "factory"),
            include_preview=False,
        )
        calc_lines = list(result.get("lines") or [])
        merged_lines = _merge_calc_lines(list(doc.get("lines") or []), calc_lines, customer_pdf=kind == "customer")
        if src_n and len(merged_lines) < src_n:
            _log.warning(
                "PDF merge returned %s lines, cart had %s — keeping raw cart rows",
                len(merged_lines),
                src_n,
            )
            merged_lines = [dict(ln) for ln in (doc.get("lines") or []) if isinstance(ln, Mapping)]
        elif src_n and len(merged_lines) != src_n:
            _log.warning(
                "PDF line count after merge: cart=%s calc=%s merged=%s",
                src_n,
                len(calc_lines),
                len(merged_lines),
            )
        result["lines"] = merged_lines
    except Exception:
        # Never 500 the export because a calculation edge-case failed — log the
        # real traceback and still print the live cart lines.
        _log.exception("calculate_project failed for %s during %s PDF export", project_id, kind)
        result = {"lines": list(doc.get("lines") or []), "combined": {}, "price": {}}
    calc_ms = (monotonic() - calc_start) * 1000
    if not unpublished:
        try:
            from WEOS.factory.quote_line_versions import stamp_change_flags

            stamp_change_flags(doc)
        except Exception:
            _log.debug("quote change flags skipped for %s", project_id, exc_info=True)
    created_at = doc.get("createdAt")
    updated_at = doc.get("updatedAt")
    version = int(doc.get("version") or 1)
    # Bill-to identity: mobile OR name identifies the customer (name optional).
    cust_name = (doc.get("customer") or "").strip()
    cust_mobile = (doc.get("customerMobile") or "").strip()
    bill_to = cust_name or cust_mobile or "—"
    from WEOS.factory.pdf_engine import project_print_name

    payload = {
        **result,
        "projectId": project_id,
        "customer": bill_to,
        "name": project_print_name({"name": doc.get("name"), "projectName": (overlay or {}).get("projectName")}),
        "brand": brand or doc.get("brand") or ("marqt" if kind == "customer" else ""),
        "templateId": template_id,
        "pdfPriceDisplay": "unit" if kind == "customer" and doc.get("pdfPriceDisplay") == "unit" else "rate",
        "pdfLineUnits": (doc.get("pdfLineUnits") or {}) if kind == "customer" else {},
        "createdAt": created_at,
        "updatedAt": updated_at,
        "version": version,
        "status": doc.get("status"),
        "quotationId": doc.get("quotationId") or doc.get("quoteNumber") or doc.get("quoteId"),
        "quoteNumber": doc.get("quotationId") or doc.get("quoteNumber") or doc.get("quoteId"),
        "companyGst": doc.get("companyGst"),
        # Per-quote description + terms (terms override the company default).
        "description": doc.get("description"),
        "terms": doc.get("terms"),
        "quoteCharges": doc.get("quoteCharges") or {},
        "cartQuoteGroups": doc.get("cartQuoteGroups") or [],
        "activeQuoteGroup": doc.get("activeQuoteGroup"),
        # Absolute base + stable ref so the PDF QR opens the quote from the DB.
        "publicBaseUrl": _public_base_url(request),
        "quoteRef": doc.get("quotationId") or doc.get("quoteNumber") or doc.get("quoteId") or project_id,
        "unpublishedQuote": unpublished or not include_quote_qr,
        "removedLines": list(doc.get("removedLines") or []),
    }
    if kind == "factory":
        # Print only the selected job's address; never substitute another
        # customer profile, company address, or an older bill-to.
        payload["customerAddress"] = doc.get("customerAddress")
        payload["orderNumber"] = doc.get("orderNumber") or doc.get("orderNo")
        payload["orderDate"] = doc.get("orderDate") or doc.get("approvedAt")

    try:
        from WEOS.factory.quote_line_versions import line_key

        flagged: dict[str, str] = {}
        for ln in doc.get("lines") or []:
            if isinstance(ln, dict) and ln.get("changeFlag"):
                flagged[line_key(ln)] = str(ln.get("changeFlag"))
                if ln.get("lineId"):
                    flagged[str(ln.get("lineId"))] = str(ln.get("changeFlag"))
        for ln in payload.get("lines") or []:
            if not isinstance(ln, dict):
                continue
            flag = ln.get("changeFlag") or flagged.get(str(ln.get("lineId") or "")) or flagged.get(line_key(ln))
            if flag:
                ln["changeFlag"] = flag
    except Exception:
        _log.debug("pdf change-flag copy skipped for %s", project_id, exc_info=True)
    try:
        from WEOS.factory.company_store import company_branding, displayed_gst, load_company, load_company_by_gst

        gst = str(doc.get("companyGst") or "").strip()
        co = (load_company_by_gst(gst) if gst else None) or {}
        if not read_only and not co:
            co = load_company() or {}
        branding = company_branding(gst=gst or None) if (co or not read_only) else {}
        if co:
            payload["company"] = {
                "companyName": co.get("companyName") or co.get("name") or "",
                "name": co.get("companyName") or co.get("name") or "",
                "gstNo": displayed_gst(co.get("gstNo") or gst),
                "taxId": co.get("taxId") or "",
                "phone": co.get("phone") or "",
                "email": co.get("email") or "",
                "address": co.get("address") or "",
                "website": co.get("website") or "",
                "logoPath": co.get("logoPath") or branding.get("logoPath"),
            }
        if branding:
            payload["branding"] = branding
            co_brand = str(branding.get("pdfBrand") or "").strip()
            if co_brand:
                payload["brand"] = co_brand
                tid = str(payload.get("templateId") or template_id or "")
                if tid and not tid.lower().startswith(co_brand.lower()):
                    payload["templateId"] = None
                    template_id = None
            elif branding.get("companyName") and not payload.get("brand"):
                payload["brand"] = "marqt"
    except Exception:
        _log.debug("PDF company branding overlay skipped", exc_info=True)
    if read_only:
        # Never mint or index tokens on download. Saved quotes keep their
        # existing reference; unsaved carts have no public acceptance page.
        if unpublished or not include_quote_qr:
            payload["quoteRef"] = None
        else:
            from WEOS.factory.pdf_qr import quote_ref
            token = quote_ref(doc)
            if token:
                payload["shareToken"] = token
                payload["quoteShareToken"] = token
    else:
        try:
            from WEOS.factory.quote_share import ensure_project_share_token

            token = ensure_project_share_token(doc, persist=True)
            payload["shareToken"] = token
            payload["quoteShareToken"] = token
            # Keep quoteRef as the human quote number shown on the PDF; shareToken is
            # still on the payload for legacy scans that encoded the opaque token.
            if not payload.get("quoteRef"):
                payload["quoteRef"] = token
        except Exception:
            _log.debug("share token mint during PDF skipped", exc_info=True)
    if kind == "customer" and not payload.get("templateId"):
        # Company branding (AllKraft/WoodenMax/etc.) should change logos/colors,
        # not downgrade the customer quote to the old single-page table layout.
        payload["templateId"] = "marqt_customer"
    # Bill-to profile: saved customer profile first, then overlay the Project-Setup
    # values (mobile/address/GST) so the bill-to prints even without a saved profile.
    profile: dict[str, Any] = {}
    try:
        from WEOS.factory.customer_store import load_customer_profile

        if cust_name:
            profile = dict(load_customer_profile(cust_name) or {})
    except Exception:
        profile = {}
    if kind == "customer":
        if str(profile.get("name") or "").strip().casefold() != cust_name.casefold():
            profile = {}
        # Use the saved bill-to fields, including intentionally cleared values.
        for saved_key, profile_key in (("customerMobile", "phone"), ("customerAddress", "address"), ("customerEmail", "email"), ("customerGst", "gstNo")):
            if saved_key in doc and doc[saved_key] is not None:
                profile[profile_key] = doc[saved_key]
    if cust_mobile and not profile.get("phone"):
        profile["phone"] = cust_mobile
    if doc.get("customerAddress") and not profile.get("address"):
        profile["address"] = doc.get("customerAddress")
    if doc.get("customerGst") and not profile.get("gstNo"):
        profile["gstNo"] = doc.get("customerGst")
    if profile:
        payload["customerProfile"] = profile
    if kind == "customer" and doc.get("architectContact"):
        payload["architectContact"] = doc["architectContact"]
    # Print an "Updated on" date automatically when an old quote is edited
    try:
        from datetime import datetime as _dt

        def _fmt(iso: str | None) -> str | None:
            if not iso:
                return None
            try:
                return _dt.fromisoformat(str(iso).replace("Z", "+00:00")).strftime("%d-%m-%Y")
            except Exception:
                return None

        created_fmt = _fmt(created_at)
        updated_fmt = _fmt(updated_at)
        payload["createdOn"] = created_fmt
        payload["quoteDate"] = created_fmt or payload.get("quoteDate")
        # Mark "Updated" only when last edit is ≥48h after first generate (same V1 record).
        try:
            from WEOS.factory.quote_line_versions import quote_edit_dates

            dates = quote_edit_dates({"createdAt": created_at, "updatedAt": updated_at}, hours=48)
            payload["editedAfter48h"] = bool(dates.get("editedAfter48h"))
            if dates.get("dateLine"):
                payload["dateLine"] = dates["dateLine"]
            if dates.get("editedAfter48h") and (dates.get("updatedOn") or updated_fmt):
                payload["updatedOn"] = dates.get("updatedOn") or updated_fmt
            else:
                payload.pop("updatedOn", None)
        except Exception:
            if updated_fmt and created_fmt and updated_fmt != created_fmt:
                payload["updatedOn"] = updated_fmt
    except Exception:
        pass
    # Keep uploaded design photos on calculated lines (calculate rebuilds line dicts).
    try:
        orig_lines = list(doc.get("lines") or [])
        calc_lines = list(result.get("lines") or [])
        by_id = {
            str(ln.get("lineId")): ln
            for ln in orig_lines
            if isinstance(ln, dict) and ln.get("lineId")
        }
        for i, ln in enumerate(calc_lines):
            if not isinstance(ln, dict) or ln.get("designPhoto"):
                continue
            src = by_id.get(str(ln.get("lineId") or ""))
            if src is None and i < len(orig_lines) and isinstance(orig_lines[i], dict):
                src = orig_lines[i]
            photo = (src or {}).get("designPhoto") if isinstance((src or {}).get("designPhoto"), dict) else None
            if photo:
                ln["designPhoto"] = dict(photo)
            loc = ""
            if isinstance(src, dict):
                loc = str(src.get("locationName") or src.get("positionName") or "").strip()
                if not loc and isinstance(src.get("options"), dict):
                    loc = str(src["options"].get("locationName") or src["options"].get("positionName") or "").strip()
            if loc and not ln.get("locationName"):
                ln["locationName"] = loc
                ln["positionName"] = loc
                opts = dict(ln.get("options") or {}) if isinstance(ln.get("options"), dict) else {}
                opts["locationName"] = loc
                opts["positionName"] = loc
                ln["options"] = opts
    except Exception:
        _log.exception("design photo merge failed for %s", project_id)

    if kind == "customer" and doc.get("orderTerms"):
        from WEOS.factory.order_account import offered_terms_text, payment_terms_text
        payload["paymentTerms"] = "\n".join(filter(None, [
            offered_terms_text(doc), payment_terms_text(doc["orderTerms"]),
        ]))

    quote_no = payload.get("quotationId")
    if not quote_no and kind == "factory":
        quote_no = result.get("quotationId") or project_id
    name = _pdf_filename(
        quote_no,
        cust_name or cust_mobile or (payload.get("customer") if kind == "factory" else None),
        project_id,
        kind,
        project_name=doc.get("name") or payload.get("name"),
    )
    render_start = monotonic()
    try:
        if kind == "factory":
            pdf = build_factory_pdf_bytes(payload)
        else:
            from WEOS.factory.customer_pdf_specs import count_profile_warnings

            payload["profileWarningCount"] = count_profile_warnings(payload.get("lines") or [])
            from WEOS.factory.customer_line_view import unpriced_quote_lines

            unpriced = unpriced_quote_lines(payload.get("lines"))
            if unpriced:
                from WEOS.factory.ledger_store import CONFIRMED_STATUSES

                already_approved = str(payload.get("status") or "").lower() in CONFIRMED_STATUSES
                heading = ("**RE-EXPORT INCOMPLETE. Original approval unchanged.**" if already_approved
                           else "**DRAFT - PRICING INCOMPLETE. Do not issue or approve.**")
                payload["description"] = (heading + "\nUnpriced items: " + ", ".join(unpriced) + ".\n\n"
                                          + str(payload.get("description") or ""))
            pdf = build_customer_pdf_bytes(payload)
    except Exception:
        # build_*_pdf_bytes already degrade internally; this is a final belt-and-
        # suspenders guard so a PDF is ALWAYS returned instead of a bare 500.
        _log.exception("PDF build failed for %s (%s); returning minimal PDF", project_id, kind)
        from WEOS.factory.pdf_engine import _minimal_text_pdf, build_factory_unavailable_pdf

        if kind == "factory":
            pdf = build_factory_unavailable_pdf(payload)
        else:
            pdf = _minimal_text_pdf(f"CutList {kind.title()} PDF", payload)
    if outside_packages:
        from io import BytesIO
        from pypdf import PdfWriter
        writer=PdfWriter();writer.append(BytesIO(pdf))
        writer.append(BytesIO(_render_outside_pdf(doc,outside_packages,request=request)))
        stream=BytesIO();writer.write(stream);pdf=stream.getvalue()
    render_ms = (monotonic() - render_start) * 1000
    if not read_only and overlay and overlay.get("persist"):
        try:
            from datetime import datetime as _dt, timezone as _tz

            # Keep the saved quote on its real customer. Print-only bill-to overlays
            # must not re-own this project when the PDF snapshot is written.
            live_doc = load_project(project_id)
            for _keep in ("customer", "customerMobile", "customerAddress", "customerEmail", "customerGst", "name"):
                if _keep in live_doc:
                    doc[_keep] = live_doc.get(_keep)
            fields = ("description", "terms", "cartQuoteGroups", "activeQuoteGroup")
            if kind == "factory":
                fields += ("quotationId", "companyGst")
            else:
                for key in ("quotationId", "quoteNumber", "quoteId", "companyGst"):
                    if key in live_doc:
                        doc[key] = live_doc[key]
            for _fld in fields:
                if overlay.get(_fld) is not None:
                    doc[_fld] = overlay[_fld]
            doc["lastPdfExport"] = {
                "kind": kind,
                "exportedAt": _dt.now(_tz.utc).isoformat(),
                "projectId": project_id,
                "quotationId": payload.get("quotationId"),
                "customer": live_doc.get("customer") or payload.get("customer"),
                "customerMobile": live_doc.get("customerMobile"),
                "customerGst": live_doc.get("customerGst"),
                "companyGst": payload.get("companyGst") or live_doc.get("companyGst"),
                "templateId": payload.get("templateId") or ("marqt_customer" if kind == "customer" else None),
                "brand": payload.get("brand"),
                "lineCount": len(payload.get("lines") or []),
                "total": (payload.get("price") or {}).get("total") or (payload.get("combined") or {}).get("grandTotal"),
                "pdfBytes": len(pdf or b""),
            }
            save_project(doc, bump_version=False, action=f"{kind}_pdf_export")
        except Exception:
            _log.exception("PDF export snapshot save failed for %s (%s)", project_id, kind)
    disposition = "inline" if inline else "attachment"
    headers = {"Content-Disposition": _pdf_disposition(disposition, name),
               "Server-Timing": f"quote_calc;dur={calc_ms:.0f}, pdf_render;dur={render_ms:.0f}"}
    if kind == "customer":
        headers["X-Quote-Profile-Warnings"] = str(payload.get("profileWarningCount") or 0)
    return Response(content=pdf, media_type="application/pdf", headers=headers)


@app.get("/.well-known/openai-apps-challenge", include_in_schema=False)
def openai_apps_challenge() -> Response:
    """Serve only the configured verification token, never a placeholder."""
    token = os.environ.get("WEOS_OPENAI_APPS_CHALLENGE")
    if not token:
        return Response(status_code=404, headers={"Cache-Control": "no-store"})
    return Response(content=token, media_type="text/plain", headers={"Cache-Control": "no-store"})


@app.get("/health")
def health() -> dict[str, str]:
    return {
        "status": "ok",
        "service": "WEOS",
        "version": __version__,
        "tagline": TAGLINE,
    }


@app.get("/api/version")
def api_version() -> dict[str, Any]:
    """App identity + git-free build info for deploy checks."""
    from WEOS.factory.platform_usage import owner_gst
    from WEOS.factory.tenant_catalogue import vendor_gst
    if not owner_gst() or vendor_gst.get() != owner_gst():
        return {"name": "CutList", "app": "CutList", "version": __version__,
                "buildRevision": BUILD_REVISION, "tagline": TAGLINE}
    return {
        "name": "CutList",
        "app": "CutList",
        "version": __version__,
        "buildRevision": BUILD_REVISION,
        "tagline": TAGLINE,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "packageRoot": PACKAGE_ROOT.as_posix(),
        "workspaceRoot": WORKSPACE_ROOT.as_posix(),
        "dataDir": data_dir().as_posix(),
        "railway": bool(os.environ.get("RAILWAY_ENVIRONMENT") or os.environ.get("RAILWAY_PROJECT_ID")),
        "port": os.environ.get("PORT") or os.environ.get("WEOS_PORT"),
    }


@app.get("/api/dashboard")
def api_dashboard(request: Request, gst: str | None = None) -> dict[str, Any]:
    from WEOS.factory.company_dashboard import company_dashboard
    from WEOS.factory.company_workspace import require_company_gst

    g = require_company_gst(request, gst)
    return company_dashboard(g)


@app.get("/api/products")
def api_products(category: str | None = None) -> dict[str, Any]:
    items = products_catalog()
    if category:
        items = [p for p in items if str(p.get("category", "")).lower() == category.lower()]
    from WEOS.factory.tenant_catalogue import vendor_gst
    if not vendor_gst.get():
        from WEOS.api.workspace_boundary import scalar_metadata
        items = [scalar_metadata(p, ("id", "displayName", "status", "category", "productType",
                                     "sectionSeries", "manufacturingReady")) for p in items]
    return {"products": items}


@app.get("/api/products/{product_id}")
def api_product_detail(product_id: str) -> dict[str, Any]:
    try:
        return get_product_detail(product_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/ventilator/quote")
def api_ventilator_quote(body: dict[str, Any]) -> dict[str, Any]:
    """Bathroom ventilator calculator + 2D elevation SVG (canvas === PDF)."""
    try:
        from WEOS.factory.ventilator_engine import compute_ventilator, ensure_ventilator_dims, ventilator_svg

        raw = dict(body or {})
        cad_preview = raw.pop("cadPreview", False) is True
        cfg = ensure_ventilator_dims(
            raw,
            width=float(raw.get("width") or raw.get("widthMm") or 0) or None,
            height=float(raw.get("height") or raw.get("heightMm") or 0) or None,
        )
        quote = compute_ventilator(cfg)
        svg = ventilator_svg({**cfg, "cadPreview": cad_preview}, quote=quote)
        return {"quote": quote, "svg": svg}
    except Exception as exc:  # pragma: no cover
        raise HTTPException(status_code=400, detail=f"ventilator quote failed: {exc}") from exc


@app.get("/api/shower/partition-glass")
def api_shower_partition_glass() -> dict[str, Any]:
    """Compatibility only, without tenant catalogues or supplier rates."""
    from WEOS.factory.glass_partition_engine import partition_catalogue, partition_layout_basis
    from WEOS.factory.fixed_glazing_catalogue import fixed_glazing_profiles
    from WEOS.factory.woodenmax_telescopic import _fabric_swatches

    setup = partition_catalogue()
    return {**{key: setup[key] for key in ("thicknessMm", "readyNanoThicknessMm")},
            "fixedGlazingProfiles": fixed_glazing_profiles(),
            "partitionLayoutBasis": partition_layout_basis(),
            "fabricPatterns": [{"id":p["id"],"label":p["label"]} for p in _fabric_swatches().values()],
            "cloudColours": {size: list(colours) for size, colours in setup["cloudRates"].items()},
            "flutedColours": {size: list(colours) for size, colours in setup["flutedRates"].items()}}


@app.post("/api/shower/quote")
def api_shower_quote(body: dict[str, Any]) -> dict[str, Any]:
    """Shower partition calculator + 2D elevation / floor-plan SVG."""
    try:
        from WEOS.factory.shower_engine import compute_shower, ensure_shower_dims, shower_svg

        raw = dict(body or {})
        cad_preview = raw.pop("cadPreview", False) is True
        cfg = raw if raw.get("partitionConfig") else ensure_shower_dims(
            raw,
            width=float(raw.get("width") or raw.get("widthMm") or 0) or None,
            height=float(raw.get("height") or raw.get("heightMm") or 0) or None,
        )
        from WEOS.factory.special_commercial import special_commercial

        quote = compute_shower(cfg)
        quote["commercial"] = special_commercial(quote, cfg, "shower")
        if not quote.get("partitionConfig"):
            # The legacy engine aliases material cost to a fallback selling
            # rate when no commercial input exists. Do not expose that fallback
            # as a live selling price. Historical engine/export data is unchanged.
            quote["sellingPerUnit"] = quote["commercial"]["sellingRate"]
            quote["sellingTotal"] = quote["commercial"]["sellingAmount"]
        svg = shower_svg({**cfg, "cadPreview": cad_preview}, quote=quote)
        return {"quote": quote, "svg": svg}
    except Exception as exc:  # pragma: no cover
        raise HTTPException(status_code=400, detail=f"shower quote failed: {exc}") from exc


@app.post("/api/gate/quote")
@memoize_export_catalogue_reads
def api_gate_quote(body: dict[str, Any]) -> dict[str, Any]:
    """Gates / grills / privacy screens calculator + elevation SVG."""
    try:
        from WEOS.factory.gate_engine import compute_gate, ensure_gate_dims, gate_svg

        raw = dict(body or {})
        cad_preview = raw.pop("cadPreview", False) is True
        cfg = ensure_gate_dims(
            raw,
            width=float(raw.get("width") or raw.get("widthMm") or 0) or None,
            height=float(raw.get("height") or raw.get("heightMm") or 0) or None,
        )
        from WEOS.factory.special_commercial import special_commercial

        quote = compute_gate(cfg)
        quote["commercial"] = special_commercial(quote, cfg, "gate")
        if quote.get("sharedPrivacyScreen"):
            from WEOS.factory.shared_screen_cad import named_svg_sheets
            sheets=named_svg_sheets({**quote, "cadPreview": cad_preview})
            return {"quote":quote,"svg":sheets[0]["svg"],"cadSheets":sheets}
        svg = gate_svg({**cfg, "cadPreview": cad_preview}, quote=quote)
        if raw.get("fabricationPreview") and not quote.get("skylight") and not quote.get("sharedPrivacyScreen"):
            from WEOS.factory.fabrication import gate_geometry, marking_svg

            drawing = marking_svg({"id": "Gate", "qty": quote["qty"], "widthMm": quote["widthMm"],
                                   "heightMm": quote["heightMm"], "visualWidthMm": quote.get("visualWidthMm"),
                                   "compartments": gate_geometry(quote), "gateFrameQuote": quote}, "inner")
            return {"quote": quote, "svg": svg, "fabricationSvg": drawing}
        return {"quote": quote, "svg": svg}
    except Exception as exc:  # pragma: no cover
        raise HTTPException(status_code=400, detail=f"gate quote failed: {exc}") from exc



@app.post("/api/gate/drawing.pdf")
def api_gate_drawing_pdf(body: dict[str, Any]) -> Response:
    from WEOS.factory.gate_drawing_pdf import gate_drawing_pdf

    # Rebuild the same scoped design; never parse client-submitted SVG or
    # include the quote's commercial totals in this product drawing sheet.
    result = api_gate_quote({**body, "fabricationPreview": False})
    quote, svg = result["quote"], result["svg"]
    if body.get("fabricationPreview") and not quote.get("skylight") and not quote.get("sharedPrivacyScreen"):
        from WEOS.factory.fabrication import gate_geometry, marking_svg

        svg = marking_svg({"id": "Gate", "qty": quote["qty"], "widthMm": quote["widthMm"],
                           "heightMm": quote["heightMm"], "visualWidthMm": quote.get("visualWidthMm"),
                           "gateFrameQuote": quote, "compartments": gate_geometry(quote)},
                          "inner", print_sheet=True)
    try:
        pdf = gate_drawing_pdf(quote, svg)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return Response(content=pdf, media_type="application/pdf",
                    headers={"Cache-Control":"private, no-store"})


@app.get("/api/structural/sections")
def api_structural_sections(
    material: str | None = None,
    shape: str | None = None,
    q: str | None = None,
) -> dict[str, Any]:
    from WEOS.factory.structural_catalogue import (
        list_structural_sections,
        load_structural_catalogue,
        section_facets,
    )

    pack = load_structural_catalogue()
    rows = list_structural_sections(material=material, shape=shape, q=q)
    # Facets always from full catalogue so chips stay stable while filtering
    facets = pack.get("facets") or section_facets()
    return {
        "seriesId": pack.get("seriesId"),
        "name": pack.get("name"),
        "count": len(rows),
        "sections": rows,
        "facets": facets,
        "shapeLabels": {
            "hollow_sq": "Square hollow",
            "hollow_rect": "Rectangle hollow",
            "hollow_round": "Round hollow / pipe",
            "solid_sq": "Solid square",
            "solid_round": "Solid round",
            "flat": "Flat bar",
            "angle": "Angle",
            "c_channel": "C-channel",
            "i_beam": "I-section",
            "louver": "Louver",
            "oval_louver": "Oval louver",
            "sheet": "Sheet",
            "extrusion": "Custom extrusion",
            "custom": "Other",
        },
    }


@app.get("/api/structural/sections/{section_id}")
def api_structural_section(section_id: str) -> dict[str, Any]:
    from WEOS.factory.structural_catalogue import get_structural_section

    sec = get_structural_section(section_id)
    if not sec:
        raise HTTPException(status_code=404, detail=f"section not found: {section_id}")
    return sec


@app.put("/api/structural/sections/{section_id}")
def api_structural_section_update(section_id: str, body: dict[str, Any]) -> dict[str, Any]:
    """Admin material editor — dims, weight, rates, compatible hardware."""
    from WEOS.factory.structural_catalogue import update_structural_section

    try:
        return {"ok": True, "section": update_structural_section(section_id, dict(body or {}))}
    except Exception as exc:  # pragma: no cover
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/finishes")
def api_finishes(kind: str | None = None) -> dict[str, Any]:
    from WEOS.factory.commercial_defaults import coating_brands, default_coating_brand
    from WEOS.factory.finish_catalogue import cart_colour_options, list_finishes
    from WEOS.factory.powder_finishes import palette

    finishes = list_finishes(kind=kind)
    from WEOS.factory.tenant_catalogue import vendor_gst
    if not vendor_gst.get():
        from WEOS.api.workspace_boundary import scalar_metadata, FINISH_FIELDS
        return {"finishes": [scalar_metadata(f, FINISH_FIELDS) for f in finishes],
                "powderPalette": [scalar_metadata(f, FINISH_FIELDS) for f in palette()],
                "options": [scalar_metadata(f, FINISH_FIELDS) for f in cart_colour_options()],
                "count": len(finishes)}
    return {
        "finishes": finishes,
        "powderPalette": palette(),
        "options": cart_colour_options(),
        "count": len(finishes),
        "coatingBrands": coating_brands(),
        "defaultCoatingBrand": default_coating_brand(),
        "coatingFamilies": {
            "plain": {"multiplier": 1.0, "note": "Base coating rate on sections"},
            "texture": {"multiplier": 1.2, "note": "+20% on coating"},
            "wooden": {"multiplier": 1.5, "note": "+50% on base coating rate"},
        },
    }


@app.post("/api/finishes")
def api_finishes_save(body: dict[str, Any]) -> dict[str, Any]:
    from WEOS.factory.finish_catalogue import save_finish

    name = str(body.get("name") or body.get("label") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Colour name required")
    rec = save_finish(name, kind=str(body.get("kind") or "powder_coat"), finish_id=body.get("id"))
    return {"ok": True, "finish": rec}


@app.post("/api/railing/quote")
def api_railing_quote(body: dict[str, Any]) -> dict[str, Any]:
    """Railing calculator + 2D designer preview.

    Accepts a railing config (length/height/panels/blocks/anchors/rates/extras/
    manual rate) and returns the full pricing breakdown plus a clean 2D SVG
    elevation. Pure/stateless — the cart persists the config in the quote line.
    """
    try:
        from WEOS.factory.railing_engine import compute_railing, ensure_railing_dims, railing_svg

        raw = dict(body or {})
        cad_preview = raw.pop("cadPreview", False) is True
        cfg = ensure_railing_dims(
            raw,
            width=float(raw.get("width") or 0) or None,
            height=float(raw.get("height") or 0) or None,
        )
        quote = compute_railing(cfg)
        svg = railing_svg({**cfg, "cadPreview": cad_preview}, quote=quote)
        return {"quote": quote, "svg": svg}
    except Exception as exc:  # pragma: no cover - defensive
        raise HTTPException(status_code=400, detail=f"railing quote failed: {exc}") from exc


@app.post("/api/preview")
@memoize_export_catalogue_reads
def api_preview(body: PreviewRequest) -> dict[str, Any]:
    """Fast SVG preview for live cart — uses geometry engine only path via generate_job."""
    # Railing is not a window — never route it through generate_job.
    from WEOS.factory.line_kind import (
        is_gate_cart_line,
        is_pergola_product_type,
        is_railing_product_type,
        is_shower_product_type,
        is_ventilator_product_type,
        product_world,
    )

    prod = str(getattr(body, "product", "") or "").lower()
    rail_cfg = getattr(body, "railing", None)
    shower_cfg = getattr(body, "shower", None)
    vent_cfg = getattr(body, "ventilator", None)
    gate_cfg = getattr(body, "gate", None)
    panel_fill = getattr(body, "panelFill", None)
    world = product_world(
        getattr(body, "productType", None),
        category=getattr(body, "category", None),
        product_id=prod,
    )
    # Gates / privacy — never route through window generate_job / section validation.
    if (
        world == "gate"
        or any(x in prod for x in ("gate", "grill", "privacy", "iron_fabrication"))
        or isinstance(gate_cfg, dict)
        or is_gate_cart_line({
            "product": getattr(body, "product", None),
            "productType": getattr(body, "productType", None),
            "category": getattr(body, "category", None),
            "options": {"gate": gate_cfg} if isinstance(gate_cfg, dict) else {},
        })
    ):
        from WEOS.factory.gate_engine import compute_gate, ensure_gate_dims, gate_svg

        w_in = float(getattr(body, "width", 0) or 0)
        h_in = float(getattr(body, "height", 0) or 0)
        # Mid-edit empty/partial sizes: refuse to invent a zero opening.
        if (not isinstance(gate_cfg, dict) or not gate_cfg) and (w_in <= 0 or h_in <= 0):
            return {
                "svg": None,
                "system": "gate",
                "productType": "gate",
                "keepLastPreview": True,
                "specifications": {},
                "layout": {"system": "gate", "trackCount": None},
                "sectionSpecs": {},
            }
        cfg = ensure_gate_dims(
            dict(gate_cfg or {}),
            width=w_in or None,
            height=h_in or None,
        )
        if getattr(body, "colour", None) and not cfg.get("finish"):
            cfg["finish"] = body.colour
        q = compute_gate(cfg)
        return {
            "svg": gate_svg({**cfg, "cadPreview": body.cadPreview}, quote=q),
            "system": "gate",
            "productType": "gate",
            "gate": q,
            "specifications": {
                "type": str(q.get("bayType") or "folding_privacy").replace("_", " ").title(),
                "size": f"{q.get('widthMm')}×{q.get('heightMm')} mm",
                "leaves": f"{q.get('foldLeft') or 0}+{q.get('foldRight') or 0}",
                "areaSqft": q.get("areaSft"),
                "weightFe": (q.get("weight") or {}).get("ironKg"),
                "weightAl": (q.get("weight") or {}).get("aluminiumKg"),
            },
            "layout": {
                "system": "gate",
                "bayType": q.get("bayType"),
                "widthMm": q.get("widthMm"),
                "heightMm": q.get("heightMm"),
                "leaves": q.get("leaves") or [],
                "trackCount": None,
            },
            "sectionSpecs": {},
        }
    if (
        world == "ventilator"
        or is_ventilator_product_type(getattr(body, "productType", None))
        or "ventilat" in prod
        or isinstance(vent_cfg, dict)
    ):
        from WEOS.factory.ventilator_engine import compute_ventilator, ensure_ventilator_dims, ventilator_svg

        cfg = ensure_ventilator_dims(
            dict(vent_cfg or {}),
            width=float(getattr(body, "width", 0) or 0) or None,
            height=float(getattr(body, "height", 0) or 0) or None,
        )
        if getattr(body, "colour", None) and not cfg.get("colour"):
            cfg["colour"] = body.colour
        q = compute_ventilator(cfg)
        return {
            "svg": ventilator_svg({**cfg, "cadPreview": body.cadPreview}, quote=q),
            "system": "ventilator",
            "productType": "bathroom_ventilator",
            "ventilator": q,
            "specifications": {
                "type": f"Bathroom ventilator · {q.get('mode')}",
                "size": f"{q.get('widthMm')}×{q.get('heightMm')} mm",
                "glass": q.get("glassLabel"),
                "colour": q.get("colour"),
                "layout": (
                    f"fan cut Ø{q.get('fanDiameterMm')}" if q.get("mode") == "full_cutout"
                    else f"{q.get('louversSide')} {q.get('louversFill')} / remain {q.get('remainFill')}"
                ),
                "areaSqft": q.get("areaSqft"),
                "sellingPerUnit": q.get("sellingPerUnit"),
            },
            "layout": {"system": "ventilator", "panels": q.get("panels") or [], "trackCount": None},
            "sectionSpecs": {},
        }
    if (
        world == "shower"
        or is_shower_product_type(getattr(body, "productType", None))
        or "shower" in prod
        or isinstance(shower_cfg, dict)
    ):
        from WEOS.factory.shower_engine import compute_shower, ensure_shower_dims, shower_svg

        cfg = ensure_shower_dims(
            dict(shower_cfg or {}),
            width=float(getattr(body, "width", 0) or 0) or None,
            height=float(getattr(body, "height", 0) or 0) or None,
        )
        if getattr(body, "colour", None) and not cfg.get("colour"):
            cfg["colour"] = body.colour
        q = compute_shower(cfg)
        return {
            "svg": shower_svg({**cfg, "cadPreview": body.cadPreview}, quote=q),
            "system": "shower",
            "productType": "shower_partition",
            "shower": q,
            "specifications": {
                "type": f"{q.get('shape')} · {q.get('operation')}",
                "size": f"{q.get('widthMm')}×{q.get('heightMm')} mm",
                "glass": q.get("glassLabel"),
                "colour": q.get("colour"),
                "areaSqft": q.get("areaSqft"),
                "sellingPerUnit": q.get("sellingPerUnit"),
            },
            "layout": {"system": "shower", "panels": q.get("panels") or [], "footprint": q.get("footprint"), "trackCount": None},
            "sectionSpecs": {},
        }
    if (
        world in ("railing", "staircase_railing")
        or is_railing_product_type(getattr(body, "productType", None))
        or prod in ("railing", "railings_stub", "glass_railings")
        or "railing" in prod
        or isinstance(rail_cfg, dict)
    ):
        from WEOS.factory.railing_engine import compute_railing, ensure_railing_dims, railing_svg

        cfg = ensure_railing_dims(
            dict(rail_cfg or {}),
            width=float(getattr(body, "width", 0) or 0) or None,
            height=float(getattr(body, "height", 0) or 0) or None,
        )
        if not cfg.get("shape") and world == "staircase_railing":
            cfg["shape"] = "staircase"
        q = compute_railing(cfg)
        # Railing world: never return Product Library window series metadata.
        shape = q.get("shape") or cfg.get("shape") or "straight"
        rail_specs = {
            "type": shape,
            "mount": q.get("mountType") or cfg.get("mountType") or "side_mount",
            "lengthMm": q.get("lengthMm"),
            "heightMm": q.get("heightMm") or q.get("glassHeightMm"),
            "panels": q.get("panelCount"),
            "saleUnit": q.get("saleUnit"),
            "sellingPerUnit": q.get("sellingPerUnit"),
        }
        if shape == "staircase" or isinstance(q.get("stairGeometry"), dict):
            sg = q.get("stairGeometry") or {}
            rail_specs["stairs"] = (
                f"{sg.get('steps') or cfg.get('stairSteps') or '—'} steps"
            )
        return {
            "svg": railing_svg({**cfg, "cadPreview": body.cadPreview}, quote=q),
            "system": "railing",
            "productType": "staircase_railing" if shape == "staircase" else "railing",
            "railing": q,
            "specifications": rail_specs,
            "layout": {},
            "sectionSpecs": {},
        }
    if (
        world == "louver"
        or "louver" in prod
        or "louvre" in prod
    ):
        from WEOS.factory.special_schematics import louver_svg

        w = float(getattr(body, "width", 0) or 0)
        h = float(getattr(body, "height", 0) or 0)
        cfg = {
            "width": w,
            "height": h,
            "productType": getattr(body, "productType", None) or "louvers",
            "category": getattr(body, "category", None) or "Louvers",
            "colour": body.colour,
            "panelFill": panel_fill if isinstance(panel_fill, dict) else {"fillType": "louvers"},
        }
        return {
            "svg": louver_svg({**cfg,"colour":None} if body.cadPreview else cfg),
            "system": "louver",
            "productType": "louvers",
            "specifications": {
                "type": "Louvers",
                "size": f"{w:g} x {h:g} mm" if w and h else "",
                "blade": "Aluminium louver blades",
            },
            "layout": {"system": "louver", "widthMm": w, "heightMm": h, "trackCount": None},
            "sectionSpecs": {},
        }
    if (
        world == "pergola"
        or is_pergola_product_type(getattr(body, "productType", None))
        or "pergola" in prod
        or "pergola" in str(getattr(body, "category", "") or "").lower()
    ):
        from WEOS.factory.pergola_engine import calculate, drawing

        cfg = {"width": body.width, "height": body.height, "qty": body.qty, "options": body.options, "colour": body.colour}
        plan = calculate(cfg)
        return {
            "svg": drawing({**plan,"powderCoatId":None} if body.cadPreview else plan),
            "system": "pergola",
            "productType": "pergolas",
            "pergola": plan,
            "layout": {"system": "pergola", "widthMm": body.width, "heightMm": body.height},
        }
    if (
        world == "surface"
        or any(x in prod for x in ("acp", "hpl", "fluted", "perforated", "cladding", "facade"))
        or any(x in str(getattr(body, "category", "") or "").lower() for x in ("acp", "hpl", "facade", "cladding"))
    ):
        from WEOS.factory.special_schematics import surface_svg

        w = float(getattr(body, "width", 0) or 0)
        h = float(getattr(body, "height", 0) or 0)
        cfg = {
            "width": w,
            "height": h,
            "product": getattr(body, "product", None) or "surface",
            "productType": getattr(body, "productType", None) or "surface",
            "category": getattr(body, "category", None) or "Facades",
            "colour": body.colour,
            "displayName": "ACP Cladding" if "acp" in prod else "Surface panel",
        }
        return {
            "svg": surface_svg({**cfg,"cadPreview":body.cadPreview}),
            "system": "surface",
            "productType": getattr(body, "productType", None) or "surface",
            "specifications": {
                "type": cfg["displayName"],
                "size": f"{w:g} x {h:g} mm" if w and h else "",
                "material": "Facade panel as specified",
            },
            "layout": {"system": "surface", "widthMm": w, "heightMm": h, "trackCount": None},
            "sectionSpecs": {},
        }
    try:
        from WEOS.factory.layout_options import resolve_mesh_track
        from WEOS.factory.product_loader import load_product, resolve_engine_product_id
        from WEOS.factory.svg_export import layout_summary_for_job
        from WEOS.factory.tenant_catalogue import prefetch_window_calculation_reads

        prefetch_window_calculation_reads(body.product, body.sectionSeries, system=body.system)
        meta = load_product(body.product, strict=False)
        # Catalogue/imported (stub) products now carry a synthesised renderable
        # geometry (see product_loader._ensure_renderable), so we draw a real
        # elevation instead of a placeholder. We only fall back to the catalogue
        # image if the product genuinely cannot be rendered.
        is_stub = bool(meta.get("_stub") or meta.get("status") == "stub")
        # Catalogue products are their own section series — use that when the
        # optional Series dropdown is empty so track/mesh resolution still works.
        section_series = body.sectionSeries or meta.get("sectionSeries") or (
            body.product if is_stub else None
        )
        series_doc = None
        if section_series:
            try:
                from WEOS.factory.section_catalogue import get_series

                series_doc = get_series(str(section_series))
            except Exception:
                series_doc = None
        # Pleated / rolling mesh is a priced add-on drawn over the window — it
        # is NOT a mesh sash, so it must not add a mesh track or mesh shutters.
        from WEOS.factory.mesh_addon import attach_mesh_addon_to_drawing, is_addon_mesh, mesh_addon_for_line

        _body_line = body.model_dump()
        addon_mesh = is_addon_mesh(_body_line)
        sash_mesh = bool(body.mesh) and not addon_mesh
        mesh_res = resolve_mesh_track(
            mesh=sash_mesh,
            track_count=body.trackCount,
            series=series_doc,
        )
        engine_ids = [body.product]
        linked = resolve_engine_product_id(meta, body.product)
        if linked and linked not in engine_ids:
            engine_ids.append(linked)
        if "29mm_sliding" not in engine_ids and is_stub:
            cat = str(getattr(body, "category", "") or meta.get("category") or "").lower()
            ptype = str(getattr(body, "productType", None) or meta.get("productType") or "").lower()
            skip_window_engine = (
                world in ("louver", "pergola", "surface", "railing", "staircase_railing", "shower", "ventilator", "gate")
                or "louver" in prod or "louvre" in prod or "facade" in prod or "facade" in cat
                or "rail" in prod or "shower" in prod or "ventilat" in prod or "pergola" in prod
                or "gate" in prod or "grill" in prod or "privacy" in prod
                or "louver" in ptype or "louvre" in ptype or "pergola" in ptype or "gate" in ptype
            )
            if not skip_window_engine:
                engine_ids.append("29mm_sliding")

        from WEOS.factory.glass_compatibility import line_glass_issue
        glazing_issue = line_glass_issue({"product":body.product, "sectionSeries":body.sectionSeries,
                                         "glass":body.glass}, meta)
        if glazing_issue:
            raise HTTPException(status_code=422, detail=glazing_issue)
        from WEOS.factory.sliding_size_rules import size_issue
        from WEOS.factory.layout_options import external_fixed_modules
        if str(body.system or meta.get("productType") or "sliding").lower()=="sliding":
            main=external_fixed_modules(body.width,body.height,body.partitions)["main"] if body.partitions else {"widthMm":body.width,"heightMm":body.height}
            dimension_issue=size_issue(section_series or body.product,main["widthMm"],main["heightMm"],body.glassShutters or 2)
            if dimension_issue:
                raise HTTPException(status_code=422, detail=dimension_issue)
        last_exc: Exception | None = None
        job = None
        for engine_id in engine_ids:
            try:
                job = generate_job(
                    body.width,
                    body.height,
                    engine_id,
                    drawing_only=True,
                    glass=body.glass,
                    colour=body.colour,
                    handle=body.handle,
                    partitions=body.partitions,
                    mesh=sash_mesh,
                    track_count=mesh_res["trackCount"],
                    section_series=section_series,
                    glass_count=body.glassShutters,
                    mesh_count=(0 if addon_mesh else body.meshShutters),
                    opening=body.opening,
                    opening_side=getattr(body, "openingSide", None),
                    opening_explicit=bool(getattr(body, "openingExplicit", False)),
                    fixed_shutters=body.fixShutters,
                    system=body.system or "sliding",
                    fold_left=body.foldLeft,
                    fold_right=body.foldRight,
                    section_sizes=body.sectionSizes,
                    handle_finish=body.handleFinish,
                    handle_style=body.handleStyle or (getattr(body, "options", None) or {}).get("handleStyle"),
                    handle_level=body.handleLevel,
                    handle_overrides=body.handleOverrides,
                    grid=body.grid if str(body.system or "").lower() == "grid" else None,
                    sash_overlap_mm=getattr(body, "sashOverlapMm", None),
                    mullion_gap_mm=getattr(body, "mullionGapMm", None),
                    frame_material=getattr(body, "frameMaterial", None),
                    casement_layout=getattr(body, "casementLayout", None),
                    casement_panels=getattr(body, "casementPanels", None),
                    hinges_per_door=(
                        0
                        if str(getattr(body, "sideSwingOpenHw", "") or "").lower()
                        in ("stay", "friction_stay", "friction", "stays")
                        else getattr(body, "hingeQty", None)
                    ),
                )
                break
            except Exception as exc:  # try next engine id
                last_exc = exc
                job = None
        if job is None:
            raise last_exc or RuntimeError("preview generate_job failed")
        pf = getattr(body, "panelFill", None)
        if not pf and getattr(body, "features", None):
            try:
                from WEOS.factory.panel_fills import panel_fill_from_line

                pf = panel_fill_from_line({"features": body.features, "panelFill": None})
                if (pf or {}).get("fillType") == "glass":
                    pf = None
            except Exception:
                pf = None
        if pf:
            from WEOS.factory.panel_fills import attach_fill_to_drawing

            attach_fill_to_drawing(job.drawing, pf)
        from WEOS.factory.svg_export import attach_top_shape_to_drawing, layout_summary_for_job, render_svg_string

        attach_top_shape_to_drawing(
            job.drawing,
            top_shape=getattr(body, "topShape", None),
            curve_rise_mm=getattr(body, "curveRiseMm", None),
        )
        mesh_addon = None
        if addon_mesh:
            try:
                mesh_addon = mesh_addon_for_line(_body_line)
                attach_mesh_addon_to_drawing(job.drawing, mesh_addon)
            except Exception:
                mesh_addon = None
        colour_raw = str(body.colour or "white")
        svg = render_svg_string(
            job.drawing,
            colour=None if body.cadPreview or str(body.frameMaterial or "").lower() == "upvc" else colour_raw.lower().replace(" ", "_"),
            annotations=True,
            include_plan=True,
            grid=body.grid if str(body.system or "").lower() != "grid" else None,
        )
        layout = layout_summary_for_job(
            width=body.width, height=body.height, layout_meta=job.layout_meta
        )
        glass_shutters = job.layout_meta.get("glass_count")
        if glass_shutters is None:
            glass_shutters = body.glassShutters
        return {
            "product": body.product,
            "stub": False,
            "svg": svg,
            "width": body.width,
            "height": body.height,
            "layout": layout,
            "meshTrack": mesh_res,
            "trackCount": mesh_res["trackCount"],
            "mesh": bool(job.layout_meta.get("mesh")) or bool(mesh_addon),
            "meshAddon": mesh_addon,
            "system": job.layout_meta.get("system") or body.system or "sliding",
            "glassShutters": glass_shutters,
            "meshShutters": job.layout_meta.get("mesh_count"),
            "foldLeft": job.layout_meta.get("fold_left"),
            "foldRight": job.layout_meta.get("fold_right"),
            "notes": job.layout_meta.get("notes"),
            "heroImage": meta.get("heroImage"),
            "specifications": meta.get("specifications"),
            "sectionSeries": section_series,
        }
    except HTTPException:
        raise
    except Exception as exc:
        # A catalogue/stub product that still cannot be drawn falls back to its
        # image rather than erroring, so the cart preview stays usable.
        _meta = locals().get("meta")
        if locals().get("is_stub") and isinstance(_meta, dict):
            return {
                "product": body.product,
                "stub": True,
                "svg": None,
                "heroImage": _meta.get("heroImage"),
                "system": body.system or "sliding",
                "glassShutters": body.glassShutters,
                "meshShutters": body.meshShutters,
                "trackCount": body.trackCount,
                "message": f"Catalogue product — preview unavailable ({exc})",
            }
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/calculate")
def api_calculate(body: CalculateRequest) -> dict[str, Any]:
    try:
        response = build_api_response(
            product=body.profile or body.product,
            width=body.width,
            height=body.height,
            glass=body.glass,
            colour=body.colour,
            handle=body.handle,
            include_quote=body.includeQuote,
            include_pdf=body.includePdf,
            include_svg=body.includeSvg,
            include_png=body.includePng,
            include_json=body.includeJson,
            include_bom=body.includeBom,
            include_dxf=body.includeDxf,
            persist=body.persist,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return response


@app.get("/api/projects")
def api_list_projects(
    request: Request,
    q: str | None = None,
    mobile: str | None = None,
    status: str | None = None,
    sort: str = "updatedAt",
    order: str = "desc",
    gst: str | None = None,
    fy: str | None = None,
    limit: int = 50,
    offset: int = 0,
    financials: bool = False,
) -> dict[str, Any]:
    from WEOS.factory.company_index import query_projects
    from WEOS.factory.customer_proposal import pending_project_ids
    from WEOS.factory.company_workspace import require_company_gst

    g = require_company_gst(request, gst)
    packed = query_projects(
        g,
        q=q,
        mobile=mobile,
        status=status,
        fy=fy or ("all" if mobile is not None else "current"),
        include_archived=status == "archived" or mobile is not None,
        sort=sort,
        order=order,
        limit=limit,
        offset=offset,
    )
    items = packed.get("items") or []
    try:
        pending = pending_project_ids(items, company_gst=g)
    except Exception:
        _log.warning("Pending proposal indicators unavailable")
        pending = set()
    financial = {}
    if financials:
        try:
            from WEOS.factory.saved_quote_financials import saved_quote_financials
            financial = saved_quote_financials(g, items)
        except Exception:
            _log.warning("Saved quote balances unavailable", exc_info=True)
    return {
        "projects": [{**row, "hasCustomerProposal": row.get("projectId") in pending,
                      **({"financial": financial.get(row.get("projectId"), {"state": "unverified"})} if financials else {})} for row in items],
        "total": packed.get("total") or 0,
        "fy": packed.get("fy"),
        "availableFy": packed.get("availableFy") or [],
        "limit": packed.get("limit"),
        "offset": packed.get("offset") or 0,
        "hasMore": bool(packed.get("hasMore")),
    }


def _named_quote_title(value: str) -> str:
    title = " ".join((value or "").split())
    if not title or len(title) > 120 or title.casefold() in {
        "cutlist project", "weos project", "untitled project", "untitled", "new quote", "new draft",
    }:
        raise HTTPException(422, detail="Enter a project title (1–120 characters) before saving.")
    return title


@app.post("/api/projects")
def api_create_project(body: ProjectCreate, request: Request, gst: str | None = None) -> dict[str, Any]:
    from WEOS.factory.company_workspace import require_company_gst

    g = require_company_gst(request, gst)
    doc = empty_project(name=_named_quote_title(body.name), customer=body.customer)
    doc["status"] = body.status or "draft"
    doc["lines"] = _coerce_cart_lines(body.lines)
    for _fld in ("customerMobile", "customerAddress", "customerEmail", "customerGst", "architectContact", "description", "terms", "quotationId"):
        _val = getattr(body, _fld, None)
        if _val is not None:
            doc[_fld] = _val
    # Always stamp the logged-in workspace — never trust client companyGst.
    doc["companyGst"] = g
    from WEOS.factory.package_quote import apply_package_fields

    dumped = body.model_dump(exclude_none=True)
    apply_package_fields(doc, dumped)
    if dumped.get("quoteDiscount") is not None:
        doc["quoteDiscount"] = dumped["quoteDiscount"]
    if body.quoteCharges is not None:
        from WEOS.factory.quote_charges import normalize_quote_charges
        doc["quoteCharges"] = normalize_quote_charges(body.quoteCharges)
    try:
        return save_project(doc, action="create")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/projects/{project_id}")
def api_get_project(project_id: str, request: Request, gst: str | None = None) -> dict[str, Any]:
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.project_store import _belongs_to_company

    g = require_company_gst(request, gst)
    try:
        doc = load_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if not _belongs_to_company(doc, g, include_unscoped=False):
        raise HTTPException(status_code=404, detail="Project not found")
    return doc


@app.post("/api/projects/{project_id}/follow-up")
def api_project_follow_up(
    project_id: str,
    body: FollowUpBody,
    request: Request,
    gst: str | None = None,
) -> dict[str, Any]:
    from WEOS.factory.company_dashboard import record_follow_up
    from WEOS.factory.company_workspace import require_company_gst

    g = require_company_gst(request, gst)
    try:
        return record_follow_up(project_id, channel=body.channel, company_gst=g)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class OfflineItemDesign(BaseModel):
    model_config = ConfigDict(extra="forbid")
    width: float = Field(ge=1, le=100000, allow_inf_nan=False)
    height: float = Field(ge=1, le=100000, allow_inf_nan=False)
    qty: int = Field(ge=1, le=10000, strict=True)
    glass: str = Field(default="", pattern=r"^(?:[A-Za-z0-9][A-Za-z0-9_.:-]{0,127})?$")
    colour: str = Field(default="", pattern=r"^(?:[A-Za-z0-9][A-Za-z0-9_.:-]{0,127})?$")


class OfflineItemChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lineId: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
    product: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
    isNew: bool
    base: OfflineItemDesign | None
    values: OfflineItemDesign


class OfflineDraftSyncBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operationId: str = Field(pattern=r"^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$")
    baseRevision: str = Field(min_length=12, max_length=100)
    changes: list[OfflineItemChange] = Field(min_length=1, max_length=500)


@app.post("/api/projects/{project_id}/offline-draft-sync")
def api_sync_offline_draft(project_id: str, body: OfflineDraftSyncBody, request: Request) -> dict[str, Any]:
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.finish_catalogue import list_finishes
    from WEOS.factory.offline_draft_sync import OfflineSyncConflict, sync_offline_draft

    gst = require_company_gst(request)
    try:
        if any(row.isNew != (row.base is None) for row in body.changes):
            raise OfflineSyncConflict("The base item details could not be verified.")
        items = {row["id"]: row for row in products_catalog() if row.get("id")}
        finishes = {str(row["id"]) for row in list_finishes() if row.get("id")}
        result = sync_offline_draft(
            project_id, gst, body.baseRevision, body.operationId,
            [row.model_dump() for row in body.changes], products=items, finishes=finishes,
        )
        return {"ok": True, **result}
    except OfflineSyncConflict as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(404, detail="Project not found.") from exc
    except Exception as exc:
        _log.warning("Offline draft sync temporarily unavailable.")
        raise HTTPException(503, detail="Offline draft sync temporarily unavailable. Your edits stay on this device.") from exc


class NamedOfflineDraftBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    offlineDraftId: str = Field(pattern=r"^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$")
    projectName: str = Field(min_length=3, max_length=120)
    changes: list[OfflineItemChange] = Field(min_length=1, max_length=500)


@app.post("/api/offline-drafts/create")
def api_create_named_offline_draft(body: NamedOfflineDraftBody, request: Request) -> dict[str, Any]:
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.finish_catalogue import list_finishes
    from WEOS.factory.offline_draft_sync import OfflineSyncConflict, create_named_offline_draft

    gst = require_company_gst(request)
    try:
        if any(not row.isNew or row.base is not None for row in body.changes):
            raise OfflineSyncConflict("Only new local items can create an offline draft.")
        items = {row["id"]: row for row in products_catalog() if row.get("id")}
        finishes = {str(row["id"]) for row in list_finishes() if row.get("id")}
        result = create_named_offline_draft(gst, body.offlineDraftId, body.projectName,
            [row.model_dump() for row in body.changes], products=items, finishes=finishes)
        return {"ok": True, **result, "unissued": True}
    except OfflineSyncConflict as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    except Exception as exc:
        _log.warning("Named offline draft creation temporarily unavailable.")
        raise HTTPException(503, detail="Draft sync is temporarily unavailable. Edits stay on this device.") from exc


@app.put("/api/projects/{project_id}")
def api_update_project(
    project_id: str,
    body: ProjectUpdate,
    request: Request,
    gst: str | None = None,
) -> dict[str, Any]:
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.project_store import _belongs_to_company

    g = require_company_gst(request, gst)
    try:
        doc = load_project(project_id)
        if not _belongs_to_company(doc, g, include_unscoped=False):
            raise HTTPException(status_code=404, detail="Project not found")
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Quote not found. Reopen a saved quote or start a new one.") from exc
    expected_revision = request.headers.get("X-WEOS-Project-Revision")
    if body.lines is not None and doc.get("lastOfflineSyncId") and expected_revision != doc.get("updatedAt"):
        raise HTTPException(409, detail="Offline edits changed this saved quote. Open its latest revision before saving.")
    unissued = doc.get("offlineUnissued") is True
    if unissued:
        doc["_expectedOfflineIssueRevision"] = doc.get("updatedAt")
    if unissued and (body.status and body.status != "draft"):
        raise HTTPException(409, detail="Use Save Quote with real bill-to details before issuing this draft.")
    if body.name is not None:
        doc["name"] = _named_quote_title(body.name)
    if body.customer is not None:
        doc["customer"] = body.customer
    if body.status is not None:
        doc["status"] = body.status
    if body.lines is not None:
        incoming = _coerce_cart_lines(body.lines, existing=doc.get("lines"))
        # Never persist an accidental empty wipe over a non-empty cart.
        if incoming or not (doc.get("lines") or []):
            doc["lines"] = incoming
        else:
            _log.warning("PUT %s ignored empty lines (saved cart has %s rows)", project_id, len(doc.get("lines") or []))
    for _fld in ("customerMobile", "customerAddress", "customerEmail", "customerGst", "architectContact", "description", "terms", "quotationId"):
        _val = getattr(body, _fld, None)
        if _val is not None and not (unissued and _fld == "quotationId"):
            doc[_fld] = _val
    if unissued and (body.issueOfflineDraft or request.headers.get("X-WEOS-Issue-Offline-Draft") == "yes"):
        from WEOS.factory.offline_draft_sync import explicit_offline_quote_number

        buyer = str(doc.get("customer") or "").strip()
        if not any(ch.isalpha() for ch in buyer) or buyer.lower() in {"customer", "demo customer", "unknown", "walk-in", "untitled"}:
            raise HTTPException(409, detail="Enter a real customer name before issuing this offline draft.")
        doc["quotationId"] = explicit_offline_quote_number(doc)
        doc["offlineUnissued"] = False
    # Keep project locked to the logged-in company workspace.
    doc["companyGst"] = g
    dumped = body.model_dump(exclude_unset=True)
    from WEOS.factory.package_quote import apply_package_fields

    apply_package_fields(doc, dumped)
    if "quoteDiscount" in dumped:
        doc["quoteDiscount"] = dumped.get("quoteDiscount")
    if "quoteCharges" in dumped:
        from WEOS.factory.quote_charges import normalize_quote_charges
        doc["quoteCharges"] = normalize_quote_charges(body.quoteCharges)
    try:
        return save_project(doc, action="update")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class ApprovedIdentityCorrectionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expectedRevision: str = Field(min_length=1, max_length=100)
    expectedCustomer: str = Field(max_length=200)
    expectedQuoteId: str = Field(min_length=1, max_length=120)
    customer: str = Field(min_length=1, max_length=120)
    name: str = Field(min_length=1, max_length=120)
    architectContact: str = Field(default="", max_length=120)
    reason: str = Field(min_length=1, max_length=500)
    confirm: str = Field(max_length=40)


@app.post("/api/projects/{project_id}/correct-approved-identity")
def api_correct_approved_identity(project_id: str, body: ApprovedIdentityCorrectionBody, request: Request) -> dict[str, Any]:
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.approved_identity_correction import correct_approved_identity, CorrectionConflict

    gst = require_company_gst(request)
    try:
        return correct_approved_identity(project_id, company_gst=gst,
            expected_revision=body.expectedRevision, expected_customer=body.expectedCustomer,
            expected_quote_id=body.expectedQuoteId, customer=body.customer, name=body.name,
            architect=body.architectContact, reason=body.reason, confirm=body.confirm)
    except FileNotFoundError as exc:
        raise HTTPException(404, "Project not found") from exc
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except CorrectionConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc


class ApprovedDomalTechnicalBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expectedRevision: str = Field(min_length=1, max_length=100)
    expectedQuoteId: str = Field(min_length=1, max_length=120)
    indices: list[int] = Field(min_length=1, max_length=200)
    finish: Literal["matt_black", "black_texture"]
    description: str = Field(min_length=1, max_length=1200)
    reason: str = Field(min_length=1, max_length=500)
    confirm: str = Field(max_length=40)


@app.post("/api/projects/{project_id}/correct-domal-technical")
def api_correct_approved_domal(project_id: str, body: ApprovedDomalTechnicalBody, request: Request) -> dict[str, Any]:
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.approved_technical_correction import correct_approved_domal, CorrectionConflict

    gst = require_company_gst(request)
    try:
        return correct_approved_domal(project_id, company_gst=gst,
            expected_revision=body.expectedRevision, expected_quote_id=body.expectedQuoteId,
            indices=body.indices, finish=body.finish, description=body.description,
            reason=body.reason, confirm=body.confirm)
    except FileNotFoundError as exc:
        raise HTTPException(404, "Project not found") from exc
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except CorrectionConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc


@app.get("/api/ledger/master")
def api_master_ledger_search(
    request: Request,
    q: str | None = Query(None),
    projectId: str | None = Query(None),
    gst: str | None = Query(None),
) -> dict[str, Any]:
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.master_ledger import build_master_ledger

    g = require_company_gst(request, gst)
    try:
        return build_master_ledger(q=q, project_id=projectId, company_gst=g)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


from WEOS.factory.fabrication_design import MeasuredDesign, WorkshopOffcut


@app.get("/api/projects/{project_id}/fabrication/design")
def api_get_measured_design(project_id: str, request: Request) -> dict[str, Any]:
    from WEOS.db.durable_store import get_json

    _, doc = _require_owned_project(project_id, request)
    saved = get_json(f"measured-fabrication:{project_id}")
    return {"project": doc.get("name"), "design": saved.get("input") if isinstance(saved, dict) else None}


def _calculate_measured_design(project_id: str, body: MeasuredDesign, request: Request, *, save: bool) -> dict[str, Any]:
    from WEOS.db.durable_store import get_json, put_json
    from WEOS.factory.fabrication import marking_svg
    from WEOS.factory.fabrication_design import measured_report

    from WEOS.factory.optimize_engine import load_stock

    _, doc = _require_owned_project(project_id, request)
    fields = body.model_dump(mode="json")
    current = get_json(f"measured-fabrication:{project_id}") if save else None
    try:
        if current and current.get("input") == fields and get_json(
            f"fabrication:{project_id}:{current['report']['revision']}",
        ):
            report = current["report"]
        else:
            report = measured_report(doc, body, warehouse=load_stock().get("leftoverStock") or [])
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc
    if save and not put_json(f"measured-fabrication:{project_id}", "measured_fabrication", {
        "input": fields, "report": report,
    }):
        raise HTTPException(503, detail="Could not save the measured design.")
    return {
        "revision": report["revision"], "warnings": report["warnings"],
        "drawings": [marking_svg(product, "inner") for product in report["designs"]],
        "cutCount": sum(row["qty"] for product in report["designs"] for row in product["cuts"]),
        "barCount": sum(len(group["bars"]) for group in report["stock"]),
        "offcutCount": sum(bar["source"] == "offcut" for group in report["stock"] for bar in group["bars"]),
    }


@app.post("/api/projects/{project_id}/fabrication/design/preview")
def api_preview_measured_design(project_id: str, body: MeasuredDesign, request: Request) -> dict[str, Any]:
    return _calculate_measured_design(project_id, body, request, save=False)


@app.put("/api/projects/{project_id}/fabrication/design")
def api_save_measured_design(project_id: str, body: MeasuredDesign, request: Request) -> dict[str, Any]:
    return _calculate_measured_design(project_id, body, request, save=True)


@app.post("/api/projects/{project_id}/fabrication/offcuts")
def api_register_workshop_offcut(project_id: str, body: WorkshopOffcut, request: Request) -> dict[str, Any]:
    from WEOS.factory.fabrication_stock import register_offcut

    gst, _ = _require_owned_project(project_id, request)
    try:
        register_offcut(gst, body)
    except ValueError as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    return {"stockId": body.stockId}


def _current_fabrication_report(project_id: str, doc: dict[str, Any]) -> dict[str, Any]:
    from WEOS.db.durable_store import get_json
    from WEOS.factory.fabrication import build_report

    saved = get_json(f"measured-fabrication:{project_id}")
    if isinstance(saved, dict) and isinstance(saved.get("report"), dict):
        return saved["report"]
    return build_report(doc)


@app.get("/api/projects/{project_id}/fabrication")
def api_fabrication_report(project_id: str, request: Request, format: str = "html",
                           reference: str = "inner", precision: str = "1", revision: str | None = None) -> Response:
    from html import escape
    from urllib.parse import urlencode

    from WEOS.db.durable_store import get_json, list_keys
    from WEOS.factory.fabrication import marking, marking_svg, report_csv, report_pdf, tables, _fmt

    _, doc = _require_owned_project(project_id, request)
    try:
        marking(0, precision)
        if reference not in {"inner", "outer"}:
            raise ValueError("Select an inner or outer reference.")
        current = _current_fabrication_report(project_id, doc)
    except (KeyError, ValueError, TypeError) as exc:
        raise HTTPException(422, detail="The saved design or marking settings are invalid.") from exc
    selected = revision or current["revision"]
    if not re.fullmatch(r"[0-9a-f]{24}", selected):
        raise HTTPException(404, detail="Fabrication revision not found.")
    stored = get_json(f"fabrication:{project_id}:{selected}")
    if isinstance(stored, dict):
        report = stored
        report["state"] = "Approved production revision" if selected == current["revision"] else "Superseded production revision"
    elif selected == current["revision"]:
        report = current
        report["state"] = "Draft · review before fabrication"
    else:
        raise HTTPException(404, detail="Fabrication revision not found.")
    filename = f"Fabrication-{project_id}-{selected}"
    headers = {"Cache-Control": "no-store"}
    if format in {"csv", "pdf"}:
        raw = report_csv(report, reference, precision) if format == "csv" else report_pdf(report, reference, precision)
        headers["Content-Disposition"] = f'inline; filename="{filename}.{format}"'
        return Response(raw, media_type="text/csv" if format == "csv" else "application/pdf", headers=headers)
    if format != "html":
        raise HTTPException(400, detail="Choose html, pdf or csv.")
    path = f"/api/projects/{project_id}/fabrication"
    def link(**changes):
        query = {"revision": selected, "reference": reference, "precision": precision, **changes}
        return escape(path + "?" + urlencode(query))
    visuals = "".join(marking_svg(d, reference) for d in report["designs"])
    table_html = []
    for title, columns, rows in tables(report, reference, precision):
        head = "".join(f"<th>{escape(cell)}</th>" for cell in columns)
        values = "".join("<tr>" + "".join(f"<td>{escape(_fmt(c))}</td>" for c in row) + "</tr>" for row in rows)
        if values:
            table_html.append(f"<h2>{escape(title)}</h2><div class=scroll><table><thead><tr>{head}</tr></thead><tbody>{values}</tbody></table></div>")
    warnings = "".join(f"<li>{escape(w)}</li>" for w in report["warnings"])
    references = " · ".join(f'<a href="{link(reference=r)}">{r.title()} edge</a>' for r in ("inner", "outer"))
    precisions = " · ".join(f'<a href="{link(precision=p)}">{p}</a>' for p in ("1", "0.5", "0.1", "exact"))
    past_revisions = [key.rsplit(":", 1)[-1] for key in list_keys("fabrication_revision", prefix=f"fabrication:{project_id}:")]
    history = " · ".join(f'<a href="{link(revision=r)}">{r}</a>' for r in past_revisions if re.fullmatch(r"[0-9a-f]{24}", r))
    approve = ""
    if not stored and report.get("measured") and not report["warnings"] and report["designs"]:
        approval_url = json.dumps(f"{path}/{selected}/approve")
        approve = f"""<button id="approve">Approve production revision</button><span id="approvalStatus" role="status"></span>
<script>
document.getElementById('approve').onclick = async function() {{
  this.disabled = true;
  try {{
    const token = sessionStorage.getItem('weos.workspaceSession') || localStorage.getItem('weos.workspaceSession') || '';
    const result = await fetch({approval_url}, {{method:'POST', headers:{{'X-WEOS-Session':token}}}});
    if (!result.ok) throw new Error((await result.json()).detail || 'Could not approve the revision.');
    location.reload();
  }} catch (error) {{
    document.getElementById('approvalStatus').textContent = error.message;
    this.disabled = false;
  }}
}};
</script>"""
    return HTMLResponse(
        f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Fabrication markings</title><style>
body{{max-width:1080px;margin:auto;padding:24px;color:#172622;background:#faf9f5;font:15px system-ui}}
nav{{display:flex;flex-wrap:wrap;gap:16px;margin:16px 0}}a{{color:#076352}}svg{{width:100%;height:auto;background:white;margin:12px 0}}
.scroll{{overflow:auto}}table{{width:100%;border-collapse:collapse;background:white}}td,th{{padding:7px;text-align:left;border-bottom:1px solid #ddd}}th{{background:#e2ece8}}
</style><h1>Fabrication markings</h1><p>{escape(str(report["quotation"] or ""))} · {escape(str(report["project"] or ""))} · {selected}</p>
<p><strong>{escape(report["state"])}</strong></p>
<p>{'' if report.get("measured") else 'Quotation dimensions for reference. Enter measured workshop dimensions to approve production.'}</p>
<nav><a href="/static/fabrication-designer.html?project={escape(project_id)}">Measured design editor</a><a href="{link(format="pdf")}">Print PDF</a><a href="{link(format="csv")}">Export CSV</a></nav>
<p>Zero reference: {reference} edge · {references}. Vertical left to right. Horizontal top to bottom.</p><p>Marking precision: {precision} · {precisions}</p>
<p><a href="{escape(path)}">Current design</a> {history}</p>{approve}<ul>{warnings}</ul>{visuals}{"".join(table_html)}</html>""", headers=headers,
    )


@app.post("/api/projects/{project_id}/fabrication/{revision}/approve")
def api_approve_fabrication(project_id: str, revision: str, request: Request) -> dict[str, Any]:
    from WEOS.factory.fabrication_stock import approve_revision

    gst, doc = _require_owned_project(project_id, request)
    report = _current_fabrication_report(project_id, doc)
    if not report.get("measured"):
        raise HTTPException(422, detail="Save a measured workshop design before approving production.")
    if revision != report["revision"]:
        raise HTTPException(409, detail="The design has changed. Open the current fabrication report.")
    if report["warnings"] or not report["designs"]:
        raise HTTPException(422, detail="Resolve fabrication warnings before approving this revision.")
    try:
        approve_revision(gst, project_id, revision)
    except ValueError as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    return {"revision": revision, "approved": True}


@app.get("/api/projects/{project_id}/master-ledger")
def api_project_master_ledger(
    project_id: str,
    request: Request,
    gst: str | None = Query(None),
) -> dict[str, Any]:
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.master_ledger import build_master_ledger

    g = require_company_gst(request, gst)
    try:
        return build_master_ledger(project_id=project_id, company_gst=g)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@app.post("/api/projects/{project_id}/package-quotes/structured-preview")
async def api_structured_outside_preview(project_id: str, request: Request, file: UploadFile=File(...)):
    """Review only: no quote, attachment or payment writes."""
    from starlette.concurrency import run_in_threadpool
    from WEOS.factory.structured_quote_import import parse_upload, MAX_FILE_BYTES
    try:_require_owned_project(project_id,request)
    except FileNotFoundError as exc:raise HTTPException(404,"Project not found.") from exc
    raw=await file.read(MAX_FILE_BYTES+1)
    try:return await run_in_threadpool(parse_upload,file.filename,raw)
    except Exception as exc:raise HTTPException(400,"Cannot read quote source: "+str(exc)[:250]) from exc


@app.post("/api/projects/{project_id}/package-quotes/structured-import")
async def api_structured_outside_commit(project_id: str,request: Request,file: UploadFile=File(...), reviewed: str=Form(...)):
    from starlette.concurrency import run_in_threadpool
    from WEOS.factory.structured_quote_import import parse_upload,reviewed_quote,MAX_FILE_BYTES
    from WEOS.factory.package_quote import normalize_package_quote,apply_package_fields,store_package_file,MAX_QUOTES
    from WEOS.factory.approved_quote_guard import is_frozen
    from WEOS.factory.currency import resolve_currency
    from WEOS.factory.company_store import load_company_by_gst
    try:scope,doc=_require_owned_project(project_id,request)
    except FileNotFoundError as exc:raise HTTPException(404,"Project not found.") from exc
    if is_frozen(doc):raise HTTPException(409,"This quote is locked. Create a separate quote for imported work.")
    if len(reviewed)>300000:raise HTTPException(400,"Review is too large.")
    raw=await file.read(MAX_FILE_BYTES+1)
    try:
        review=json.loads(reviewed)
        if not isinstance(review,dict):raise ValueError("Review must be an object.")
        preview=await run_in_threadpool(parse_upload,file.filename,raw)
        company=load_company_by_gst(scope,strict=True) or {}
        incoming=reviewed_quote(preview,review,resolve_currency(doc,company))
    except (ValueError,TypeError,KeyError) as exc:raise HTTPException(400,str(exc)) from exc
    except Exception as exc:raise HTTPException(400,"Could not verify source document.") from exc
    _,doc=_require_owned_project(project_id,request)
    if is_frozen(doc):raise HTTPException(409,"Quote locked during review. Create a separate quote.")
    quotes=list(doc.get("packageQuotes") or [])
    if len(quotes)>=MAX_QUOTES:raise HTTPException(409,"Outside quote limit reached.")
    if any(isinstance(q.get("structuredImport"),dict) and q["structuredImport"].get("sourceHash")==preview["sha256"] and
           q["structuredImport"].get("sourceSheet")==incoming.get("sheetName") for q in quotes if isinstance(q,dict)):
        raise HTTPException(409,"This source and sheet were already imported. No duplicate saved.")
    q=normalize_package_quote(incoming,index=len(quotes),project_id=project_id)
    if not q:raise HTTPException(400,"No confirmed item rows.")
    attachment=store_package_file(project_id=project_id,quote_id=q["id"],raw=raw,filename=preview["filename"],content_type=file.content_type)
    q["attachments"]=[attachment];q["attachmentName"]=attachment["filename"];q["attachmentKey"]=attachment["key"]
    apply_package_fields(doc,{"packageQuotes":[*quotes,q],"masterJobId":doc.get("masterJobId") or project_id})
    saved=save_project(doc,action="structured_outside_quote_import")
    result=next((x for x in saved.get("packageQuotes") or [] if x.get("id")==q["id"]),None)
    if not result:raise HTTPException(503,"Import save not confirmed. Refresh before retrying.")
    return {"ok":True,"quote":result,"project":saved}


def _render_outside_pdf(doc,packages,*,request=None,include_quote_qr=False):
    from WEOS.factory.company_store import load_company_by_gst,company_branding
    from WEOS.factory.outside_quote_pdf import render_outside_quote_pdf
    from WEOS.factory.outside_quote_enrichment import presentation_quote
    scope=str(doc.get("companyGst") or "")
    if not scope:raise HTTPException(409,"Quote company unavailable.")
    company=load_company_by_gst(scope) or {}
    if not company:raise HTTPException(503,"Company letterhead unavailable.")
    branding=company_branding(gst=scope);qr_payload=None
    if include_quote_qr:
        from WEOS.factory.quote_share import is_opaque_share_token,find_project_by_share_token
        token=str(doc.get("shareToken") or doc.get("quoteShareToken") or "")
        bound=find_project_by_share_token(token) if is_opaque_share_token(token) else None
        if bound and bound.get("projectId")==doc.get("projectId") and bound.get("companyGst")==scope:
            qr_payload={"shareToken":token,"publicBaseUrl":_public_base_url(request)}
    try:visible=[presentation_quote(scope,doc["projectId"],q) for q in packages]
    except ValueError as exc:raise HTTPException(409,str(exc)) from exc
    return render_outside_quote_pdf(doc,visible,{**company,**branding},qr_payload=qr_payload)


@app.get("/api/projects/{project_id}/package-quotes/{quote_id}/structured-enrichment")
def api_outside_enrichment_get(project_id: str,quote_id: str,request: Request):
    from WEOS.factory.outside_quote_enrichment import presentation_quote
    doc,q=_owned_package_quote(project_id,quote_id,request)
    try:visible=presentation_quote(doc["companyGst"],project_id,q)
    except ValueError as exc:raise HTTPException(409,str(exc)) from exc
    return {"enriched":bool(visible.get("enrichedOriginal")),"quote":visible}


@app.post("/api/projects/{project_id}/package-quotes/{quote_id}/structured-enrichment")
async def api_outside_enrichment_save(project_id: str,quote_id: str,request: Request,file: UploadFile=File(...),reviewed: str=Form(...)):
    from starlette.concurrency import run_in_threadpool
    from WEOS.factory.structured_quote_import import parse_upload,reviewed_quote,MAX_FILE_BYTES
    from WEOS.factory.outside_quote_enrichment import save_enrichment,presentation_quote
    from WEOS.factory.currency import resolve_currency
    from WEOS.factory.company_store import load_company_by_gst
    doc,old=_owned_package_quote(project_id,quote_id,request)
    if old.get("structuredImport"):raise HTTPException(409,"Quote already has reviewed source items.")
    if len(reviewed)>300000:raise HTTPException(400,"Review is too large.")
    raw=await file.read(MAX_FILE_BYTES+1)
    try:
        review=json.loads(reviewed)
        if not isinstance(review,dict):raise ValueError("Review must be an object.")
        preview=await run_in_threadpool(parse_upload,file.filename,raw)
        company=load_company_by_gst(doc["companyGst"],strict=True) or {}
        verified=reviewed_quote(preview,review,resolve_currency(doc,company))
        doc,old=_owned_package_quote(project_id,quote_id,request)
        if old.get("structuredImport"):raise HTTPException(409,"Quote now has reviewed source items.")
        save_enrichment(doc["companyGst"],project_id,old,verified,raw,preview["filename"],file.content_type)
        visible=presentation_quote(doc["companyGst"],project_id,old)
    except HTTPException:raise
    except (ValueError,TypeError,KeyError) as exc:raise HTTPException(409,str(exc)) from exc
    return {"ok":True,"enriched":True,"quote":visible}


@app.get("/api/projects/{project_id}/package-quotes/{quote_id}/structured-enrichment/source")
def api_outside_enrichment_source(project_id: str,quote_id: str,request: Request):
    from WEOS.factory.outside_quote_enrichment import get_enrichment
    from WEOS.factory.package_quote import load_package_file
    doc,q=_owned_package_quote(project_id,quote_id,request)
    try:record=get_enrichment(doc["companyGst"],project_id,q)
    except ValueError as exc:raise HTTPException(409,str(exc)) from exc
    if not record:raise HTTPException(404,"Reviewed source not found.")
    attached=record["sourceAttachment"];raw,_,name=load_package_file(project_id,quote_id,attached["id"])
    if raw is None:raise HTTPException(404,"Reviewed source attachment not found.")
    return Response(content=raw,media_type="application/octet-stream",headers={"Content-Disposition":_pdf_disposition("attachment",name or attached["filename"]),
        "X-Content-Type-Options":"nosniff","Cache-Control":"private,no-store"})


@app.get("/api/projects/{project_id}/package-quotes/{quote_id}/pdf")
def api_outside_quote_pdf(project_id: str,quote_id: str,request: Request):
    doc,package=_owned_package_quote(project_id,quote_id,request)
    pdf=_render_outside_pdf(doc,[package],request=request)
    name=_pdf_filename(package.get("quotationId") or quote_id,doc.get("customer"),project_id,"customer",doc.get("name"))
    return Response(content=pdf,media_type="application/pdf",headers={"Content-Disposition":_pdf_disposition("attachment",name),"Cache-Control":"private,no-store"})


@app.post("/api/projects/{project_id}/package-quotes")
def api_append_package_quote(
    project_id: str,
    body: PackageQuoteBody,
    request: Request,
    gst: str | None = Query(None),
) -> dict[str, Any]:
    """Append an outside / finalized quote onto an existing job. Cart lines stay."""
    from WEOS.factory.master_ledger import build_master_ledger
    from WEOS.factory.package_quote import MAX_QUOTES, apply_package_fields, normalize_package_quote
    from WEOS.factory.project_store import save_project
    from WEOS.factory.approved_quote_guard import is_frozen

    try:
        gst, doc = _require_owned_project(project_id, request, gst)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if is_frozen(doc):
        raise HTTPException(status_code=409, detail="This quote is locked. Add an order adjustment for extra work.")
    quotes = list(doc.get("packageQuotes") or [])
    incoming = body.model_dump(exclude_none=True)
    q = normalize_package_quote(incoming, index=len(quotes), project_id=project_id)
    if not q:
        raise HTTPException(status_code=400, detail="Enter at least one item amount")
    from WEOS.factory.package_quote import merge_package_quotes

    merged = merge_package_quotes(quotes, [q], project_id=project_id)
    if merged.get("skippedCount") and not merged.get("addedCount") and not merged.get("updatedCount"):
        raise HTTPException(status_code=409, detail="This outside quote is already on the project — not added again")
    quotes = merged.get("quotes") or quotes
    if len(quotes) > MAX_QUOTES:
        raise HTTPException(status_code=400, detail=f"Maximum {MAX_QUOTES} outside quotes on one project")
    apply_package_fields(doc, {"packageQuotes": quotes, "masterJobId": doc.get("masterJobId") or project_id})
    saved = save_project(doc, action="package_quote_add")
    wrap: dict[str, Any] = {}
    try:
        wrap = build_master_ledger(project_id=project_id, company_gst=gst)
    except Exception:
        wrap = {}
    return {"ok": True, "quote": q, "projectId": saved.get("projectId"), "ledger": wrap.get("ledger")}


@app.post("/api/projects/{project_id}/package-quotes/{quote_id}/file")
async def api_package_quote_file(
    project_id: str,
    quote_id: str,
    request: Request,
    file: UploadFile = File(...),
    kind: str | None = Query(None),
    gst: str | None = Query(None),
) -> dict[str, Any]:
    from WEOS.factory.package_quote import MAX_ATTACHMENTS, apply_package_fields, store_package_file
    from WEOS.factory.project_store import save_project

    doc, package = _owned_package_quote(project_id, quote_id, request, gst)
    qid = str(package["id"])
    if len(package.get("attachments") or []) >= MAX_ATTACHMENTS:
        raise HTTPException(400, "Maximum number of attachments reached.")
    raw = await file.read(8 * 1024 * 1024 + 1)
    if not raw:
        raise HTTPException(status_code=400, detail="Empty file")
    if len(raw) > 8 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File too large (max 8 MB)")
    fname = str(file.filename or "quote").strip() or "quote"
    att = store_package_file(
        project_id=project_id,
        quote_id=qid,
        raw=raw,
        filename=fname,
        content_type=file.content_type,
        kind_hint=kind,
    )
    files = list(package.get("attachments") or [])
    files.append(att)
    package["attachments"] = files
    if att.get("kind") == "quote_pdf" or not package.get("attachmentName"):
        package["attachmentName"] = att.get("filename")
        package["attachmentKey"] = att.get("key")
    apply_package_fields(doc, {"packageQuotes": doc.get("packageQuotes")})
    save_project(doc, bump_version=False, action="package_quote_file")
    return {"ok": True, "quoteId": qid, "attachment": att, "filename": fname, "url": att.get("url")}


def _owned_package_quote(project_id: str, quote_id: str, request: Request,
                         gst: str | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    import re

    try:
        _, doc = _require_owned_project(project_id, request, gst)
    except FileNotFoundError as exc:
        raise HTTPException(404, "Project not found") from exc
    if re.fullmatch(r"[A-Za-z0-9_-]{1,120}", quote_id):
        for package in doc.get("packageQuotes") or []:
            if isinstance(package, dict) and package.get("id") == quote_id:
                return doc, package
    raise HTTPException(404, "Outside quote not found")


def _download_owned_package_file(project_id: str, quote_id: str, file_id: str | None,
                                 request: Request) -> Response:
    import re
    from urllib.parse import quote
    from WEOS.factory.package_quote import load_package_file

    _, package = _owned_package_quote(project_id, quote_id, request)
    if file_id is not None and (not re.fullmatch(r"[A-Za-z0-9_-]{1,120}", file_id)
                               or not any(a.get("id") == file_id for a in (package.get("attachments") or [])
                                          if isinstance(a, dict))):
        raise HTTPException(404, "No file attached")
    if file_id is None and not package.get("attachmentName"):
        raise HTTPException(404, "No file attached")
    raw, _, fname = load_package_file(project_id, quote_id, file_id)
    if raw is None:
        raise HTTPException(404, "No file attached")
    basename = (str(fname or "file").replace(chr(92), "/").rsplit("/", 1)[-1])[:180]
    return Response(content=raw, media_type="application/octet-stream", headers={
        "Content-Disposition": "attachment; filename*=UTF-8''" + quote(basename, safe=""),
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    })


@app.get("/api/projects/{project_id}/package-quotes/{quote_id}/files/{file_id}")
def api_get_package_quote_file_id(project_id: str, quote_id: str, file_id: str, request: Request) -> Response:
    return _download_owned_package_file(project_id, quote_id, file_id, request)


@app.get("/api/projects/{project_id}/package-quotes/{quote_id}/file")
def api_get_package_quote_file(project_id: str, quote_id: str, request: Request) -> Response:
    return _download_owned_package_file(project_id, quote_id, None, request)


@app.delete("/api/projects/{project_id}")
def api_delete_project(
    project_id: str,
    request: Request,
    hard: bool = Query(False),
    gst: str | None = None,
    pin: str | None = None,
    confirm: str | None = None,
) -> dict[str, Any]:
    from WEOS.factory.company_quotes import delete_company_quote, require_delete_confirm
    from WEOS.factory.company_workspace import require_company_gst

    g = require_company_gst(request, gst)
    try:
        require_delete_confirm(project_id, company_gst=g, pin=pin, confirm=confirm)
        return delete_company_quote(project_id, company_gst=g, hard=hard)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/projects/{project_id}/delete")
def api_delete_project_post(project_id: str, body: QuoteDeleteBody, request: Request) -> dict[str, Any]:
    """PIN-confirmed hard delete (Saved Projects)."""
    return api_delete_project(
        project_id,
        request,
        hard=body.hard,
        gst=body.gstNo,
        pin=body.pin,
        confirm=body.confirm,
    )


def _require_owned_project(project_id: str, request: Request, gst: str | None = None) -> tuple[str, dict[str, Any]]:
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.project_store import _belongs_to_company

    g = require_company_gst(request, gst)
    doc = load_project(project_id)
    if not _belongs_to_company(doc, g, include_unscoped=False):
        raise HTTPException(status_code=404, detail="Project not found")
    return g, doc


class QuoteCartSyncBody(BaseModel):
    sourceProjectId: str
    lines: list[dict[str, Any]]


_quote_cart_sync_lock = Lock()


class CanvasQuoteCopyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requestId: str = Field(pattern=r"^[a-fA-F0-9-]{36}$")
    sourceProjectId: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,100}$")
    name: str = Field(max_length=120)
    customer: str = Field(default="", max_length=254)
    customerMobile: str | None = Field(default=None, max_length=40)
    customerAddress: str | None = Field(default=None, max_length=500)
    customerEmail: str | None = Field(default=None, max_length=254)
    customerGst: str | None = Field(default=None, max_length=80)
    architectContact: str | None = Field(default=None, max_length=120)
    lines: list[dict[str, Any]] = Field(min_length=1, max_length=500)
    cartQuoteGroups: list[str] | None = Field(default=None, max_length=40)
    activeQuoteGroup: str | None = Field(default=None, max_length=80)


@app.post("/api/projects/reuse-canvas")
def api_reuse_quote_canvas(body: CanvasQuoteCopyBody, request: Request) -> dict[str, Any]:
    """Create a new private draft from the open canvas; never write the source."""
    from copy import deepcopy
    from hashlib import sha256
    from uuid import UUID

    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.line_addons import is_line_cancelled
    from WEOS.factory.project_store import _belongs_to_company

    g = require_company_gst(request)
    try:
        request_key = UUID(body.requestId)
    except ValueError as exc:
        raise HTTPException(422, detail="Invalid copy request.") from exc
    name = _named_quote_title(body.name)
    customer = (body.customer or body.customerMobile or "").strip()
    if not customer:
        raise HTTPException(422, detail="Enter a customer name or mobile number.")
    fingerprint = sha256(json.dumps(body.model_dump(exclude={"requestId"}), sort_keys=True,
                                   separators=(",", ":")).encode()).hexdigest()
    copy_id = "PRJ-COPY-" + sha256(f"{g}:{request_key.hex}".encode()).hexdigest()[:32].upper()
    with _quote_cart_sync_lock:
        try:
            saved = load_project(copy_id)
        except FileNotFoundError:
            saved = None
        if saved:
            if not _belongs_to_company(saved, g, include_unscoped=False) or saved.get("canvasCopyFingerprint") != fingerprint:
                raise HTTPException(409, detail="This copy request was already used. Check Saved Quotes before starting a new copy.")
            return saved
        if body.sourceProjectId:
            try:
                _require_owned_project(body.sourceProjectId, request)
            except FileNotFoundError as exc:
                raise HTTPException(404, detail="Source quote not found.") from exc
        lines = _coerce_cart_lines(deepcopy(body.lines))
        additions = []
        for line in lines:
            if is_line_cancelled(line):
                continue
            for key in ("designPhoto", "changeFlag", "customer", "customerMobile", "customerAddress",
                        "customerEmail", "customerGst", "quotationId", "projectId", "shareToken", "approval"):
                line.pop(key, None)
                if isinstance(line.get("options"), dict):
                    line["options"].pop(key, None)
            line_id = f"copy-{request_key.hex[:12]}-{len(additions)+1}"
            line["lineId"] = line_id
            if "id" in line:
                line["id"] = line_id
            additions.append(line)
        if not additions:
            raise HTTPException(422, detail="No active designed items to copy.")
        doc = empty_project(name=name, customer=customer)
        doc.update(projectId=copy_id, companyGst=g, lines=additions,
                   canvasCopyFingerprint=fingerprint)
        for key in ("customerMobile", "customerAddress", "customerEmail", "customerGst",
                    "architectContact", "cartQuoteGroups", "activeQuoteGroup"):
            value = getattr(body, key)
            if value is not None:
                doc[key] = value
        try:
            return save_project(doc, action="reuse_canvas")
        except ValueError as exc:
            raise HTTPException(400, detail=str(exc)) from exc


@app.post("/api/projects/{project_id}/sync-cart")
def api_sync_quote_cart(project_id: str, body: QuoteCartSyncBody, request: Request) -> dict[str, Any]:
    """Append the open cart to a selected project without replacing its quote."""
    from hashlib import sha256

    from WEOS.factory.design_photo import design_photo_bytes, save_design_photo

    if body.sourceProjectId == project_id:
        raise HTTPException(400, detail="The cart already belongs to this project.")
    _require_owned_project(body.sourceProjectId, request)
    incoming = _coerce_cart_lines(body.lines, keep_preview_svg=True)
    source_ids = [str(line.get("lineId") or line.get("id") or "") for line in incoming]
    if any(not re.fullmatch(r"[A-Za-z0-9_-]{1,160}", line_id) for line_id in source_ids):
        raise HTTPException(400, detail="Each cart item needs a valid line ID.")

    with _quote_cart_sync_lock:
        _, target = _require_owned_project(project_id, request)
        existing = list(target.get("lines") or [])
        ids = {str(line.get("lineId") or line.get("id") or "") for line in existing}
        additions = []
        for source_id, line in zip(source_ids, incoming):
            # Same source item to the same destination is safe to retry.
            digest = sha256(f"{body.sourceProjectId}:{source_id}".encode()).hexdigest()
            line_id = f"synced-{digest[:32]}"
            if line_id in ids:
                continue
            line["lineId"] = line_id
            if "id" in line:
                line["id"] = line_id
            line.pop("changeFlag", None)
            photo = line.pop("designPhoto", None)
            if isinstance(line.get("options"), dict):
                option_photo = line["options"].pop("designPhoto", None)
                photo = photo or option_photo
            if isinstance(photo, dict):
                raw, mime = design_photo_bytes(body.sourceProjectId, source_id)
                if raw:
                    copied = save_design_photo(project_id, line_id, raw,
                                               filename=photo.get("filename"), content_type=mime)
                    line["designPhoto"] = {key: copied[key] for key in ("key", "url", "contentType", "filename")}
            additions.append(line)
            ids.add(line_id)
        if additions:
            target["lines"] = existing + additions
            target.pop("lastCalculation", None)
            save_project(target, action="sync-cart")
    return {"projectId": project_id, "added": len(additions)}


@app.post("/api/projects/{project_id}/duplicate")
def api_duplicate(project_id: str, request: Request, gst: str | None = None) -> dict[str, Any]:
    try:
        g, _doc = _require_owned_project(project_id, request, gst)
        dup = duplicate_project(project_id)
        if isinstance(dup, dict) and not dup.get("companyGst"):
            dup["companyGst"] = g
            return save_project(dup, bump_version=False, action="duplicate_scope")
        return dup
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/projects/{project_id}/archive")
def api_archive(project_id: str, request: Request, gst: str | None = None) -> dict[str, Any]:
    try:
        _require_owned_project(project_id, request, gst)
        return archive_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/projects/{project_id}/restore")
def api_restore(project_id: str, request: Request, gst: str | None = None) -> dict[str, Any]:
    try:
        _require_owned_project(project_id, request, gst)
        return restore_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/projects/{project_id}/status")
def api_project_set_status(
    project_id: str,
    body: ProjectStatusBody,
    request: Request,
    gst: str | None = None,
) -> dict[str, Any]:
    """Mark a project/quote status (draft → approved → rejected/cancelled)."""
    from WEOS.factory.project_store import set_project_status

    try:
        _require_owned_project(project_id, request, gst)
        return set_project_status(project_id, body.status)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class OrderCancelBody(BaseModel):
    quoteId: str = Field(min_length=1, max_length=120)
    updatedAt: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=500)
    confirm: bool = False


@app.post("/api/projects/{project_id}/cancel-order")
def api_cancel_approved_order(project_id: str, body: OrderCancelBody, request: Request) -> dict[str, Any]:
    from WEOS.factory.approved_quote_guard import ApprovedQuoteConflict
    from WEOS.factory.project_store import cancel_approved_order

    _require_owned_project(project_id, request)
    if not body.confirm:
        raise HTTPException(400, "Confirm cancellation for this approved order.")
    try:
        doc = cancel_approved_order(project_id, quote_id=body.quoteId,
                                    expected_updated_at=body.updatedAt, reason=body.reason)
    except ApprovedQuoteConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok":True,"status":"cancelled","projectId":project_id,"quoteId":body.quoteId,
            "emailSent": False, "message":"Order cancelled. Use Email customer update if you want to send a notice."}


@app.post("/api/projects/{project_id}/approve")
def api_project_approve(
    project_id: str,
    request: Request,
    background_tasks: BackgroundTasks,
    body: QuoteApproveBody | None = None,
    gst: str | None = None,
) -> dict[str, Any]:
    from WEOS.factory.project_store import load_project, set_project_status

    _, doc = _require_owned_project(project_id, request, gst)
    body = body or QuoteApproveBody()
    _check_quote_decision_target(doc, body)
    note = (body.note or "").strip() or None
    ver = body.quoteVersion
    if body.expectedQuoteId is not None:
        from WEOS.factory.customer_line_view import unpriced_quote_lines

        missing = unpriced_quote_lines(doc.get("lines"))
        if missing:
            raise HTTPException(409, detail="Pricing incomplete. Check " + ", ".join(missing) + " before approving.")
        if body.orderTerms and not (body.orderTerms.approvedAmount and body.orderTerms.approvedAmount > 0):
            raise HTTPException(409, detail="The agreed order amount must be greater than zero.")
        ver = int(doc.get("version") or 1)
    if ver and not note:
        note = f"Approved version v{int(ver)}"
    try:
        from WEOS.factory.order_account import prepare_terms

        terms = prepare_terms(doc, body.orderTerms.model_dump(exclude_none=True)) if body.orderTerms else None
        result = set_project_status(
            project_id,
            "approved",
            source="admin",
            by_name="Admin",
            note=note,
            approved_version=ver,
            order_terms=terms,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    # Rulebook v2 §3: on approval, post reusable closing leftovers (>~3 ft) once.
    try:
        from WEOS.factory.design_cost import compute_quote_design_costs

        doc = load_project(project_id)
        lines = doc.get("lines") or []
        approved_ver = result.get("approvedVersion") or ver or doc.get("approvedVersion") or doc.get("version")
        stock = compute_quote_design_costs(
            lines,
            persist_remnants=True,
            use_approved_stock=True,
            source_quote=str(project_id),
            source_version=approved_ver,
        )
        result["remnantStock"] = {
            "added": (stock.get("persistedStock") or {}).get("added"),
            "skipped": (stock.get("persistedStock") or {}).get("skipped"),
            "reason": (stock.get("persistedStock") or {}).get("reason"),
            "remnantCount": len(stock.get("remnants") or []),
            "purchaseBars": (stock.get("purchaseSummary") or {}).get("bars"),
        }
    except Exception as exc:
        result["remnantStock"] = {"ok": False, "error": str(exc)}
    _queue_order_alert(background_tasks, doc, "approved", "approved")
    return result


def _project_order_account(doc: Mapping[str, Any], *, strict_quote: bool = False) -> dict[str, Any]:
    from WEOS.factory.order_account import build_account
    from WEOS.factory.quote_share import _advances_for_project

    return build_account(doc, _advances_for_project(
        str(doc.get("customer") or ""), str(doc.get("projectId") or ""),
        str(doc.get("quotationId") or doc.get("quoteNumber") or ""), company_gst=doc.get("companyGst"), strict_quote=strict_quote,
    ))


@app.get("/api/projects/{project_id}/order-account")
def api_order_account(project_id: str, request: Request, gst: str | None = None,
                      quoteId: str | None = Query(None, max_length=120)) -> dict[str, Any]:
    _, doc = _require_owned_project(project_id, request, gst)
    current = str(doc.get("quotationId") or doc.get("quoteNumber") or project_id)
    if quoteId is not None and quoteId != current:
        raise HTTPException(409, "Select the current saved quote.")
    account = _project_order_account(doc, strict_quote=quoteId is not None)
    from WEOS.factory.order_account import quote_values
    from WEOS.factory.customer_proposal import latest_proposal
    from WEOS.factory.customer_line_view import unpriced_quote_lines
    account["quote"] = {
        "projectId": project_id,
        "customer": str(doc.get("customer") or "").strip(),
        "quotationId": str(doc.get("quotationId") or doc.get("quoteNumber") or project_id),
        "updatedAt": str(doc.get("updatedAt") or ""),
        "version": doc.get("version"),
        "status": str(doc.get("status") or "").strip().lower(),
        "unpricedItems": unpriced_quote_lines(doc.get("lines")),
        **quote_values(doc),
    }
    try:
        account["customerProposal"] = latest_proposal(doc)
    except Exception:
        _log.warning("Proposal history unavailable")
        account["customerProposal"] = None
        account["customerProposalUnavailable"] = True
    try:
        from WEOS.factory.customer_quote_views import view_summary
        account["customerView"] = view_summary(doc)
    except Exception:
        account["customerViewUnavailable"] = True
    return account



_CUSTOMER_UPDATE_LIMIT = 10 * 1024 * 1024


def _customer_update_draft(project_id: str, request: Request, kind: str, quote_id: str,
                           quote_version: int) -> dict[str, Any]:
    import re
    from hashlib import sha256
    from WEOS.factory.company_store import load_company_by_gst
    from WEOS.factory.currency import resolve_currency
    from WEOS.factory.customer_line_view import unpriced_quote_lines

    scope, doc = _require_owned_project(project_id, request)
    qid = str(doc.get("quotationId") or doc.get("quoteNumber") or "").strip()
    if (not qid or qid != quote_id.strip() or doc.get("offlineUnissued")
            or int(doc.get("version") or 1) != quote_version):
        raise HTTPException(409, detail="Select the current saved quote version before emailing this customer.")
    status = str(doc.get("status") or "").strip().lower()
    if kind == "cancellation":
        if status not in {"cancelled", "canceled"} or not doc.get("cancellation"):
            raise HTTPException(409, detail="Cancel the approved order before sending its cancellation notice.")
    elif status in {"archived", "rejected", "cancelled", "canceled"}:
        raise HTTPException(409, detail="This quote is closed. No customer email was sent.")
    email = str(doc.get("customerEmail") or "").strip()
    if not email and doc.get("customer"):
        from WEOS.factory.customer_store import load_customer_profile
        from WEOS.factory.company_workspace import recovery_mobile
        profile = load_customer_profile(str(doc["customer"]), company_gst=scope) or {}
        phone = recovery_mobile(doc.get("customerMobile"))
        if phone and phone == recovery_mobile(profile.get("phone")):
            email = str(profile.get("email") or "").strip()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise HTTPException(409, detail="Add the email on the quote, or save it on the customer profile with the same mobile as this quote.")
    vendor = load_company_by_gst(scope) or {}
    vendor_name = " ".join(str(vendor.get("companyName") or "Your vendor").split())[:90]
    customer = " ".join(str(doc.get("customer") or "Customer").split())[:90]
    currency = resolve_currency(doc, vendor)
    account = _project_order_account(doc, strict_quote=True)
    total = account["total"]
    paid = account["paid"]
    balance = account["balance"]
    if kind in {"payment", "amount"} and ((not account["approved"] and unpriced_quote_lines(doc.get("lines"))) or total <= 0):
        raise HTTPException(409, detail="Set and save a valid amount on this quote before sending a financial update.")
    if kind == "payment":
        if not account["approved"] or balance <= 0:
            raise HTTPException(409, detail="Payment reminders need an approved order with an outstanding balance.")
        title = "Payment reminder"
        msg = f"Hello {customer},\n\nThis is a reminder about the outstanding balance on quote {qid}."
        due = account.get("nextPayment") or {}
        if due.get("status") in {"Due now", "Overdue"} and due.get("due", 0) > 0:
            msg += f"\nNext payment due: {currency} {due['due']:,.2f}."
    elif kind == "amount":
        title = "Quote amount update"
        msg = f"Hello {customer},\n\nHere are the current amounts for quote {qid}."
    elif kind == "cancellation":
        title = "Order cancellation"
        reason = str((doc.get("cancellation") or {}).get("reason") or "")
        msg = f"Hello {customer},\n\nYour order against quote {qid} has been cancelled.\nReason: {reason}"
    elif kind == "progress":
        title = "Order progress update"
        msg = f"Hello {customer},\n\n{vendor_name} has a progress update for your project ({qid})."
    else:
        raise HTTPException(400, detail="Choose Payment reminder, Amount update, or Progress update.")
    if kind in {"amount", "payment"}:
        msg += f"\n\nTotal: {currency} {total:,.2f}\nReceived: {currency} {paid:,.2f}\nBalance: {currency} {balance:,.2f}"
    title += f" · {qid}"
    contact_parts = [vendor_name]
    for field, label in (("phone", "Phone"), ("email", "Email")):
        detail = " ".join(str(vendor.get(field) or "").split())[:240]
        if detail:
            contact_parts.append(f"{label}: {detail}")
    contact = "Vendor contact\n" + "\n".join(contact_parts)
    contact += "\nThis mailbox does not accept replies. Please contact the vendor directly."
    revision = sha256(json.dumps(
        [scope, project_id, qid, doc.get("version"), doc.get("updatedAt"), email, title, msg, contact],
        ensure_ascii=False, default=str,
    ).encode()).hexdigest()
    return {"recipient": email, "subject": title, "message": msg, "revision": revision,
            "vendor": vendor_name, "workspace": scope, "contact": contact}


class QuoteCustomerUpdatePreview(BaseModel):
    kind: str = Field(max_length=16)
    quoteId: str = Field(max_length=120)
    quoteVersion: int = Field(ge=1)


@app.post("/api/projects/{project_id}/customer-update/preview")
def api_quote_customer_update_preview(project_id: str, body: QuoteCustomerUpdatePreview, request: Request) -> dict[str, Any]:
    draft = _customer_update_draft(project_id, request, body.kind, body.quoteId, body.quoteVersion)
    return {key: draft[key] for key in ("recipient", "subject", "message", "revision", "contact")}


def _sanitize_customer_progress_media(raw: bytes, filename: str, mime: str) -> tuple[str, bytes, str]:
    import re
    from io import BytesIO
    from PIL import Image, ImageOps, UnidentifiedImageError

    label = re.sub(r"[^A-Za-z0-9._ -]", "", filename.rsplit("/", 1)[-1]).strip()[:60]
    label = (label.rsplit(".", 1)[0] if "." in label else label) or "progress"
    if mime in {"image/jpeg", "image/png", "image/webp"}:
        try:
            with Image.open(BytesIO(raw)) as source:
                if source.format not in {"JPEG", "PNG", "WEBP"} or source.width * source.height > 26_000_000:
                    raise ValueError
                img = ImageOps.exif_transpose(source).convert("RGB")
                img.thumbnail((2048, 2048))
                buf = BytesIO()
                img.save(buf, format="JPEG", quality=85, optimize=True)
                return label + ".jpg", buf.getvalue(), "image/jpeg"
        except (ValueError, OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
            raise HTTPException(400, detail="Use a readable JPG, PNG, or WebP photo under 26 megapixels.") from exc
    if mime in {"video/mp4", "video/quicktime", "application/octet-stream"} and (
        len(raw) >= 16 and raw[4:8] == b"ftyp" and raw[8:12] in
        {b"isom", b"iso2", b"mp41", b"mp42", b"M4V ", b"avc1", b"dash", b"qt  ", b"3gp4"}
    ):
        is_mov = raw[8:12] == b"qt  "
        return label + (".mov" if is_mov else ".mp4"), raw, ("video/quicktime" if is_mov else "video/mp4")
    raise HTTPException(400, detail="Attach only JPG, PNG, WebP, MP4 or MOV files.")


@app.post("/api/projects/{project_id}/customer-update/send")
def api_quote_customer_update_send(
    project_id: str, request: Request,
    kind: str = Form(..., max_length=16), quoteId: str = Form(..., max_length=120),
    quoteVersion: int = Form(..., ge=1), reviewedRevision: str = Form(..., max_length=64), note: str = Form("", max_length=1500),
    files: list[UploadFile] | None = File(None),
) -> dict[str, Any]:
    from WEOS.factory.company_mail import mail_configured, send_email

    draft = _customer_update_draft(project_id, request, kind, quoteId, quoteVersion)
    if reviewedRevision != draft["revision"]:
        raise HTTPException(409, detail="The quote, balance, or recipient changed. Review the updated email before sending.")
    if not mail_configured():
        raise HTTPException(503, detail="Customer email is temporarily unavailable. Nothing was sent.")
    files = files or []
    if files and kind != "progress":
        raise HTTPException(400, detail="Attachments are available only for progress updates.")
    if kind == "progress" and not files and not note.strip():
        raise HTTPException(400, detail="Write an update or attach a photo or video.")
    if len(files) > 4:
        raise HTTPException(400, detail="Attach at most four files.")
    _limit_pin_attempts(request, "customer-update-email", draft["workspace"], limit=10,
                        message="Too many customer emails. Wait five minutes before sending again.")
    total = 0
    media = []
    for file in files:
        data = file.file.read(_CUSTOMER_UPDATE_LIMIT + 1)
        total += len(data)
        if total > _CUSTOMER_UPDATE_LIMIT:
            raise HTTPException(413, detail="Keep all files together below 10 MB. Trim the video and try again.")
        media.append(_sanitize_customer_progress_media(data, file.filename or "progress", file.content_type or ""))
    if media and _customer_update_draft(project_id, request, kind, quoteId, quoteVersion)["revision"] != reviewedRevision:
        raise HTTPException(409, detail="Saved details changed while preparing the attachments. Review before sending.")
    message = draft["message"]
    if note.strip():
        message += "\n\nMessage from " + draft["vendor"] + ":\n" + note.strip()
    message += "\n\n" + draft["contact"]
    if not send_email(draft["recipient"], draft["subject"], message,
                      purpose="customer-update-" + kind, media=tuple(media), vendor=draft["vendor"]):
        raise HTTPException(502, detail="The mail service did not confirm sending. Check before retrying.")
    return {"ok": True, "message": "Update sent to the saved customer email."}

class CustomerProposalDecisionBody(BaseModel):
    decision: str
    includedGst: str | float | None = None


@app.post("/api/projects/{project_id}/customer-proposal/{proposal_id}/decision")
def api_customer_proposal_decision(
    project_id: str, proposal_id: str, body: CustomerProposalDecisionBody, request: Request, background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    from WEOS.factory.customer_proposal import ProposalConflict, decide_proposal

    _, doc = _require_owned_project(project_id, request)
    try:
        proposal = decide_proposal(doc, proposal_id=proposal_id, decision=body.decision, included_gst=body.includedGst)
    except ProposalConflict as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc
    except Exception as exc:
        _log.warning("Customer proposal decision temporarily unavailable")
        raise HTTPException(503, detail="Proposal service temporarily unavailable. Refresh and try again.") from exc
    _queue_order_alert(background_tasks, doc, "proposal", proposal_id)
    result = {"ok": True, "customerProposal": proposal}
    if proposal["status"] == "accepted":
        # Approval pins the workshop snapshot. The old remnant writer is a
        # separate inventory operation, not part of the approval transaction.
        result["remnantStock"] = {"posted": False, "reason": "not_posted_by_proposal_approval"}
    return result


class CutListPushKeys(BaseModel):
    p256dh: str
    auth: str


class CutListPushSubscription(BaseModel):
    endpoint: str
    keys: CutListPushKeys


class CutListPushRemove(BaseModel):
    endpoint: str


@app.get("/api/push/vapid-key")
def api_cutlist_push_key(request: Request) -> dict[str, Any]:
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.cutlist_push import vapid_public_key

    require_company_gst(request)
    try:
        return {"publicKey": vapid_public_key()}
    except Exception as exc:
        raise HTTPException(503, detail="Device notifications are temporarily unavailable.") from exc


@app.post("/api/push/subscription")
def api_cutlist_push_register(body: CutListPushSubscription, request: Request) -> dict[str, Any]:
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.cutlist_push import DeviceAlreadyRegistered, register_subscription

    gst = require_company_gst(request)
    token = str(request.headers.get("X-WEOS-Session") or "").strip()
    if not token:
        raise HTTPException(401, detail="Sign in to your company workspace.")
    try:
        register_subscription(gst, token, body.endpoint, body.keys.p256dh, body.keys.auth)
    except DeviceAlreadyRegistered as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, detail="Invalid browser notification subscription.") from exc
    except Exception as exc:
        raise HTTPException(503, detail="Could not enable device notifications. Try again.") from exc
    return {"ok": True}


@app.post("/api/push/test")
def api_cutlist_push_test(body: CutListPushRemove, request: Request) -> dict[str, Any]:
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.cutlist_push import test_device_alert

    gst = require_company_gst(request)
    token = str(request.headers.get("X-WEOS-Session") or "").strip()
    if not token:
        raise HTTPException(401, detail="Sign in to your company workspace.")
    _limit_pin_attempts(request, "cutlist-device-test", gst, limit=3,
                        message="Too many test alerts. Wait five minutes.")
    try:
        delivered = test_device_alert(gst, token, body.endpoint)
    except ValueError as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    if not delivered:
        raise HTTPException(502, detail="The push provider did not accept the test. Re-enable device alerts and try again.")
    return {"ok": True, "message": "Test accepted. If nothing appears, check notifications for this installed app in device settings."}


@app.delete("/api/push/subscription")
def api_cutlist_push_remove(body: CutListPushRemove, request: Request) -> dict[str, Any]:
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.cutlist_push import remove_subscription

    gst = require_company_gst(request)
    try:
        remove_subscription(gst, body.endpoint)
    except ValueError as exc:
        raise HTTPException(400, detail="Invalid browser notification subscription.") from exc
    except Exception as exc:
        raise HTTPException(503, detail="Could not disable device notifications. Try again.") from exc
    return {"ok": True}


@app.put("/api/projects/{project_id}/order-account")
def api_order_terms(project_id: str, body: OrderTermsBody, request: Request, gst: str | None = None) -> dict[str, Any]:
    from WEOS.factory.order_account import prepare_terms
    from WEOS.factory.ledger_store import CONFIRMED_STATUSES

    _, doc = _require_owned_project(project_id, request, gst)
    try:
        terms = prepare_terms(doc, body.model_dump(exclude_none=True))
        current = doc.get("orderTerms") or {}
        if (current and str(doc.get("status") or "").lower() in CONFIRMED_STATUSES
                and any(terms[key] != current.get(key) for key in ("approvedAmount", "includedGst"))):
            raise ValueError("The approved amount is locked. Record any added work as a site addition.")
        doc["orderTerms"] = terms
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc
    saved = save_project(doc, bump_version=False, action="order_terms")
    return _project_order_account(saved)


@app.post("/api/projects/{project_id}/order-adjustments")
def api_order_adjustment(project_id: str, body: OrderAdjustmentBody, request: Request, background_tasks: BackgroundTasks) -> dict[str, Any]:
    import re
    from datetime import datetime
    from uuid import UUID
    from WEOS.factory.ledger_store import CONFIRMED_STATUSES
    from WEOS.factory.order_account import IST, money, prepare_terms, record_addition

    _, doc = _require_owned_project(project_id, request, None)
    actual_quote = str(doc.get("quotationId") or doc.get("quoteNumber") or "")
    if not actual_quote or body.quoteId != actual_quote:
        raise HTTPException(409, "Reopen the exact saved quote before adding an adjustment.")
    if str(doc.get("status") or "").lower() not in CONFIRMED_STATUSES:
        raise HTTPException(409, "Approve this quote before recording an adjustment.")
    try:
        entry_id = UUID(body.requestId)
        reason = body.reason.strip()
        if not reason or not re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,2})?", body.amount):
            raise ValueError("Enter a reason and a positive final amount, up to two decimals.")
        value = money(body.amount)
        if value <= 0:
            raise ValueError("Enter a positive adjustment amount.")
        signed = -value if body.kind == "deduction" else value
        row = {"id":str(entry_id),"adjustmentKind":body.kind,"quoteId":actual_quote,"productType":reason,"size":"","qty":1,
               "rate":float(signed),"amount":float(signed),"date":datetime.now(IST).date().isoformat(),
               "note":""}
        record_addition(project_id, row, approved_total=prepare_terms(doc, doc.get("orderTerms") or {})["approvedAmount"])
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    _queue_order_alert(background_tasks, doc, "extra", str(entry_id))
    return _project_order_account(doc, strict_quote=True)


@app.post("/api/projects/{project_id}/order-quote-attachments")
async def api_add_supplemental_quote(
    project_id: str, request: Request, background_tasks: BackgroundTasks, file: UploadFile | None = File(None), quoteId: str = Form(...),
    title: str = Form(...), amount: str = Form(...), requestId: str = Form(...),
    qty: str = Form("1", max_length=12), size: str = Form("", max_length=120),
    note: str = Form("", max_length=500),
    taxMode: Literal["off", "include", "exclude"] = Form("off"),
    taxPercent: str = Form("18", max_length=6),
    photos: list[UploadFile] | None = File(None),
) -> dict[str, Any]:
    import re
    from datetime import datetime
    from hashlib import sha256
    from uuid import UUID
    from WEOS.factory.ledger_store import CONFIRMED_STATUSES
    from WEOS.factory.order_account import IST, money, prepare_terms, record_addition
    from WEOS.factory.order_quote_attachment import MAX_FILE, validated_quote_file

    _, doc = _require_owned_project(project_id, request, None)
    qid = str(doc.get("quotationId") or doc.get("quoteNumber") or "")
    if not qid or qid != quoteId or str(doc.get("status") or "").lower() not in CONFIRMED_STATUSES:
        raise HTTPException(409, "Select the exact approved order before adding a supplemental quote.")
    title = title.strip()
    try:
        entry_id = str(UUID(requestId))
        if not title or len(title) > 120 or not re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,2})?", amount):
            raise ValueError("Enter a title and the final amount separately.")
        value = money(amount)
        if value <= 0:
            raise ValueError("Enter a positive final amount.")
        if not re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,2})?", qty) or money(qty) <= 0:
            raise ValueError("Enter a positive quantity, up to two decimals.")
        if taxMode != "off" and (not re.fullmatch(r"[0-9]{1,2}(?:\.[0-9]{1,2})?", taxPercent)
                                 or not 0 < money(taxPercent) <= 28):
            raise ValueError("Enter the GST percentage, up to 28%.")
        tax_rate = 0 if taxMode == "off" else money(taxPercent)
        gst = money(value * tax_rate / (100 + tax_rate if taxMode == "include" else 100))
        total = value + gst if taxMode == "exclude" else value
        raw = await file.read(MAX_FILE + 1) if file else None
        attachment = validated_quote_file(raw, file.filename or "") if file else None
        photos = photos or []
        if len(photos) > 4:
            raise ValueError("Choose up to four photos.")
        total_bytes = len(raw or b"")
        photo_meta, photo_blobs = [], []
        for photo in photos:
            image = await photo.read(MAX_FILE + 1 - total_bytes)
            total_bytes += len(image)
            if total_bytes > MAX_FILE:
                raise ValueError("Keep the PDF / Excel and photos below 8 MB in total.")
            if photo.content_type not in {"image/jpeg","image/png","image/webp"}:
                raise ValueError("Choose JPG, PNG, or WebP photos.")
            filename, data, mime = _sanitize_customer_progress_media(image, photo.filename or "", photo.content_type)
            photo_meta.append({"filename":filename,"contentType":mime,"size":len(data),"sha256":sha256(data).hexdigest()})
            photo_blobs.append(data)
        row = {"id":entry_id, "adjustmentKind":"charge", "quoteId":qid,"productType":title,
               "size":size.strip(), "qty":float(money(qty)), "rate":float(money(total / money(qty))),
               "amount":float(total),"date":datetime.now(IST).date().isoformat(),"note":note.strip(),
               "gstAmount":float(gst), "gstPercent":float(tax_rate),
               **({"attachment":attachment} if attachment else {}),
               **({"photos":photo_meta} if photo_meta else {})}
        record_addition(project_id,row,approved_total=prepare_terms(doc,doc.get("orderTerms") or {})["approvedAmount"],
                        blob=raw,photo_blobs=photo_blobs)
    except ValueError as exc:
        raise HTTPException(400,str(exc)) from exc
    _queue_order_alert(background_tasks, doc, "extra", str(entry_id))
    return _project_order_account(doc,strict_quote=True)


def _supplemental_quote_download(doc, adjustment_id: str, photo: int = 0):
    from uuid import UUID
    from WEOS.db.durable_store import get_blob, get_json

    try:
        aid = str(UUID(adjustment_id))
    except ValueError as exc:
        raise HTTPException(404,"Attachment not found.") from exc
    key = f"order-addition:{doc['projectId']}:{aid}"
    meta = get_json(key) or {}
    qid = str(doc.get("quotationId") or doc.get("quoteNumber") or "")
    if not isinstance(meta, dict) or meta.get("quoteId") != qid:
        raise HTTPException(404,"Attachment not found.")
    if photo:
        if photo < 1 or photo > len(meta.get("photos") or []):
            raise HTTPException(404,"Attachment not found.")
        key = f"order-addition-photo:{doc['projectId']}:{aid}:{photo}"
    elif not meta.get("attachment"):
        raise HTTPException(404,"Attachment not found.")
    item = get_blob(key)
    if not item:
        raise HTTPException(404,"Attachment not found.")
    raw, mime, filename = item
    return Response(content=raw, media_type=mime, headers={
        **_PUBLIC_QUOTE_HEADERS, "Content-Disposition":_pdf_disposition("attachment", filename or "Quote"),
        "X-Content-Type-Options":"nosniff", "Content-Security-Policy":"sandbox",
    })


@app.get("/q/{ref}/order-quote-attachments/{adjustment_id}")
def api_download_customer_supplemental_quote(ref: str, adjustment_id: str, request: Request, photo: int = 0) -> Response:
    doc = _panel_quote(ref)
    if not _panel_viewer(request,doc):
        raise HTTPException(403,detail="Verify your email to open this attachment.")
    return _supplemental_quote_download(doc,adjustment_id,photo)


@app.get("/api/projects/{project_id}/order-quote-attachments/{adjustment_id}")
def api_download_vendor_supplemental_quote(project_id: str, adjustment_id: str, request: Request, photo: int = 0) -> Response:
    _, doc = _require_owned_project(project_id, request, None)
    return _supplemental_quote_download(doc,adjustment_id,photo)


@app.post("/api/projects/{project_id}/order-additions")
def api_order_addition(project_id: str, body: OrderAdditionBody, request: Request, background_tasks: BackgroundTasks, gst: str | None = None) -> dict[str, Any]:
    from uuid import UUID
    from WEOS.factory.ledger_store import CONFIRMED_STATUSES
    from WEOS.factory.order_account import money, order_date, record_addition

    _, doc = _require_owned_project(project_id, request, gst)
    if str(doc.get("status") or "").lower() not in CONFIRMED_STATUSES:
        raise HTTPException(409, detail="Approve this quote before recording site additions.")
    try:
        entry_id = UUID(body.requestId)
        quantity, rate = money(body.qty), money(body.rate)
        day = order_date(body.date)
        if quantity <= 0 or rate < 0 or not day or not body.productType.strip() or not body.size.strip():
            raise ValueError("Product, size, date, positive quantity and nonnegative rate are required.")
        row = {"id": str(entry_id), "productType": body.productType.strip()[:120],
               "size": body.size.strip()[:120], "qty": float(quantity), "rate": float(rate),
               "amount": float(money(quantity * rate)), "date": day.isoformat(), "note": body.note.strip()[:500]}
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc
    try:
        record_addition(project_id, row)
    except ValueError as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    _queue_order_alert(background_tasks, doc, "extra", str(entry_id))
    return _project_order_account(doc)


@app.post("/api/projects/{project_id}/reject")
def api_project_reject(
    project_id: str,
    request: Request,
    body: QuoteRejectBody | None = None,
    gst: str | None = None,
) -> dict[str, Any]:
    """Un-approve: status=rejected, excluded from turnover; history + advances kept."""
    _, current = _require_owned_project(project_id, request, gst)
    body = body or QuoteRejectBody()
    _check_quote_decision_target(current, body)
    if not body.confirm:
        raise HTTPException(status_code=400, detail="Confirm reject to un-approve this quote.")
    from WEOS.factory.project_store import load_project, set_project_status

    try:
        doc = set_project_status(project_id, "rejected", source="admin", by_name="Admin", note=body.note)
        if body.note:
            try:
                live = load_project(project_id)
                live["rejectNote"] = str(body.note).strip()
                from WEOS.factory.project_store import save_project

                doc = save_project(live, bump_version=False, action="reject_note")
            except Exception:
                pass
        return doc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/projects/{project_id}/pack")
def api_project_pack(project_id: str, gst: str | None = Query(None)) -> dict[str, Any]:
    from WEOS.factory.project_pack import list_pack

    try:
        return list_pack(project_id, company_gst=gst)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@app.post("/api/projects/{project_id}/pack/updates")
def api_project_pack_update(project_id: str, body: PackUpdateBody, gst: str | None = Query(None)) -> dict[str, Any]:
    from WEOS.factory.project_pack import add_update

    try:
        item = add_update(
            project_id,
            body.text,
            date=body.date,
            company_gst=gst or body.gstNo,
        )
        return {"ok": True, "item": item}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/projects/{project_id}/pack/files")
async def api_project_pack_file(
    project_id: str,
    file: UploadFile = File(...),
    kind: str = Query("photo"),
    note: str | None = Query(None),
    date: str | None = Query(None),
    gst: str | None = Query(None),
) -> dict[str, Any]:
    from WEOS.factory.project_pack import MAX_BYTES, add_file, normalise_kind

    raw = await file.read(MAX_BYTES + 1)
    filename, content_type = file.filename, file.content_type
    try:
        if normalise_kind(kind) == "video":
            if len(raw) > MAX_BYTES:
                raise ValueError("File too large (max 15 MB)")
            filename, raw, content_type = _sanitize_customer_progress_media(
                raw, file.filename or "progress.mp4", file.content_type or "application/octet-stream")
            if not content_type.startswith("video/"):
                raise ValueError("Choose a readable MP4 or MOV video.")
        item = add_file(
            project_id,
            kind=kind,
            raw=raw,
            filename=filename,
            content_type=content_type,
            note=note,
            date=date,
            company_gst=gst,
        )
        return {"ok": True, "item": item}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.delete("/api/projects/{project_id}/pack/{item_id}")
def api_project_pack_delete(project_id: str, item_id: str, gst: str | None = Query(None)) -> dict[str, Any]:
    from WEOS.factory.project_pack import delete_item

    try:
        return delete_item(project_id, item_id, company_gst=gst)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@app.get("/api/projects/{project_id}/pack/files/{item_id}")
def api_project_pack_get_file(project_id: str, item_id: str) -> Response:
    from WEOS.factory.project_pack import get_file

    raw, ct, fname, item = get_file(project_id, item_id)
    if not raw:
        raise HTTPException(status_code=404, detail="File not found")
    name = fname or (item or {}).get("filename") or "file"
    return Response(
        content=raw,
        media_type=ct or "application/octet-stream",
        headers={"Content-Disposition": f'inline; filename="{name}"'},
    )


@app.post("/api/projects/{project_id}/undo")
def api_undo(project_id: str, request: Request) -> dict[str, Any]:
    _require_owned_project(project_id, request)
    try:
        return undo_project(project_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/projects/{project_id}/redo")
def api_redo(project_id: str, request: Request) -> dict[str, Any]:
    _require_owned_project(project_id, request)
    try:
        return redo_project(project_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/projects/{project_id}/history")
def api_history(project_id: str) -> dict[str, Any]:
    return {"projectId": project_id, "history": project_history(project_id)}


@app.post("/api/projects/{project_id}/calculate")
def api_project_calculate(project_id: str, body: ProjectCalculateOpts | None = None) -> dict[str, Any]:
    try:
        doc = load_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    optimize = True if body is None else body.optimize
    persist = True if body is None else bool(getattr(body, "persist", True))
    if body is not None and body.quotationId:
        doc["quotationId"] = body.quotationId
    if body is not None and body.lines is not None:
        doc["lines"] = _coerce_cart_lines(body.lines, existing=doc.get("lines"), keep_preview_svg=True)
    # Live canvas uses /api/preview + designer quotes — do not regenerate SVG here.
    result = calculate_project(doc, optimize=optimize, include_preview=False)
    doc["quotationId"] = result["quotationId"]
    from WEOS.factory.ledger_store import CONFIRMED_STATUSES
    if not doc.get("orderTerms") or str(doc.get("status") or "").lower() not in CONFIRMED_STATUSES:
        doc["status"] = "active"
    doc["lastCalculation"] = {
        "quotationId": result["quotationId"],
        "price": result["price"],
        "combined": result["combined"],
        "optimization": result.get("optimization"),
        "lines": result.get("lines"),
    }
    for i, ln in enumerate(doc.get("lines") or []):
        if i < len(result["lines"]):
            ln["lineId"] = result["lines"][i].get("lineId", ln.get("lineId"))
    saved = doc
    if persist:
        try:
            saved = save_project(doc, action="calculate")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    # If quote-number versioning folded into another project, surface the live id.
    live_id = saved.get("projectId") or project_id
    if persist and doc.get("customer"):
        try:
            from WEOS.factory.customer_rates import save_quote_line_rates

            save_quote_line_rates(str(doc["customer"]), doc.get("lines") or [])
        except Exception:
            _log.exception("Failed to save explicit quote-line customer rates")
    result["project"] = {
        "projectId": saved.get("projectId"),
        "version": saved.get("version"),
        "name": saved.get("name"),
        "status": saved.get("status"),
        "quoteNumberVersioned": bool(saved.get("quoteNumberVersioned")),
    }
    result["projectId"] = saved.get("projectId")
    result["version"] = saved.get("version")
    result["quoteNumberVersioned"] = bool(saved.get("quoteNumberVersioned"))
    result["links"] = {
        "quotation": f"/api/projects/{live_id}/quotation",
        "customerPdf": f"/api/projects/{live_id}/customer-pdf",
        "factoryPdf": f"/api/projects/{live_id}/factory-pdf",
    }
    return result


@app.get("/api/projects/{project_id}/quotation")
def api_quotation(project_id: str) -> dict[str, Any]:
    try:
        doc = load_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    result = calculate_project(doc, optimize=True, include_preview=False)
    return {
        "projectId": project_id,
        "quotationId": result["quotationId"],
        "customer": doc.get("customer"),
        "name": doc.get("name"),
        "price": result["price"],
        "combined": result["combined"],
        "lines": [
            {
                "lineId": ln.get("lineId"),
                "displayName": ln.get("displayName"),
                "width": ln.get("width"),
                "height": ln.get("height"),
                "qty": ln.get("qty"),
                "options": ln.get("options"),
                "price": ln.get("price"),
                "category": ln.get("category"),
            }
            for ln in result["lines"]
        ],
        "optimization": result.get("optimization"),
        "links": {
            "customerPdf": f"/api/projects/{project_id}/customer-pdf",
            "factoryPdf": f"/api/projects/{project_id}/factory-pdf",
        },
    }


@app.post("/api/quote/cart-pdf/{kind}")
def api_cart_pdf(kind: str, body: CartPdfExportBody, request: Request) -> Response:
    """Quote or no-rate factory PDF, with no quote save or number allocation."""
    from copy import deepcopy
    from datetime import datetime, timezone

    from WEOS.factory.project_store import _belongs_to_company
    from WEOS.factory.tenant_catalogue import vendor_gst

    gst = vendor_gst.get()
    if not gst:
        raise HTTPException(status_code=401, detail="Log in to a company workspace before exporting.")
    if kind not in ("customer", "factory"):
        raise HTTPException(status_code=404, detail="Unknown PDF format.")
    lines = _coerce_cart_lines(body.lines, keep_preview_svg=True)
    def has_products(rows):
        return any(not line.get("cancelled") and not line.get("isCancelled")
                   and str(line.get("status") or "").lower() not in ("cancelled", "canceled")
                   for line in rows or [] if isinstance(line, Mapping))

    existing = None
    if body.sourceProjectId:
        try:
            existing = load_project(body.sourceProjectId)
        except FileNotFoundError:
            pass
        if not existing or not _belongs_to_company(existing, gst, include_unscoped=False):
            raise HTTPException(status_code=404, detail="Saved quote not found in this workspace.")
        if existing.get("offlineUnissued"):
            raise HTTPException(409, detail="Add a real bill-to and use Save Quote before exporting this draft.")

    if existing and kind == "customer":
        if not has_products(existing.get("lines")) and not existing.get("packageQuotes"):
            raise HTTPException(400, "The saved quote has no products to export.")
        # A QR identifies only the committed quote. Never attach it to unsaved
        # cart lines, a changed bill-to, or terms sent by the caller.
        if body.sourceProjectRevision and str(existing.get("updatedAt") or "") != body.sourceProjectRevision:
            raise HTTPException(409, detail="The saved quote changed. Reopen it before exporting with its QR.")
        for field in ("description", "terms"):
            current_copy = getattr(body, field)
            if (body.sourceProjectRevision and current_copy is not None
                    and current_copy.strip() != str(existing.get(field) or "").strip()):
                raise HTTPException(409, detail="Description or terms differ from the saved quote. "
                                                "Keep your text and use Save changes before exporting.")
        from WEOS.factory.quote_share import _index_share_token, find_project_by_share_token, is_opaque_share_token
        wants_qr = body.includeQuoteQr is not False
        token = str(existing.get("shareToken") or existing.get("quoteShareToken") or "")
        bound = find_project_by_share_token(token) if wants_qr and is_opaque_share_token(token) else None
        if not bound and body.includeQuoteQr is True and body.sourceProjectRevision and is_opaque_share_token(token):
            # Repair a missing index for the existing saved token, without
            # resaving the quote or replacing any previously issued URL.
            _index_share_token(token, existing)
            bound = find_project_by_share_token(token)
        qr_ready = bool(bound and bound.get("projectId") == existing.get("projectId")
                        and _belongs_to_company(bound, gst, include_unscoped=False))
        doc = deepcopy(existing)
        doc["pdfPriceDisplay"] = body.pdfPriceDisplay
        doc["pdfLineUnits"] = body.pdfLineUnits or {}
        response = _render_project_pdf(doc, doc["projectId"], kind, body.brand, None,
                                       request=request, read_only=True, include_quote_qr=qr_ready)
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Quote-Scan-Status"] = (
            "ready" if qr_ready else "omitted" if not wants_qr else "qr-unavailable"
        )
        return response

    if not has_products(lines):
        raise HTTPException(status_code=400, detail="Add products to the cart before exporting.")
    stamp = datetime.now(timezone.utc).isoformat()
    doc = deepcopy(existing) if existing else {
        "projectId": "draft",
        "status": "draft",
        "createdAt": stamp,
        "updatedAt": stamp,
        "quotationId": (body.quotationId or "").strip() or "DRAFT",
    }
    # Whitelist the bill-to and commercial data. Company identity and any saved
    # public reference come from the authenticated workspace, not the request.
    for key in ("customer", "name", "customerMobile", "customerAddress", "customerEmail", "customerGst",
                "architectContact", "description", "terms", "quoteDiscount", "cartQuoteGroups", "activeQuoteGroup"):
        value = getattr(body, key)
        if value is not None:
            doc[key] = value
    if body.quoteCharges is not None:
        from WEOS.factory.quote_charges import normalize_quote_charges
        doc["quoteCharges"] = normalize_quote_charges(body.quoteCharges)
    doc.update(lines=lines, companyGst=gst)
    if kind == "customer":
        doc["pdfPriceDisplay"] = body.pdfPriceDisplay
        doc["pdfLineUnits"] = body.pdfLineUnits or {}
    response = _render_project_pdf(doc, doc["projectId"], kind, body.brand, None,
                                   request=request, read_only=True, unpublished=True)
    response.headers["Cache-Control"] = "private, no-store"
    if kind == "customer":
        response.headers["X-Quote-Scan-Status"] = "unsaved-cart"
    return response




def _quote_pdf_job_key(export_id: str, request: Request):
    from WEOS.factory.pdf_export_jobs import key_for
    from WEOS.factory.tenant_catalogue import vendor_gst

    gst, token = vendor_gst.get(), request.headers.get("X-WEOS-Session")
    if not gst or not token:
        raise HTTPException(401, "Log in to a company workspace before exporting.")
    if not re.fullmatch(r"[a-f0-9]{32}", export_id):
        raise HTTPException(404, "Export not found.")
    return key_for(gst, token, export_id)


@app.post("/api/quote/customer-pdf-jobs/{export_id}", status_code=202)
def api_start_quote_pdf_job(export_id: str, body: CartPdfExportBody, request: Request):
    from hashlib import sha256
    from WEOS.factory.pdf_export_jobs import enqueue

    key = _quote_pdf_job_key(export_id, request)
    fingerprint = sha256(body.model_dump_json().encode()).hexdigest()
    enqueue(key, fingerprint, lambda: api_cart_pdf("customer", body, request))
    return JSONResponse({"status": "accepted"}, status_code=202,
                        headers={"Cache-Control": "private, no-store"})


@app.get("/api/quote/customer-pdf-jobs/{export_id}")
def api_get_quote_pdf_job(export_id: str, request: Request):
    from WEOS.factory.pdf_export_jobs import result

    return result(_quote_pdf_job_key(export_id, request))


class QuoteEmailBody(CartPdfExportBody):
    # The browser displays this address before sending. It cannot override To.
    confirmationEmail: str = Field("",max_length=254)
    deliveryMode: Literal["company", "auto", "party"] = "company"
    reviewedRevision: str = Field("",max_length=64)


class DocumentMailSetting(BaseModel):
    enabled: bool


class ReceiptMailBody(BaseModel):
    deliveryMode: Literal["company", "auto", "party"] = "company"
    confirmationEmail: str = Field("",max_length=254)
    reviewedRevision: str = Field("",max_length=64)


def _saved_document_party(scope, doc):
    from WEOS.factory.document_mail import valid_address
    from WEOS.factory.customer_store import load_customer_profile
    from WEOS.factory.company_workspace import recovery_mobile
    email = valid_address(doc.get("customerEmail"))
    if not email and doc.get("customer"):
        profile = load_customer_profile(str(doc["customer"]), company_gst=scope) or {}
        phone = recovery_mobile(doc.get("customerMobile"))
        if phone and phone == recovery_mobile(profile.get("phone")):
            email = valid_address(profile.get("email"))
    if not email:
        raise HTTPException(409,"Save the party's correct email on the quote/customer profile first.")
    return email


def _document_company(scope):
    from WEOS.factory.company_store import load_company_by_gst
    company = load_company_by_gst(scope,strict=True)
    if not company:
        raise HTTPException(503,"Company settings unavailable.")
    return company


def _document_draft(scope, doc, *, party, receipt=None):
    from WEOS.factory.document_mail import draft, valid_address
    from WEOS.factory.currency import resolve_currency
    company = _document_company(scope)
    email = _saved_document_party(scope,doc) if party else valid_address(company.get("email"))
    if not email:
        raise HTTPException(409,"Save your registered company email before sending.")
    from hashlib import sha256
    message=draft(company,doc,recipient=email,party=party,currency=resolve_currency(doc,company),**(receipt or {}))
    message["revision"]=sha256(json.dumps([scope,doc.get("projectId"),doc.get("updatedAt"),message],sort_keys=True).encode()).hexdigest()
    return message


@app.get("/api/advance-costs/document-mail-settings")
def api_document_mail_settings(request: Request):
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.document_mail import copy_enabled
    return {"enabled":copy_enabled(require_company_gst(request))}


@app.put("/api/advance-costs/document-mail-settings")
def api_set_document_mail_settings(body: DocumentMailSetting,request: Request):
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.document_mail import set_enabled
    return set_enabled(require_company_gst(request),body.enabled)


@app.get("/api/projects/{project_id}/document-email-preview")
def api_quote_document_preview(project_id: str,request: Request):
    scope,doc=_require_owned_project(project_id,request)
    return _document_draft(scope,doc,party=True)


def _document_email_attachment(pdf):
    from email.message import Message
    if not pdf.body.startswith(b"%PDF-"):
        raise HTTPException(502,"The PDF could not be generated. No email was sent.")
    if len(pdf.body)>12*1024*1024:
        raise HTTPException(413,"PDF too large to email here. Download it instead.")
    hdr=Message()
    hdr["Content-Disposition"]=pdf.headers.get("Content-Disposition","attachment")
    filename=re.sub(r"[/\\\x00-\x1f]"," ",hdr.get_filename() or "WEOS document.pdf").strip()[:140]
    if not filename.lower().endswith(".pdf"):filename+=".pdf"
    return filename,pdf.body


@app.post("/api/quote/email-copy")
def api_email_quote_copy(body: QuoteEmailBody, request: Request) -> dict[str, Any]:
    """Automatic company copies only for unchanged saved final PDFs.
    A customer PDF is sent only after explicit review of the saved contact.
    """
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.document_mail import copy_enabled,send_once
    from WEOS.factory.document_mail import draft as make_draft,valid_address
    from WEOS.factory.company_mail import send_email,mail_configured
    scope=require_company_gst(request)
    auto=body.deliveryMode=="auto"
    party=body.deliveryMode=="party"
    if auto and not copy_enabled(scope):
        return {"sent":False,"disabled":True}
    doc={}
    if body.sourceProjectId:
        _,doc=_require_owned_project(body.sourceProjectId,request)
    if auto or party:
        if not doc or not body.sourceProjectRevision or str(doc.get("updatedAt") or "")!=body.sourceProjectRevision:
            raise HTTPException(409,"Save and refresh the quote before emailing the final PDF.")
        message=_document_draft(scope,doc,party=party)
    else:
        company=_document_company(scope)
        email=valid_address(company.get("email"))
        if not email: raise HTTPException(409,"Save your registered company email before sending.")
        message=make_draft(company,doc,recipient=email)
    if body.deliveryMode=="party" and body.reviewedRevision!=message.get("revision"):
        raise HTTPException(409,"Saved document or draft changed. Review it again before sending.")
    if not auto and body.confirmationEmail.strip().casefold()!=message["recipient"].casefold():
        raise HTTPException(409,"The email changed. Review the recipient again before sending.")
    if not mail_configured():
        raise HTTPException(503,"Quote email unavailable. The PDF is still downloadable.")
    _limit_pin_attempts(request,"email-quote",scope,limit=12,message="Too many quote emails. Wait five minutes.")
    pdf=api_cart_pdf("customer",body,request)
    attachment=_document_email_attachment(pdf)
    if auto or party:
        # Saved revision + export settings distinguish actual final documents.
        event=["quote",body.sourceProjectId,body.sourceProjectRevision,
               body.pdfPriceDisplay,body.pdfLineUnits,body.includeQuoteQr,body.brand]
        return send_once(scope,event,message,attachment)
    if not send_email(message["recipient"],message["subject"],message["message"],purpose="quote-pdf",attachment=attachment,vendor=message["vendor"]):
        raise HTTPException(502,"Mail not confirmed; check the inbox before retrying.")
    return {"sent":True,"message":"Quote PDF sent to your registered company email."}


@app.get("/api/projects/{project_id}/customer-pdf")
def api_customer_pdf(
    project_id: str,
    request: Request,
    brand: str | None = Query(None),
    templateId: str | None = Query(None),
) -> Response:
    try:
        # Inline so Print / scan / browser open the same A4 quote PDF (not a download).
        return _pdf_response(project_id, "customer", brand=brand, template_id=templateId, request=request, inline=True)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/projects/{project_id}/customer-pdf")
def api_customer_pdf_post(
    project_id: str,
    request: Request,
    body: PdfExportBody | None = None,
    brand: str | None = Query(None),
    templateId: str | None = Query(None),
) -> Response:
    try:
        overlay = (body.model_dump() if body is not None else {}) or {}
        return _pdf_response(
            project_id,
            "customer",
            brand=brand or overlay.get("brand"),
            template_id=templateId or overlay.get("templateId"),
            request=request,
            overlay=overlay,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/projects/{project_id}/factory-pdf")
def api_factory_pdf(
    project_id: str,
    request: Request,
    brand: str | None = Query(None),
    templateId: str | None = Query(None),
) -> Response:
    try:
        return _pdf_response(project_id, "factory", brand=brand, template_id=templateId, request=request)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/projects/{project_id}/factory-pdf")
def api_factory_pdf_post(
    project_id: str,
    request: Request,
    body: PdfExportBody | None = None,
    brand: str | None = Query(None),
    templateId: str | None = Query(None),
) -> Response:
    try:
        overlay = (body.model_dump() if body is not None else {}) or {}
        return _pdf_response(
            project_id,
            "factory",
            brand=brand or overlay.get("brand"),
            template_id=templateId or overlay.get("templateId"),
            request=request,
            overlay=overlay,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/projects/{project_id}/lines/{line_id}/design-photo")
async def api_upload_design_photo(
    project_id: str,
    line_id: str,
    file: UploadFile = File(...),
) -> dict[str, Any]:
    from WEOS.factory.design_photo import save_design_photo
    from WEOS.factory.project_store import load_project, save_project

    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty upload")
    try:
        info = save_design_photo(
            project_id,
            line_id,
            raw,
            filename=file.filename,
            content_type=file.content_type,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        doc = load_project(project_id)
        for ln in doc.get("lines") or []:
            if isinstance(ln, dict) and str(ln.get("lineId") or "") == str(line_id):
                ln["designPhoto"] = {
                    "key": info.get("key"),
                    "url": info.get("url"),
                    "contentType": info.get("contentType"),
                    "filename": info.get("filename"),
                }
                break
        else:
            # Line not saved yet — still return the blob ref for the cart to attach.
            pass
        save_project(doc, action="design-photo")
    except FileNotFoundError:
        pass
    except Exception:
        _log.exception("design photo project attach failed")
    return info


@app.get("/api/projects/{project_id}/lines/{line_id}/design-photo")
def api_get_design_photo(project_id: str, line_id: str) -> Response:
    from WEOS.factory.design_photo import design_photo_bytes

    raw, mime = design_photo_bytes(project_id, line_id)
    if not raw:
        raise HTTPException(status_code=404, detail="No design photo uploaded")
    return Response(content=raw, media_type=mime or "image/jpeg")


@app.delete("/api/projects/{project_id}/lines/{line_id}/design-photo")
def api_delete_design_photo(project_id: str, line_id: str) -> dict[str, Any]:
    from WEOS.factory.design_photo import delete_design_photo
    from WEOS.factory.project_store import load_project, save_project

    ok = delete_design_photo(project_id, line_id)
    try:
        doc = load_project(project_id)
        for ln in doc.get("lines") or []:
            if isinstance(ln, dict) and str(ln.get("lineId") or "") == str(line_id):
                ln.pop("designPhoto", None)
                if isinstance(ln.get("options"), dict):
                    ln["options"].pop("designPhoto", None)
        save_project(doc, action="design-photo-clear")
    except Exception:
        _log.exception("design photo clear on project failed")
    return {"ok": ok}


def _public_ledger_html(record: dict[str, Any], request: Request) -> HTMLResponse:
    from WEOS.factory.ledger_pdf import render_ledger_html
    from WEOS.factory.ledger_store import build_ledger

    cust = ((record.get("customer") or {}).get("name") or "").strip()
    if not cust:
        raise HTTPException(status_code=404, detail="No customer on this quote")
    gst = ((record.get("company") or {}).get("gstNo") or "").strip()
    if not gst:
        raise HTTPException(status_code=404, detail="Ledger unavailable")
    try:
        ledger = build_ledger(cust, company_gst=gst)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception:
        ledger = build_ledger(cust)
    co = dict(record.get("company") or {})
    if co.get("name") and not co.get("companyName"):
        co["companyName"] = co["name"]
    html = render_ledger_html(ledger, co, base_url=_public_base_url(request))
    return HTMLResponse(html)


# Back-compat aliases
@app.get("/api/projects/{project_id}/pdf/customer")
def api_pdf_customer_alias(project_id: str, request: Request, brand: str | None = Query(None)) -> Response:
    return api_customer_pdf(project_id, request, brand=brand)


@app.get("/api/projects/{project_id}/pdf/factory")
def api_pdf_factory_alias(project_id: str, request: Request, brand: str | None = Query(None)) -> Response:
    return api_factory_pdf(project_id, request, brand=brand)


def _public_quote_summary(record: dict[str, Any]) -> dict[str, Any]:
    """Public link shows the offered quote; account data stays behind verification."""
    clean = dict(record)
    clean.update(advances=[], advanceCount=0, totalAdvance=None, balance=None, balanceWithGst=None,
                 ledgerPdfUrl=None, ledgerHtmlUrl=None, customerAccountLocked=True)
    clean.pop("accessGrants", None)
    clean.pop("_railingStockByLine", None)
    # Project pack may contain bills or other payment documents.
    clean["pack"] = {}
    clean["customerPdfUrl"] = f"/q/{clean['shareToken']}/all.pdf" if clean.get("shareToken") else None
    return clean


_PUBLIC_QUOTE_HEADERS = {
    "Cache-Control": "private, no-store",
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex, nofollow, noarchive",
}


def _public_scoped_quote_pdf(doc: dict[str, Any], request: Request) -> Response:
    from WEOS.factory.tenant_catalogue import vendor_gst
    from WEOS.factory.company_store import normalise_gstin

    scope = vendor_gst.set(normalise_gstin(doc.get("companyGst")) or None)
    try:
        return _render_project_pdf(doc, str(doc["projectId"]), "customer", request=request,
                                   inline=True, scanner=True, read_only=True)
    finally:
        vendor_gst.reset(scope)


def _public_scan_response(ref: str, request: Request, *, fmt: str | None = None) -> Response:
    """Accept only the saved opaque token, never a printable quote/project ID."""
    from WEOS.factory.quote_share import build_public_quote_record, resolve_public_ref, render_scan_html

    doc = resolve_public_ref(ref)
    if not doc:
        return HTMLResponse(
            '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" '
            'content="width=device-width, initial-scale=1"><title>Quote unavailable</title>'
            '<h1>Quote link unavailable</h1>'
            '<p>Please ask your supplier to resend the latest secure link or reissue the quote PDF.</p></html>',
            status_code=404, headers=_PUBLIC_QUOTE_HEADERS,
        )
    kind = (fmt or "").strip().lower()
    if kind in {"pdf", "download", "file", "all", "pack", "allpdf"}:
        response = _public_scoped_quote_pdf(doc, request)
        response.headers.update(_PUBLIC_QUOTE_HEADERS)
        return response
    record = build_public_quote_record(ref)
    if not record:
        raise HTTPException(404, detail="Quote not found.", headers=_PUBLIC_QUOTE_HEADERS)
    _record_verified_quote_view(request, doc, format_name=kind)
    clean = _verified_order_record(doc, record)
    clean["customerSessionVerified"] = True
    clean["delegateView"] = _panel_delegate(request,doc) and not _panel_customer(request,doc,required=False)
    from WEOS.factory.customer_quote_delegate import role_for
    clean["dualDecisionEnabled"] = bool(role_for(doc))
    return HTMLResponse(render_scan_html(clean, base_url=_public_base_url(request)),
                        headers=_PUBLIC_QUOTE_HEADERS)


@app.get("/q/{ref}/ledger")
@app.get("/scan/{ref}/ledger")
def public_quote_ledger(ref: str, request: Request) -> Response:
    """Public customer ledger HTML (card layout, same language as scan)."""
    return _public_scan_response(ref, request, fmt="ledger")


def _enqueue_customer_proposal_push(company_gst: str, notification_id: str) -> None:
    """Optional post-response delivery. The in-app inbox always commits first."""
    try:
        from WEOS.factory.cutlist_push import enqueue_proposal_push
    except ImportError:
        return
    try:
        enqueue_proposal_push(company_gst, notification_id)
    except Exception:
        _log.warning("Could not enqueue a CutList proposal push.")


@app.get("/api/notifications/customer-proposals")
def api_customer_proposal_notifications(request: Request) -> dict[str, Any]:
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.proposal_notifications import list_notices

    gst = require_company_gst(request)
    try:
        return list_notices(gst)
    except Exception as exc:
        raise HTTPException(503, detail="Proposal notifications are temporarily unavailable.") from exc


class ProposalNotificationReadBody(BaseModel):
    id: str | None = None


@app.post("/api/notifications/customer-proposals/read")
def api_customer_proposal_notification_read(
    request: Request, body: ProposalNotificationReadBody | None = None,
) -> dict[str, Any]:
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.proposal_notifications import mark_read

    gst = require_company_gst(request)
    try:
        return {"ok": True, **mark_read(gst, body.id if body is not None else None)}
    except FileNotFoundError as exc:
        raise HTTPException(404, detail="Proposal notification not found.") from exc
    except Exception as exc:
        raise HTTPException(503, detail="Proposal notifications are temporarily unavailable.") from exc


@app.post("/q/{ref}/customer-proposal")
def public_customer_proposal(
    ref: str, request: Request, background_tasks: BackgroundTasks, mobile: str = Form(""), action: str = Form("submit"),
    quoteId: str = Form(""), quoteUpdatedAt: str = Form(""),
    amount: str = Form(""), note: str = Form(""),
) -> Response:
    from WEOS.factory.customer_proposal import ProposalConflict, latest_proposal, submit_proposal
    from WEOS.factory.order_account import verify_customer_mobile
    from WEOS.factory.quote_share import build_public_quote_record, render_scan_html, resolve_public_ref

    doc = resolve_public_ref(ref)
    if not doc:
        raise HTTPException(404, detail="Quote not found.", headers=_PUBLIC_QUOTE_HEADERS)
    result = None
    notice = ""
    code = 200
    try:
        if _panel_customer(request, doc, required=False):
            _require_panel_write_origin(request)
        else:
            verify_customer_mobile(doc, mobile, request.client.host if request.client else "")
        if action == "view":
            result = latest_proposal(doc)
            if result is None:
                notice = "No special price request has been sent on this quote."
        elif action == "submit":
            result = submit_proposal(
                doc, quote_id=quoteId, quote_updated_at=quoteUpdatedAt, amount=amount, note=note,
                after_commit=lambda gst, item_id: background_tasks.add_task(_enqueue_customer_proposal_push, gst, item_id),
            )
            if result.get("status") == "pending":
                notice = "Special price request sent successfully."
        else:
            raise ValueError("Unknown proposal action.")
    except HTTPException as exc:
        notice, code = str(exc.detail), exc.status_code
    except PermissionError as exc:
        notice, code = str(exc), 403
    except ProposalConflict as exc:
        notice, code = str(exc), 409
    except ValueError as exc:
        notice, code = str(exc), 400
    except Exception as exc:
        _log.warning("Public customer proposal temporarily unavailable (%s)", type(exc).__name__)
        notice, code = "Special price requests are temporarily unavailable. Try again in a moment.", 503
    record = build_public_quote_record(ref)
    if not record:
        raise HTTPException(404, detail="Quote not found.", headers=_PUBLIC_QUOTE_HEADERS)
    if _panel_customer(request, doc, required=False):
        record = _verified_order_record(doc, record)
        record["customerSessionVerified"] = True
    else:
        record = _public_quote_summary(record)
    record["customerProposalResult"] = result
    record["customerProposalNotice"] = notice
    return HTMLResponse(render_scan_html(record, base_url=_public_base_url(request)),
                        status_code=code, headers=_PUBLIC_QUOTE_HEADERS, background=background_tasks)


def _verified_order_record(doc, record):
    from WEOS.factory.ledger_store import CONFIRMED_STATUSES

    clean = _public_quote_summary(record)
    clean["customerSessionVerified"] = True
    cancellation = doc.get("cancellation") if isinstance(doc.get("cancellation"), dict) else {}
    clean["cancellationReason"] = str(cancellation.get("reason") or "")
    status = str(doc.get("status") or "").strip().lower()
    approved = status in CONFIRMED_STATUSES
    clean["verifiedOrderStatus"] = {
        "rejected": "Rejected", "cancelled": "Cancelled", "canceled": "Cancelled",
        "superseded": "Superseded",
    }.get(status, "Approved" if approved else "Awaiting approval")
    if approved:
        try:
            clean["orderAccount"] = _project_order_account(doc, strict_quote=True)
        except Exception:
            # An unavailable statement is not a zero-payment statement.
            raise HTTPException(503, detail="The account is temporarily unavailable. Refresh to try again.",
                                headers=_PUBLIC_QUOTE_HEADERS) from None
        clean["pack"] = record.get("pack") or {}
    return clean


def _public_order_context(ref, request, *, mobile=None):
    from WEOS.factory.order_account import verify_customer_mobile
    from WEOS.factory.public_quote_access import ORDER_COOKIE_NAME, has_verified_pack_cookie
    from WEOS.factory.quote_share import build_public_quote_record, resolve_public_ref

    doc = resolve_public_ref(ref)
    if not doc or not doc.get("projectId"):
        raise HTTPException(404, detail="Quote not found.", headers=_PUBLIC_QUOTE_HEADERS)
    try:
        if mobile is not None:
            verify_customer_mobile(doc, mobile, request.client.host if request.client else "")
        elif not (_panel_viewer(request, doc)
                  or has_verified_pack_cookie(doc, request.cookies.get(ORDER_COOKIE_NAME), account=True)):
            raise PermissionError("Verify your mobile number on the order account first.")
    except PermissionError as exc:
        raise HTTPException(403, detail=str(exc), headers=_PUBLIC_QUOTE_HEADERS) from exc
    record = build_public_quote_record(ref)
    if not record:
        raise HTTPException(404, detail="Quote not found.", headers=_PUBLIC_QUOTE_HEADERS)
    return doc, _verified_order_record(doc, record)


def _public_order_account_pdf(doc, record, request):
    from WEOS.factory.order_account import append_account_pdf

    account = record.get("orderAccount")
    if not account:
        raise HTTPException(409, detail="The order account becomes available after approval.",
                            headers=_PUBLIC_QUOTE_HEADERS)
    response = _public_scoped_quote_pdf(doc, request)
    pdf = append_account_pdf(response.body, account, record["quoteNumber"], (record.get("company") or {}).get("name") or "CutList")
    return Response(content=pdf, media_type="application/pdf", headers={
        **_PUBLIC_QUOTE_HEADERS, "Content-Disposition": response.headers["Content-Disposition"],
    })


@app.get("/q/{ref}/order-account")
def public_order_account_refresh(ref: str, request: Request) -> Response:
    return _public_scan_response(ref, request)


@app.get("/q/{ref}/order-account/account.pdf")
def public_order_account_download(ref: str, request: Request) -> Response:
    doc, record = _public_order_context(ref, request)
    return _public_order_account_pdf(doc, record, request)


@app.get("/q/{ref}/order-account/receipts/{advance_id}.pdf")
def public_order_receipt(ref: str, advance_id: int, request: Request) -> Response:
    from WEOS.factory.advance_slip_pdf import render_advance_slip_pdf

    doc, record = _public_order_context(ref, request)
    account = record.get("orderAccount") or {}
    receipt = next((r for r in account.get("payments", ()) if str(r.get("id")) == str(advance_id)
                    and r.get("date") and float(r.get("amount") or 0) > 0), None)
    if not receipt:
        raise HTTPException(404, detail="Receipt not found on this quote.", headers=_PUBLIC_QUOTE_HEADERS)
    customer = str(doc.get("customer") or "")
    company = record.get("company") or {}
    details = {**receipt, "quoteId": record["quoteNumber"], "slipNo": str(advance_id),
               "projectName": doc.get("name"), "shareToken": record.get("shareToken"),
               "publicBaseUrl": _public_base_url(request)}
    ledger = {"totals": {"totalGrand": account["total"], "totalAdvances": account["paid"],
                         "balanceWithGst": account["balance"]}}
    pdf = render_advance_slip_pdf(details, company={**company, "companyName": company.get("name")},
                                 ledger=ledger, customer=customer, stamp_gst=str(doc.get("companyGst") or ""))
    return Response(content=pdf, media_type="application/pdf", headers={
        **_PUBLIC_QUOTE_HEADERS, "Content-Disposition": f'inline; filename="payment-receipt-{advance_id}.pdf"',
    })


@app.post("/q/{ref}/order-account")
def public_order_account(ref: str, request: Request, mobile: str = Form(...), action: str = Form("view")) -> Response:
    from WEOS.factory.public_quote_access import COOKIE_NAME, COOKIE_TTL, ORDER_COOKIE_NAME, verified_order_cookie, verified_pack_cookie
    from WEOS.factory.quote_share import render_scan_html

    if action not in {"view", "pdf"}:
        raise HTTPException(400, detail="Unknown account action.", headers=_PUBLIC_QUOTE_HEADERS)
    doc, record = _public_order_context(ref, request)
    record["customerSessionVerified"] = True
    if action == "pdf":
        return _public_order_account_pdf(doc, record, request)
    response = HTMLResponse(render_scan_html(record, base_url=_public_base_url(request)),
                            headers=_PUBLIC_QUOTE_HEADERS)
    response.set_cookie(ORDER_COOKIE_NAME, verified_order_cookie(doc), httponly=True, secure=True,
                        samesite="strict", max_age=COOKIE_TTL, path=f"/q/{record['shareToken']}")
    if record.get("orderAccount"):
        response.set_cookie(COOKIE_NAME, verified_pack_cookie(doc), httponly=True, secure=True,
                            samesite="strict", max_age=COOKIE_TTL,
                            path=f"/api/public/quote/{record['shareToken']}/pack/")
    return response


@app.get("/q/{ref}/access/{access_token}")
@app.get("/scan/{ref}/access/{access_token}")
def public_quote_access(ref: str, access_token: str) -> Response:
    """Display a verification form without disclosing customer or grant data."""
    from WEOS.factory.quote_share import render_access_verify_html

    return HTMLResponse(render_access_verify_html(None, ref=ref, access_token=access_token),
                        headers=_PUBLIC_QUOTE_HEADERS)


@app.post("/q/{ref}/access/{access_token}")
def public_quote_access_verify(ref: str, access_token: str, request: Request, last6: str = Form(...)) -> Response:
    from WEOS.factory.quote_share import render_access_verify_html, render_scan_html, verify_monitor_access

    try:
        record = verify_monitor_access(ref, access_token, last6=last6,
                                       client=request.client.host if request.client else "")
    except (FileNotFoundError, PermissionError, ValueError):
        return HTMLResponse(render_access_verify_html(
            None, ref=ref, access_token=access_token, message="Could not verify this monitor link.",
        ), status_code=403, headers=_PUBLIC_QUOTE_HEADERS)
    return HTMLResponse(render_scan_html(record, base_url=_public_base_url(request)),
                        headers=_PUBLIC_QUOTE_HEADERS)


@app.get("/q/{ref}/all.pdf")
@app.get("/scan/{ref}/all.pdf")
@app.get("/api/public/quote/{ref}/all.pdf")
def public_quote_all_pdf(ref: str, request: Request) -> Response:
    """Single-click A4 PDF of the live scan page (quote + pack)."""
    return _public_scan_response(ref, request, fmt="all")


@app.get("/q/{ref}")
def public_quote(ref: str, request: Request, format: str | None = Query(None)) -> Response:
    """Public QR target: live project record (HTML). ``?format=pdf`` downloads PDF."""
    return _public_scan_response(ref, request, fmt=format)


@app.get("/scan/{ref}")
def public_scan(ref: str, request: Request, format: str | None = Query(None)) -> Response:
    """Alias for ``/q/{token}`` — stable public scan URL."""
    return _public_scan_response(ref, request, fmt=format)


@app.get("/api/public/quote/{ref}")
def api_public_quote(ref: str) -> dict[str, Any]:
    """JSON live quote for the public scan page (no login)."""
    from WEOS.factory.quote_share import build_public_quote_record

    rec = build_public_quote_record(ref)
    if not rec:
        raise HTTPException(status_code=404, detail=f"Quote not found: {ref}")
    return _public_quote_summary(rec)


class PublicScanDecideBody(BaseModel):
    confirm: bool = False
    name: str | None = None
    mobile: str | None = None
    verifyLast6: str | None = None
    approvalOtp: str | None = Field(None, max_length=6)
    note: str | None = None


class PublicMonitorAccessBody(BaseModel):
    role: str
    name: str
    mobile: str
    grantedByName: str | None = None
    customerLast6: str | None = None
    showDesign: bool = True
    showRate: bool = False
    showAmount: bool = False
    showAdvances: bool = True
    allowPdf: bool = False


class PublicApprovalOtpBody(BaseModel):
    verifyLast6: str = Field(min_length=6, max_length=6)


@app.post("/api/public/quote/{ref}/approval-code")
def api_public_quote_approval_code(ref: str, request: Request, body: PublicApprovalOtpBody) -> dict[str, Any]:
    import re
    from WEOS.factory.order_account import _check_verification_rate
    from WEOS.factory.quote_approval_otp import OtpDeliveryUnavailable, OtpLimited, send_approval_code
    from WEOS.factory.quote_share import _customer_phone_for_doc, _verify_last6, resolve_public_ref, scanner_decision_windows

    doc = resolve_public_ref(ref)
    if not doc:
        raise HTTPException(404, "Quote not found.")
    if not re.fullmatch(r"[0-9]{6}", body.verifyLast6):
        raise HTTPException(400, "Enter the last 6 digits of the customer mobile.")
    client = request.client.host if request.client else ""
    _limit_pin_attempts(request, "public-approval-code-ip", "", limit=12)
    try:
        _check_verification_rate(f"scanner-approval-code:{doc['projectId']}", client)
        if not scanner_decision_windows(doc).get("canApprove"):
            raise PermissionError("This quote is not available for online approval. Please contact the vendor.")
        mobile = _verify_last6(_customer_phone_for_doc(doc), body.verifyLast6, who="customer mobile")
        send_approval_code(doc, mobile)
    except OtpLimited as exc:
        raise HTTPException(429, str(exc)) from exc
    except OtpDeliveryUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True, "message": "Code sent to the registered customer email. It expires in 10 minutes."}


class CustomerPanelCodeBody(PublicApprovalOtpBody):
    otp: str = Field(min_length=6, max_length=6)


def _panel_quote(ref: str):
    from WEOS.factory.quote_share import resolve_public_ref
    doc = resolve_public_ref(ref)
    if not doc or not doc.get("projectId"):
        raise HTTPException(404, "Quote not found.", headers=_PUBLIC_QUOTE_HEADERS)
    return doc


def _panel_customer(request: Request, doc, *, required: bool = True) -> bool:
    from WEOS.factory.customer_panel_session import cookie_name, verify_session
    from WEOS.factory.public_quote_access import _signing_secret
    from WEOS.factory.quote_share import _customer_phone_for_doc
    proof = request.cookies.get(cookie_name(doc))
    verified = bool(proof and verify_session(doc, _customer_phone_for_doc(doc), proof, bytes.fromhex(_signing_secret())))
    if required and not verified:
        raise HTTPException(403, "Verify the registered email to open the customer panel.", headers=_PUBLIC_QUOTE_HEADERS)
    return verified


def _panel_delegate(request: Request, doc) -> bool:
    from WEOS.factory.customer_quote_delegate import has_role_session, role_cookie
    proof = request.cookies.get(role_cookie(doc))
    return has_role_session(doc,proof)


def _panel_viewer(request: Request, doc) -> bool:
    return _panel_customer(request,doc,required=False) or (request.method in {"GET","HEAD"} and _panel_delegate(request,doc))


def _customer_qr_gate(request: Request):
    """All main QR views, JSON, attachments, and decisions share one email proof."""
    from WEOS.factory.customer_panel_login import render_login
    from WEOS.factory.quote_share import is_opaque_share_token, resolve_public_ref

    path = request.url.path
    prefix = next((p for p in ("/api/public/quote/","/scan/","/q/") if path.startswith(p)), None)
    if not prefix:
        return None
    token, _, tail = path[len(prefix):].partition("/")
    if not is_opaque_share_token(token):
        return JSONResponse({"detail":"Quote link unavailable."}, status_code=404, headers=_PUBLIC_QUOTE_HEADERS)
    if request.method == "POST" and prefix.startswith("/api/") and tail in {"session-code","customer-session","delegate-code","delegate-session"}:
        return None
    # Previously issued, explicitly scoped read-only monitor links have their own verifier.
    if prefix in {"/scan/","/q/"} and re.fullmatch(r"access/[A-Za-z0-9_-]{16,100}", tail):
        return None
    doc = resolve_public_ref(token)
    if not doc:
        return JSONResponse({"detail":"Quote link unavailable."}, status_code=404, headers=_PUBLIC_QUOTE_HEADERS)
    if _panel_viewer(request,doc):
        return None
    if request.method in {"GET","HEAD"} and prefix == "/q/" and tail == "delegate":
        return None
    if prefix.startswith("/api/") and tail in {"delegate-decision","customer-requests"} and _panel_delegate(request,doc):
        return None
    if request.method in {"GET","HEAD"} and prefix in {"/q/","/scan/"} and tail in {"","customer-panel"}:
        return HTMLResponse(render_login(token), headers=_PUBLIC_QUOTE_HEADERS)
    return JSONResponse({"detail":"Verify the registered email on the quote before continuing."},
                        status_code=403, headers=_PUBLIC_QUOTE_HEADERS)


def _record_verified_quote_view(request: Request, doc: Mapping[str, Any], *, format_name: str = "") -> None:
    if request.method != "GET" or not doc.get("companyGst") or format_name not in ("", "html"):
        return
    if not _panel_customer(request, doc, required=False):
        return
    try:
        from WEOS.factory.customer_quote_views import record_view
        record_view(doc)
    except Exception:
        _log.warning("Verified quote-view activity unavailable")


@app.get("/q/{ref}/customer-panel")
def public_verified_customer_panel(ref: str, request: Request) -> Response:
    return _public_scan_response(ref,request)


@app.get("/q/{ref}/delegate")
def public_delegate_panel(ref: str, request: Request) -> Response:
    from WEOS.factory.customer_panel_login import render_login
    from WEOS.factory.quote_share import build_public_quote_record, render_scan_html
    from WEOS.factory.customer_quote_delegate import role_for

    doc = _panel_quote(ref)
    if not _panel_delegate(request,doc):
        return HTMLResponse(render_login(ref,delegate=True),headers=_PUBLIC_QUOTE_HEADERS)
    record = build_public_quote_record(ref)
    if not record:
        raise HTTPException(404,detail="Quote not found.")
    panel = _verified_order_record(doc,record)
    panel.update(customerSessionVerified=True,delegateView=True,dualDecisionEnabled=bool(role_for(doc)))
    return HTMLResponse(render_scan_html(panel,base_url=_public_base_url(request)),headers=_PUBLIC_QUOTE_HEADERS)


def _delegate_session_code(ref, request, body, otp=None):
    from WEOS.factory.customer_quote_delegate import role_code
    from WEOS.factory.quote_approval_otp import OtpDeliveryUnavailable, OtpLimited

    _require_panel_write_origin(request)
    doc=_panel_quote(ref)
    _limit_pin_attempts(request,"delegate-quote-session",str(doc["projectId"]),limit=10)
    try:
        if not re.fullmatch(r"[0-9]{6}",body.verifyLast6):
            raise ValueError("Enter the last six digits of your own saved mobile.")
        return doc,role_code(doc,body.verifyLast6,otp)
    except OtpLimited as exc:
        raise HTTPException(429,detail=str(exc)) from exc
    except OtpDeliveryUnavailable as exc:
        raise HTTPException(503,detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(403,detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400,detail=str(exc)) from exc


@app.post("/api/public/quote/{ref}/delegate-code")
def api_delegate_code(ref: str, request: Request, body: PublicApprovalOtpBody) -> dict[str, Any]:
    _delegate_session_code(ref,request,body)
    return {"ok":True,"message":"Code sent to your authorized contact email."}


@app.post("/api/public/quote/{ref}/delegate-session")
def api_delegate_session(ref: str, request: Request, response: Response, body: CustomerPanelCodeBody) -> dict[str, Any]:
    from WEOS.factory.customer_quote_delegate import role_cookie
    from WEOS.factory.customer_panel_session import SESSION_TTL

    doc,proof=_delegate_session_code(ref,request,body,body.otp)
    response.set_cookie(role_cookie(doc),proof,path="/",secure=True,httponly=True,samesite="strict",max_age=SESSION_TTL)
    return {"ok":True}


class DelegateDecisionBody(BaseModel):
    action: Literal["request","confirm"]
    decision: Literal["approve","reject"] = "approve"
    actor: Literal["delegate","customer"]
    requestId: str = Field("",max_length=48)
    otp: str = Field("",max_length=6)


@app.get("/api/public/quote/{ref}/delegate-decision")
def api_delegate_decision_status(ref: str, request: Request) -> dict[str, Any]:
    from WEOS.factory.customer_quote_delegate import current
    doc=_panel_quote(ref)
    if not _panel_viewer(request,doc):
        raise HTTPException(403,detail="Verify your email to continue.")
    return current(doc)


@app.post("/api/public/quote/{ref}/delegate-decision")
def api_delegate_decision(ref: str, request: Request, body: DelegateDecisionBody, background_tasks: BackgroundTasks) -> dict[str, Any]:
    from WEOS.factory.customer_quote_delegate import confirm, request_decision, role_for

    _require_panel_write_origin(request)
    doc=_panel_quote(ref)
    _limit_pin_attempts(request,"delegate-quote-decision-"+body.actor,str(doc["projectId"]),limit=12)
    role=role_for(doc)
    if not role:
        raise HTTPException(403,detail="Delegated access is not active on this quote.")
    if body.actor=="delegate":
        if not _panel_delegate(request,doc):
            raise HTTPException(403,detail="Sign in as the authorized contact first.")
    elif not _panel_customer(request,doc,required=False):
        raise HTTPException(403,detail="Only the verified customer can confirm as the customer.")
    try:
        if body.action=="request":
            if body.actor!="delegate":
                raise HTTPException(403,detail="The authorized contact must initiate this request.")
            return request_decision(doc,role,body.decision)
        if not re.fullmatch(r"[0-9]{6}",body.otp):
            raise ValueError("Enter the six-digit code from your own email.")
        state=confirm(doc,body.actor,body.requestId,body.otp)
        if state.get("state")=="applied":
            updated=_panel_quote(ref)
            from WEOS.factory.company_index import upsert_project
            from WEOS.factory.proposal_notifications import add_scanner_approval_notice
            try:
                upsert_project(updated)
            except Exception:
                _log.warning("Delegated approval company index refresh unavailable.")
            if state.get("decision")!="approve":
                return state
            try:
                notice_id=add_scanner_approval_notice(updated)
                if notice_id:
                    background_tasks.add_task(_enqueue_customer_proposal_push,updated["companyGst"],notice_id)
            except Exception:
                _log.warning("Delegated approval inbox notice unavailable.")
            _queue_order_alert(background_tasks,updated,"approved","approved")
        return state
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(409,detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(503,detail=str(exc)) from exc


@app.post("/api/public/quote/{ref}/session-code")
def api_public_customer_panel_code(ref: str, request: Request, body: PublicApprovalOtpBody) -> dict[str, Any]:
    from WEOS.factory.quote_approval_otp import OtpDeliveryUnavailable, OtpLimited, send_approval_code
    from WEOS.factory.quote_share import _customer_phone_for_doc, _verify_last6

    doc = _panel_quote(ref)
    _limit_pin_attempts(request, "public-customer-session-ip", "", limit=12)
    _limit_pin_attempts(request, "public-customer-session-quote", str(doc["projectId"]), limit=8)
    try:
        if not body.verifyLast6.isascii() or not body.verifyLast6.isdigit():
            raise ValueError("Enter the last 6 digits of the saved mobile.")
        mobile = _verify_last6(_customer_phone_for_doc(doc), body.verifyLast6, who="customer mobile")
        send_approval_code(doc, mobile, purpose="customer-session")
    except OtpLimited as exc:
        raise HTTPException(429, str(exc)) from exc
    except OtpDeliveryUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True, "message": "Code sent to the registered customer email."}


@app.post("/api/public/quote/{ref}/customer-session")
def api_public_customer_panel_verify(ref: str, request: Request, response: Response, body: CustomerPanelCodeBody) -> dict[str, Any]:
    from WEOS.factory.customer_panel_session import SESSION_TTL, cookie_name, issue_verified_session
    from WEOS.factory.public_quote_access import _signing_secret
    from WEOS.factory.quote_approval_otp import consume_approval_code
    from WEOS.factory.quote_share import _customer_phone_for_doc, _verify_last6

    doc = _panel_quote(ref)
    _limit_pin_attempts(request, "public-customer-session-verify", str(doc["projectId"]), limit=15)
    try:
        if not body.verifyLast6.isascii() or not body.verifyLast6.isdigit():
            raise ValueError("Enter the last 6 digits of the saved mobile.")
        mobile = _verify_last6(_customer_phone_for_doc(doc), body.verifyLast6, who="customer mobile")
        consume_approval_code(doc, mobile, body.otp, purpose="customer-session")
        proof = issue_verified_session(doc, mobile, bytes.fromhex(_signing_secret()))
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    response.set_cookie(cookie_name(doc), proof, path="/", secure=True, httponly=True,
                        samesite="strict", max_age=SESSION_TTL)
    return {"ok": True}


class VerifiedCustomerRequestBody(BaseModel):
    kind: Literal["missing-payment", "amount-question", "amount-read"]
    reviewedRevision: str = Field(max_length=120)
    reviewedTotal: str = Field("", max_length=40)
    reviewedAdjustmentCount: int = Field(0, ge=0)
    amount: str = Field("", max_length=16)
    paidOn: str = Field("", max_length=10)
    mode: str = Field("", max_length=12)
    reference: str = Field("", max_length=96)
    question: str = Field("", max_length=1200)


class VendorCustomerRequestResolution(BaseModel):
    status: Literal["resolved", "declined"]
    reply: str = Field("", max_length=1200)


def _require_panel_write_origin(request: Request) -> None:
    # Use the origin actually serving the verified session, not the canonical
    # link host; it may be a different CutList alias. A no-referrer form
    # navigation may send Origin: null even when initiated on this same page.
    from urllib.parse import urlsplit

    target = urlsplit(str(request.base_url))
    expected = f"{target.scheme}://{target.netloc}"
    origin = request.headers.get("Origin")
    fetch_site = request.headers.get("Sec-Fetch-Site")
    if fetch_site not in (None, "same-origin"):
        raise HTTPException(403, "Open the request from your verified CutList customer panel.")
    if origin == expected or (origin in (None, "null") and fetch_site == "same-origin"):
        return
    if origin and fetch_site == "same-origin" and target.scheme == "http":
        browser = urlsplit(origin)
        if browser.scheme == "https" and browser.netloc == target.netloc and not browser.path:
            return  # TLS terminated at the public proxy; browser still attests same-origin.
    if origin and target.netloc:
        canonical = urlsplit(_public_base_url(request))
        if canonical.netloc == target.netloc and canonical.scheme == "https" and origin == f"https://{target.netloc}":
            return
    raise HTTPException(403, "Open the request from your verified CutList customer panel.")


class CustomerAlertSettingsBody(BaseModel):
    enabled: bool
    last6: str = Field(pattern=r"^[0-9]{6}$")
    name: str = Field("", max_length=100)
    mobile: str = Field("", max_length=24)
    email: str = Field("", max_length=250)
    role: str = Field("other",max_length=16)
    access: bool = False


@app.get("/api/public/quote/{ref}/order-alerts")
def api_customer_alert_settings(ref: str, request: Request) -> dict[str, Any]:
    from WEOS.factory.customer_order_alerts import settings

    doc = _panel_quote(ref)
    _panel_customer(request, doc)
    return settings(doc)


@app.post("/api/public/quote/{ref}/order-alerts")
def api_save_customer_alert_settings(ref: str, request: Request, body: CustomerAlertSettingsBody) -> dict[str, Any]:
    from WEOS.factory.customer_order_alerts import save
    from WEOS.factory.quote_share import _customer_phone_for_doc, _verify_last6

    _require_panel_write_origin(request)
    doc = _panel_quote(ref)
    _panel_customer(request, doc)
    _limit_pin_attempts(request, "customer-alert-options", str(doc["projectId"]), limit=5)
    try:
        _verify_last6(_customer_phone_for_doc(doc), body.last6)
        return save(doc, enabled=body.enabled, name=body.name, phone=body.mobile, email=body.email, role=body.role, access=body.access)
    except PermissionError as exc:
        raise HTTPException(403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(503, detail="Alert preferences are temporarily unavailable. Try again.") from exc


@app.get("/order-alerts/contact/{purpose}/{token}")
def customer_alert_contact_confirmation(purpose: Literal["confirm","remove"], token: str) -> HTMLResponse:
    from WEOS.factory.customer_order_alerts import _read_token

    try:
        _read_token(token,purpose)
    except ValueError as exc:
        raise HTTPException(404,detail=str(exc),headers=_PUBLIC_QUOTE_HEADERS) from exc
    label = "Confirm alert emails" if purpose == "confirm" else "Stop alert emails"
    # Link scanners can open this page but only an explicit form submit changes settings.
    return HTMLResponse('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" '
                        'content="width=device-width, initial-scale=1"><title>CutList order alerts</title>'
                        '<main><h1>CutList order alerts</h1><p>This changes email alerts only, not access to the quote.</p>'
                        f'<form method="post"><button type="submit">{label}</button></form></main></html>',
                        headers=_PUBLIC_QUOTE_HEADERS)


@app.post("/order-alerts/contact/{purpose}/{token}")
def customer_alert_contact_update(purpose: Literal["confirm","remove"], token: str, request: Request) -> HTMLResponse:
    from WEOS.factory.customer_order_alerts import contact_token_action

    _require_panel_write_origin(request)
    try:
        contact_token_action(token,purpose)
    except ValueError as exc:
        raise HTTPException(409,detail=str(exc),headers=_PUBLIC_QUOTE_HEADERS) from exc
    except RuntimeError as exc:
        raise HTTPException(503,detail="Try again shortly.",headers=_PUBLIC_QUOTE_HEADERS) from exc
    message = "You’ll receive order alerts by email." if purpose == "confirm" else "This email will no longer receive order alerts."
    return HTMLResponse(f'<!doctype html><html lang="en"><meta charset="utf-8"><title>CutList order alerts</title>'
                        f'<main><h1>{message}</h1></main></html>',headers=_PUBLIC_QUOTE_HEADERS)


def _queue_order_alert(background_tasks: BackgroundTasks, doc, kind: str, event_id) -> None:
    from WEOS.factory.customer_order_alerts import send_event

    if event_id:
        background_tasks.add_task(send_event, dict(doc), kind, str(event_id))


@app.get("/api/public/quote/{ref}/customer-requests")
def api_verified_customer_requests(ref: str, request: Request) -> dict[str, Any]:
    from WEOS.factory.customer_panel_requests import list_requests

    doc = _panel_quote(ref)
    if not _panel_viewer(request,doc):
        raise HTTPException(403,detail="Verify your email first.")
    account = _project_order_account(doc, strict_quote=True)
    return {"ok": True, "revision": str(doc.get("updatedAt") or ""), "requests": list_requests(doc),
            "orderTotal": account["total"], "adjustmentCount": len(account["additions"])}


@app.post("/api/public/quote/{ref}/customer-requests")
def api_verified_customer_request_submit(ref: str, request: Request, body: VerifiedCustomerRequestBody, background_tasks: BackgroundTasks) -> dict[str, Any]:
    from WEOS.factory.customer_panel_requests import add_pending, clean_request

    _require_panel_write_origin(request)
    doc = _panel_quote(ref)
    delegate = not _panel_customer(request,doc,required=False)
    if delegate and not _panel_delegate(request,doc):
        raise HTTPException(403,detail="Verify your email first.")
    if delegate and body.kind == "amount-read":
        raise HTTPException(403,detail="Only the customer can mark an adjustment as seen.")
    if not _project_order_account(doc, strict_quote=True).get("approved"):
        raise HTTPException(409, "These requests are available after the order is approved.")
    _limit_pin_attempts(request, "verified-customer-order-request", str(doc["projectId"]), limit=8)
    try:
        item = clean_request(body.kind, amount=body.amount, paid_on=body.paidOn, mode=body.mode,
                             reference=body.reference, question=body.question)
        if delegate:
            from WEOS.factory.customer_quote_delegate import role_for
            contact = role_for(doc)
            if not contact:
                raise HTTPException(403,detail="The customer removed access.")
            item["requestedBy"] = "Authorized contact · " + str(contact["name"])
        if body.kind in {"amount-question", "amount-read"}:
            from WEOS.factory.order_account import money
            account = _project_order_account(doc, strict_quote=True)
            current_total = money(account["total"])
            number_of_adjustments = len(account["additions"])
            if money(body.reviewedTotal) != current_total or body.reviewedAdjustmentCount != number_of_adjustments:
                raise ValueError("The order adjustment changed. Refresh and review the new total.")
            item["seenTotal"] = str(current_total)
            item["seenAdjustmentCount"] = number_of_adjustments
        saved, notice_id = add_pending(doc, item, expected_revision=body.reviewedRevision, notify_vendor=True)
        if notice_id:
            background_tasks.add_task(_enqueue_customer_proposal_push, doc["companyGst"], notice_id)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"ok": True, "request": saved, "message": (
        "Marked as seen. This is not approval of the adjusted amount." if body.kind == "amount-read"
        else "Sent to the vendor for review. The account was not changed.")}


@app.get("/api/projects/{project_id}/customer-requests")
def api_vendor_customer_requests(project_id: str, request: Request, quote_id: str) -> dict[str, Any]:
    from WEOS.factory.customer_panel_requests import list_requests

    _, doc = _require_owned_project(project_id, request, None)
    if str(doc.get("quotationId") or doc.get("quoteNumber") or "") != quote_id:
        raise HTTPException(409, "Reopen the current saved quote.")
    return {"ok": True, "requests": list_requests(doc)}


@app.post("/api/projects/{project_id}/customer-requests/{request_id}")
def api_vendor_customer_request_resolution(project_id: str, request_id: str, request: Request,
                                           body: VendorCustomerRequestResolution, quote_id: str, background_tasks: BackgroundTasks) -> dict[str, Any]:
    from WEOS.factory.customer_panel_requests import resolve_request

    _, doc = _require_owned_project(project_id, request, None)
    if str(doc.get("quotationId") or doc.get("quoteNumber") or "") != quote_id:
        raise HTTPException(409, "Reopen the current saved quote.")
    try:
        result = resolve_request(doc, request_id, status=body.status, reply=body.reply)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    _queue_order_alert(background_tasks, doc, "request", request_id)
    return {"ok": True, "request": result, "message": "Request responded to. No ledger entries were changed."}


@app.post("/api/public/quote/{ref}/approve")
def api_public_quote_approve(ref: str, request: Request, background_tasks: BackgroundTasks, body: PublicScanDecideBody | None = None) -> dict[str, Any]:
    """QR scanner approve — only within 15 days of generate date."""
    from WEOS.factory.quote_share import apply_scanner_status, build_public_quote_record

    body = body or PublicScanDecideBody()
    doc = _panel_quote(ref)
    from WEOS.factory.customer_quote_delegate import current as delegated_decision, role_for
    if role_for(doc) and delegated_decision(doc).get("state")=="pending":
        raise HTTPException(409,detail="A delegated decision is pending. Review and enter your own code on the quote.")
    verified = _panel_customer(request, doc, required=False)
    if verified:
        _require_panel_write_origin(request)
    try:
        approved_doc = apply_scanner_status(
            ref,
            "approved",
            verified_customer=verified,
            name=body.name,
            mobile=body.mobile,
            verify_last6=body.verifyLast6,
            approval_otp=body.approvalOtp,
            note=body.note,
            client=request.client.host if request.client else "",
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    # Approval is already committed. A push failure must never turn it into a
    # false "approval failed" result. The in-app item is independently durable.
    try:
        from WEOS.factory.proposal_notifications import add_scanner_approval_notice
        notice_id = add_scanner_approval_notice(approved_doc)
        if notice_id:
            background_tasks.add_task(_enqueue_customer_proposal_push, approved_doc["companyGst"], notice_id)
    except Exception as exc:
        _log.warning("Scanner approval notice unavailable (%s)", type(exc).__name__)
    _queue_order_alert(background_tasks, approved_doc, "approved", "approved")
    rec = build_public_quote_record(ref)
    if not rec:
        raise HTTPException(status_code=404, detail="Quote not found")
    return {**_public_quote_summary(rec), "decisionMessage": "Congratulations! Your quote has been approved."}


@app.post("/api/public/quote/{ref}/reject")
def api_public_quote_reject(ref: str, request: Request, body: PublicScanDecideBody | None = None) -> dict[str, Any]:
    """QR scanner reject — only within 7 days of generate date."""
    from WEOS.factory.quote_share import apply_scanner_status, build_public_quote_record

    body = body or PublicScanDecideBody()
    doc = _panel_quote(ref)
    from WEOS.factory.customer_quote_delegate import current as delegated_decision, role_for
    if role_for(doc) and delegated_decision(doc).get("state")=="pending":
        raise HTTPException(409,detail="A delegated decision is pending. Review and enter your own code on the quote.")
    verified = _panel_customer(request, doc, required=False)
    if verified:
        _require_panel_write_origin(request)
    try:
        apply_scanner_status(
            ref,
            "rejected",
            confirm_reject=bool(body.confirm),
            verified_customer=verified,
            name=body.name,
            mobile=body.mobile,
            verify_last6=body.verifyLast6,
            note=body.note,
            client=request.client.host if request.client else "",
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    rec = build_public_quote_record(ref)
    if not rec:
        raise HTTPException(status_code=404, detail="Quote not found")
    return _public_quote_summary(rec)


@app.post("/api/public/quote/{ref}/access")
def api_public_quote_access(ref: str, body: PublicMonitorAccessBody, request: Request) -> dict[str, Any]:
    """Customer-scanner grants a protected read-only monitor link."""
    from WEOS.factory.quote_share import add_monitor_access

    try:
        out = add_monitor_access(
            ref,
            role=body.role,
            name=body.name,
            mobile=body.mobile,
            granted_by_name=body.grantedByName,
            customer_last6=body.customerLast6,
            client=request.client.host if request.client else "",
            permissions={
                "design": body.showDesign,
                "rate": body.showRate,
                "amount": body.showAmount,
                "advances": body.showAdvances,
                "pdf": body.allowPdf,
            },
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    base = _public_base_url(request).rstrip("/")
    if out.get("accessPath"):
        out["accessUrl"] = base + str(out["accessPath"])
    return out


@app.get("/api/public/quote/{ref}/pack/files/{item_id}")
def api_public_pack_file(ref: str, item_id: str, request: Request) -> Response:
    """Approved document downloads require recent mobile proof for this quote."""
    from WEOS.factory.project_pack import get_file
    from WEOS.factory.public_quote_access import COOKIE_NAME, has_verified_pack_cookie
    from WEOS.factory.quote_share import resolve_public_ref

    doc = resolve_public_ref(ref)
    if not doc:
        raise HTTPException(404, detail="File not found", headers=_PUBLIC_QUOTE_HEADERS)
    if not (_panel_viewer(request,doc) or has_verified_pack_cookie(doc, request.cookies.get(COOKIE_NAME))):
        raise HTTPException(403, detail="Verify your mobile number on the order account first.",
                            headers=_PUBLIC_QUOTE_HEADERS)
    if not _project_order_account(doc)["approved"]:
        raise HTTPException(404, detail="File not found", headers=_PUBLIC_QUOTE_HEADERS)
    raw, ct, fname, item = get_file(str(doc["projectId"]), item_id)
    if not raw:
        raise HTTPException(404, detail="File not found", headers=_PUBLIC_QUOTE_HEADERS)
    name = fname or (item or {}).get("filename") or "file"
    return Response(content=raw, media_type=ct or "application/octet-stream", headers={
        **_PUBLIC_QUOTE_HEADERS, "Content-Disposition": _pdf_disposition("inline", name),
        "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "sandbox",
    })


def _slashed_public_ref(ref: str) -> tuple[str, str | None]:
    """Split ``AK-26/00026/A1`` or ``AK-26/00026/A1/ledger`` after %2F decoding."""
    from WEOS.factory.quote_share import clean_public_ref

    text = clean_public_ref(ref)
    low = text.lower()
    if low.endswith("/all.pdf"):
        return text[: -len("/all.pdf")].rstrip("/"), "all"
    if low.endswith("/ledger"):
        return text[: -len("/ledger")].rstrip("/"), "ledger"
    return text, None


@app.get("/q/{ref:path}")
@app.get("/scan/{ref:path}")
def public_quote_slashed(ref: str, request: Request, format: str | None = Query(None)) -> Response:
    """Quote numbers contain slashes (``AK-26/00026/A1``). ``{ref}`` cannot match those."""
    text, suffix = _slashed_public_ref(ref)
    return _public_scan_response(text, request, fmt=suffix or format)


@app.get("/api/public/quote/{ref:path}")
def api_public_quote_slashed(ref: str) -> dict[str, Any]:
    """JSON for a slash quote number. One-segment tokens still hit the earlier route."""
    from WEOS.factory.quote_share import build_public_quote_record

    text, suffix = _slashed_public_ref(ref)
    if suffix == "all":
        raise HTTPException(status_code=404, detail="Use /q/{quote}/all.pdf for the scan PDF")
    rec = build_public_quote_record(text)
    if not rec:
        raise HTTPException(status_code=404, detail=f"Quote not found: {text}")
    return _public_quote_summary(rec)


class WoodenMaxDomalPreviewBody(BaseModel):
    model_config = {"extra": "forbid"}

    width: float
    height: float
    tracks: int
    glass: str
    finish: str
    qty: int = 1


@app.post("/api/public/woodenmax/domal-preview")
def api_woodenmax_domal_preview(body: WoodenMaxDomalPreviewBody) -> Response:
    """No customer input, persistence or legacy package SKU remapping."""
    from WEOS.factory.woodenmax_window_preview import domal_preview

    try:
        data = domal_preview(**body.model_dump())
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=422, detail="Preview unavailable for this selection.") from exc
    return JSONResponse(data, headers={"Cache-Control": "no-store"})


class WoodenMaxLockedWindowPreviewBody(BaseModel):
    model_config = {"extra": "forbid"}

    page: str
    width: float
    height: float
    glass: str
    finish: str
    qty: int = 1
    opening: str | None = None
    stack_side: str | None = None
    series: str | None = None
    tracks: int | None = None
    glass_count: int | None = None
    mesh_count: int | None = None
    market: str | None = None


@app.get("/api/public/woodenmax/window-options")
def api_woodenmax_window_options(page: str) -> Response:
    from WEOS.factory.woodenmax_window_preview import woodenmax_window_options

    try:
        result = woodenmax_window_options(page)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=422, detail="Calculator unavailable for this page.") from exc
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@app.post("/api/public/woodenmax/window-preview")
def api_woodenmax_locked_window_preview(body: WoodenMaxLockedWindowPreviewBody) -> Response:
    from WEOS.factory.woodenmax_window_preview import locked_window_preview

    try:
        result = locked_window_preview(**body.model_dump())
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=422, detail="Preview unavailable for this selection.") from exc
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


class WoodenMaxMinimulPreviewBody(BaseModel):
    width: float
    height: float
    qty: int = 1
    glass: str = "10mm_toughened"
    colour: str = "black"
    glassShutters: int = 2
    rollingMesh: bool = False
    market: str = "IN"


@app.post("/api/public/woodenmax/minimul-preview")
def api_woodenmax_minimul_preview(body: WoodenMaxMinimulPreviewBody) -> Response:
    from WEOS.factory.woodenmax_minimul import minimul_public_preview

    try:
        data = minimul_public_preview(**body.model_dump())
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=422, detail="Preview unavailable for this MINIMUL configuration.") from exc
    return JSONResponse(data, headers={"Cache-Control": "no-store"})


@app.post("/api/public/woodenmax/gate-preview")
def api_woodenmax_gate_preview(body: WoodenMaxGatePreviewBody) -> Response:
    from WEOS.factory.woodenmax_gate_preview import woodenmax_gate_preview

    try:
        result = woodenmax_gate_preview(body)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=422, detail="This preview does not fit the selected size or layout.") from exc
    return JSONResponse(result, headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@app.post("/api/public/woodenmax/swing-estimate")
def api_woodenmax_swing_estimate(body: WoodenMaxSwingEstimateBody) -> Response:
    headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
    try:
        estimate = woodenmax_swing_estimate(body)
    except SwingRatesUnavailable as exc:
        raise HTTPException(status_code=503, detail="Swing estimate temporarily unavailable.", headers=headers) from exc
    return JSONResponse(estimate, headers=headers)


@app.post("/api/public/woodenmax/cnc-louver-estimate")
def api_woodenmax_cnc_louver_estimate(body: WoodenMaxCNCLouverEstimateBody) -> Response:
    headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
    try:
        estimate = woodenmax_cnc_louver_estimate(body)
    except CNCRatesUnavailable as exc:
        raise HTTPException(status_code=503, detail="CNC estimate temporarily unavailable.", headers=headers) from exc
    return JSONResponse(estimate, headers=headers)


@app.post("/api/public/woodenmax/louver-gate-estimate")
def api_woodenmax_louver_gate_estimate(body: WoodenMaxLouverGateEstimateBody) -> Response:
    from WEOS.factory.woodenmax_cnc_louver_estimate import CNCRatesUnavailable

    headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
    try:
        estimate = woodenmax_louver_gate_estimate(body)
    except LouverGeometryUnavailable as exc:
        raise HTTPException(status_code=422, detail=str(exc), headers=headers) from exc
    except CNCRatesUnavailable as exc:
        raise HTTPException(status_code=503, detail="Louver estimate temporarily unavailable.", headers=headers) from exc
    return JSONResponse(estimate, headers=headers)


@app.post("/api/shower/woodenmax-design")
def api_woodenmax_telescopic_design(body: WoodenMaxTelescopicDesignBody) -> Response:
    from WEOS.factory.woodenmax_telescopic import telescopic_design_template
    from WEOS.factory.tenant_catalogue import vendor_gst

    if not vendor_gst.get():
        raise HTTPException(401, "Sign in to use a design template.")
    try:
        design = telescopic_design_template(body)
    except ValueError as exc:
        raise HTTPException(422, "Unsupported telescopic design.") from exc
    return JSONResponse(design, headers={"Cache-Control": "private, no-store"})


@app.get("/api/public/woodenmax/telescopic-options")
def api_woodenmax_telescopic_options() -> Response:
    from WEOS.factory.woodenmax_telescopic import TelescopicPricingUnavailable, telescopic_public_options

    headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
    try:
        return JSONResponse(telescopic_public_options(), headers=headers)
    except (TelescopicPricingUnavailable, FileNotFoundError) as exc:
        raise HTTPException(503, "Telescopic options temporarily unavailable.", headers=headers) from exc


@app.get("/api/public/woodenmax/telescopic-gallery/{preset}")
def api_woodenmax_telescopic_thumbnail(preset: str) -> Response:
    from WEOS.factory.woodenmax_telescopic import TelescopicPricingUnavailable, telescopic_gallery_thumbnail
    try:
        svg=telescopic_gallery_thumbnail(preset)
    except (ValueError,KeyError) as exc:
        raise HTTPException(status_code=404,detail="Unknown gallery design.") from exc
    except (TelescopicPricingUnavailable,FileNotFoundError) as exc:
        raise HTTPException(status_code=503,detail="Preview temporarily unavailable.") from exc
    return Response(svg,media_type="image/svg+xml",headers={
        "Cache-Control":"public, max-age=86400","X-Content-Type-Options":"nosniff",
        "Content-Security-Policy":"default-src 'none'; style-src 'none'; sandbox"})

@app.post("/api/public/woodenmax/telescopic-preview")
def api_woodenmax_telescopic_preview(body: WoodenMaxTelescopicPreviewBody, request: Request) -> Response:
    from WEOS.factory.woodenmax_telescopic import TelescopicPricingUnavailable, telescopic_public_preview

    _limit_pin_attempts(request, "public-telescopic-preview", "", limit=150,
                        message="Too many preview requests. Please retry in a few minutes.")
    headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
    try:
        return JSONResponse(telescopic_public_preview(body), headers=headers)
    except (TelescopicPricingUnavailable, FileNotFoundError) as exc:
        raise HTTPException(503, "Telescopic estimate temporarily unavailable.", headers=headers) from exc
    except ValueError as exc:
        raise HTTPException(422, "This size or option is not supported by the standard stock layout.", headers=headers) from exc


class PublicPackageQuoteBody(BaseModel):
    """Customer calculator input — WoodenMax / public sites. No cost fields accepted back."""

    model_config = {"extra": "allow"}

    product: str = "29mm_premium"
    width: float = 1500
    height: float = 1200
    qty: int = 1
    glass: str | None = "10mm"
    glassThickness: str | None = None
    colour: str | None = "Matte Black"
    color: str | None = None
    frameColour: str | None = None
    mesh: bool | None = None
    meshChoice: str | None = None
    meshShutters: int | None = None
    trackCount: float | None = None
    glassShutters: int | None = 3
    opening: str | None = None
    locking: str | None = "multipoint"
    lock: str | None = None
    lockType: str | None = None
    quoteId: str | None = None
    source: str | None = "woodenmax"
    customerName: str | None = None
    customerMobile: str | None = None
    customerAddress: str | None = None
    name: str | None = None
    mobile: str | None = None
    phone: str | None = None
    address: str | None = None
    projectId: str | None = None
    projectName: str | None = None


@app.post("/api/public/package-quote")
def api_public_package_quote(body: PublicPackageQuoteBody) -> dict[str, Any]:
    """Customer-safe package quotation: design_cost → 2× package price + SVG.

    Strips aluminiumCost / coatingCost / hardware rates / labour / profit / breakdown.
    Persists opaque quoteId for later discount reopen.
    """
    from WEOS.factory.public_package_quote import build_public_package_quote

    payload = body.model_dump()
    # Prefer explicit aliases when provided
    if body.glassThickness and not (body.glass and body.glass != "10mm"):
        payload["glass"] = body.glassThickness
    if body.color and not body.colour:
        payload["colour"] = body.color
    if body.frameColour:
        payload["colour"] = body.frameColour
    if body.lockType and not body.locking:
        payload["locking"] = body.lockType
    elif body.lock and not body.locking:
        payload["locking"] = body.lock
    try:
        result = build_public_package_quote(payload)
    except Exception as exc:
        _log.warning("Public package quote unavailable.")
        raise HTTPException(status_code=400, detail="Package quote unavailable for this configuration.") from exc
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail="Package quote unavailable for this configuration.")
    return result


@app.get("/api/public/package-quote/{quote_id}")
def api_get_public_package_quote(
    quote_id: str,
    preview: bool = Query(False, description="Rebuild SVG preview when true"),
) -> dict[str, Any]:
    """Load a saved customer package quote (selection + package price only)."""
    from WEOS.factory.public_package_quote import get_public_package_quote

    rec = get_public_package_quote(quote_id, include_preview=preview)
    if not rec:
        raise HTTPException(status_code=404, detail=f"Package quote not found: {quote_id}")
    return rec


@app.post("/api/public/package-quote/save")
def api_save_public_package_quote(body: PublicPackageQuoteBody, request: Request) -> dict[str, Any]:
    """Save package quote + customer into WeOS project; return scan/PDF URLs (no cost fields)."""
    from WEOS.factory.public_package_quote import save_public_package_quote
    from WEOS.factory.company_workspace import require_company_gst

    require_company_gst(request)
    payload = body.model_dump()
    if payload.get("projectId"):
        _require_owned_project(str(payload["projectId"]), request)
    if body.glassThickness and not (body.glass and body.glass != "10mm"):
        payload["glass"] = body.glassThickness
    if body.color and not body.colour:
        payload["colour"] = body.color
    if body.frameColour:
        payload["colour"] = body.frameColour
    if body.lockType and not body.locking:
        payload["locking"] = body.lockType
    elif body.lock and not body.locking:
        payload["locking"] = body.lock
    try:
        result = save_public_package_quote(payload, base_url=_public_base_url(request))
    except Exception as exc:
        _log.exception("public package-quote save failed")
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error") or "package quote save failed")
    return result


@app.post("/api/projects/import")
async def api_projects_import(
    request: Request,
    file: UploadFile = File(...),
    projectId: str | None = Query(None),
    name: str = Query("Imported Project"),
    customer: str = Query(""),
) -> dict[str, Any]:
    """Import CSV/Excel into an existing project or create a new one."""
    from WEOS.factory.company_workspace import require_company_gst

    gst = require_company_gst(request)
    data = await file.read()
    try:
        lines = import_bytes(file.filename or "import.csv", data)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if projectId:
        try:
            _, doc = _require_owned_project(projectId, request)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        doc["lines"] = (doc.get("lines") or []) + lines
        saved = save_project(doc, action="import")
    else:
        doc = empty_project(name=name, customer=customer)
        doc["companyGst"] = gst
        doc["lines"] = lines
        saved = save_project(doc, action="import")
    return {
        "projectId": saved["projectId"],
        "imported": len(lines),
        "totalLines": len(saved["lines"]),
        "lines": lines,
    }


@app.post("/api/projects/{project_id}/import")
async def api_project_import(project_id: str, request: Request, file: UploadFile = File(...)) -> dict[str, Any]:
    return await api_projects_import(request, file=file, projectId=project_id)


@app.post("/api/projects/import-pack")
async def api_projects_import_pack(
    request: Request,
    files: list[UploadFile] = File(...),
    customer: str = Form(""),
    customerMobile: str = Form(""),
    customerAddress: str = Form(""),
    customerGst: str = Form(""),
    projectName: str = Form(""),
    quotationId: str = Form(""),
    projectId: str = Form(""),
    commit: str = Form("false"),
    importAdvances: str = Form("true"),
    gst: str = Form(""),
) -> dict[str, Any]:
    """Preview or save a multi-stage Excel/PDF job as one project + account."""
    from WEOS.factory.project_import import commit_imported_project, merge_previews, parse_upload, plan_import_merge

    from WEOS.factory.company_workspace import require_company_gst

    gst = require_company_gst(request, gst)
    if projectId.strip():
        _require_owned_project(projectId.strip(), request)
    packs: list[dict[str, Any]] = []
    errors: list[str] = []
    if not files:
        raise HTTPException(status_code=400, detail="Upload an Excel or PDF of the project")
    for up in files[:6]:
        raw = await up.read()
        fname = str(up.filename or "project").strip() or "project"
        if not raw:
            errors.append(f"{fname}: empty file")
            continue
        if len(raw) > 25 * 1024 * 1024:
            raise HTTPException(status_code=400, detail=f"{fname} is too large (max 25 MB)")
        try:
            packs.append(parse_upload(fname, raw))
        except Exception as exc:
            errors.append(f"{fname}: {exc}")
    if not packs:
        raise HTTPException(status_code=400, detail="; ".join(errors) or "Could not read the file")
    preview = merge_previews(*packs)
    preview["parseWarnings"] = errors
    pid = (projectId or "").strip()
    if pid:
        from WEOS.factory.project_store import load_project

        try:
            existing_doc = load_project(pid)
            preview["merge"] = plan_import_merge(
                existing_doc.get("packageQuotes") or [],
                preview.get("quotes") or [],
                project_id=pid,
            )
            preview["merge"].pop("quotes", None)
        except FileNotFoundError:
            preview["merge"] = None
    do_commit = str(commit or "").strip().lower() in {"1", "true", "yes", "on"}
    if not do_commit:
        preview["ok"] = True
        preview["committed"] = False
        return preview
    try:
        saved = commit_imported_project(
            preview,
            customer=customer,
            customer_mobile=customerMobile or None,
            customer_address=customerAddress or None,
            customer_gst=customerGst or None,
            project_name=projectName or None,
            quotation_id=quotationId or None,
            project_id=(projectId or "").strip() or None,
            company_gst=(gst or "").strip() or None,
            import_advances=str(importAdvances or "true").strip().lower() not in {"0", "false", "no", "off"},
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    saved["preview"] = {
        "quoteCount": preview.get("quoteCount"),
        "advanceCount": preview.get("advanceCount"),
        "projectValue": saved.get("projectValue") or preview.get("projectValue"),
        "advanceTotal": preview.get("advanceTotal"),
        "balance": preview.get("balance"),
        "stages": preview.get("stages"),
        "parseWarnings": errors,
        "merge": {
            "added": saved.get("added") or [],
            "skipped": saved.get("skipped") or [],
            "updated": saved.get("updated") or [],
            "addedCount": saved.get("addedCount") or 0,
            "skippedCount": saved.get("skippedCount") or 0,
            "updatedCount": saved.get("updatedCount") or 0,
            "quoteCountAfter": saved.get("quoteCount"),
        },
        "advanceSkipped": saved.get("advanceSkipped") or 0,
    }
    saved["committed"] = True
    return saved


# ── Product Library admin ──────────────────────────────────

@app.get("/api/admin/meta")
def api_admin_meta() -> dict[str, Any]:
    from WEOS.factory.line_kind import PRODUCT_TYPE_CHOICES
    from WEOS.factory.product_brand import default_product_brand, vendor_brand_scope

    from WEOS.factory.tenant_catalogue import http_request, vendor_gst

    scoped = bool(vendor_brand_scope())
    anonymous = http_request.get() and not vendor_gst.get()
    default_brand = "" if anonymous else default_product_brand()
    brands = [] if anonymous else (([default_brand] if default_brand else []) if scoped else list(BRANDS))

    return {
        "materialUnits": list(MATERIAL_UNITS),
        "formulaVariableHelp": [dict(h) for h in FORMULA_VARIABLE_HELP],
        "defaultQtyFormulaByUnit": dict(DEFAULT_QTY_FORMULA_BY_UNIT),
        "productTypes": [{"id": k, "label": lab} for k, lab in PRODUCT_TYPE_CHOICES],
        "brands": brands,
        "defaultBrand": default_brand,
        "canEnterCustomBrand": scoped,
        "templateKinds": ["customer", "factory"],
        "blockTypes": [
            "logo", "title", "customer_details", "product_image", "price_table",
            "totals", "terms", "footer", "qr", "glass_table", "hardware_table",
            "cutlist_table", "materials_table",
        ],
    }


@app.get("/api/admin/products/{product_id}")
def api_admin_get_product(product_id: str) -> dict[str, Any]:
    try:
        return get_admin_product(product_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/admin/products")
def api_admin_create_product(body: ProductAdminBody) -> dict[str, Any]:
    try:
        return create_product(body.model_dump(exclude_none=True))
    except FileExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/admin/products/{product_id}")
def api_admin_update_product(product_id: str, body: ProductAdminBody) -> dict[str, Any]:
    try:
        return update_product(product_id, body.model_dump(exclude_none=True))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/admin/products/{product_id}/usage")
def api_admin_product_usage(product_id: str) -> dict[str, Any]:
    from WEOS.factory.product_admin import product_usage

    return product_usage(product_id)


@app.delete("/api/admin/products/{product_id}")
def api_admin_delete_product(product_id: str, hard: bool = Query(False)) -> dict[str, Any]:
    try:
        return delete_product(product_id, hard=hard)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ── PDF Template Designer ────────────────────────────────────────────────────

@app.get("/api/templates")
def api_list_templates(brand: str | None = None, kind: str | None = None) -> dict[str, Any]:
    return {"templates": list_templates(brand=brand, kind=kind), "brands": list(BRANDS)}


# ── Live pricing + sections ─────────────────────────────────

@app.get("/api/company/window-service-rates")
def api_workspace_window_service_rates(request: Request) -> dict[str, Any]:
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.window_service_rates import read_workspace_window_service_rates

    return {"rates": read_workspace_window_service_rates(require_company_gst(request))}


@app.put("/api/company/window-service-rates")
def api_save_workspace_window_service_rates(request: Request, body: WindowServiceRatesBody) -> dict[str, Any]:
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.window_service_rates import save_workspace_window_service_rates

    gst = require_company_gst(request)
    try:
        return {"rates": save_workspace_window_service_rates(gst, body.model_dump())}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/quote/live")
@memoize_export_catalogue_reads
def api_quote_live(body: LivePriceRequest) -> dict[str, Any]:
    """Reactive cost + selling amount for product × size × qty."""
    from WEOS.factory.live_pricing import live_price
    from WEOS.factory.customer_rates import lookup_rate
    from WEOS.factory.line_kind import line_world
    from WEOS.factory.tenant_catalogue import prefetch_calculation_kind, prefetch_window_calculation_reads

    payload = body.model_dump()
    world = line_world(payload)
    # Only interactive editor pricing: preserve historical document replay and
    # legacy export behavior. Reject invalid shutter positions instead of
    # silently clipping them to the current number of shutters.
    if payload.get("editorPricingOnly") is True and str(body.system or "").lower() == "sliding":
        from WEOS.factory.layout_options import validate_sliding_fixed_input
        options = payload.get("options") or {}
        raw = payload.get("fixShutters")
        if raw is None:
            raw = options.get("fixShutters")
        count = payload.get("glassShutters") or options.get("glassShutters") or 2
        try:
            validate_sliding_fixed_input(raw, count)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    if world == "window" or (world == "other" and str(body.system or "").lower() in
                            {"sliding", "casement", "openable", "opening", "bifold", "grid", "telescopic"}):
        prefetch_window_calculation_reads(body.product, body.sectionSeries, system=body.system, glass_id=body.glass)
        prefetch_calculation_kind("hardware")
    if body.lookupSavedRate and body.customer and (body.sellingRate is None):
        from WEOS.factory.tenant_catalogue import vendor_gst
        saved = lookup_rate(
            body.customer,
            body.product,
            sale_unit=body.saleUnit,
            section_series=body.sectionSeries,
            company_gst=vendor_gst.get(),
        )
        if saved:
            payload["sellingRate"] = saved.get("sellingRate")
            payload["saleUnit"] = saved.get("saleUnit") or body.saleUnit
            payload["_rateSource"] = "customer_saved"
    result = live_price(payload)
    if payload.get("_rateSource"):
        result["rateSource"] = payload["_rateSource"]
    return result



class QuoteBulkMarkupBody(BaseModel):
    markup: float = Field(ge=0, le=10000, allow_inf_nan=False, strict=True)
    lines: list[dict[str, Any]] = Field(min_length=1, max_length=300)
    projectId: str | None = None


@app.post("/api/quote/bulk-markup")
@memoize_export_catalogue_reads
def api_quote_bulk_markup(body: QuoteBulkMarkupBody, request: Request) -> dict[str, Any]:
    """Plan commercial updates for the current workspace's editable draft only."""
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.quote_bulk_markup import quote_bulk_markup

    require_company_gst(request)
    if body.projectId:
        try:
            _, doc = _require_owned_project(body.projectId, request)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Project not found") from exc
        closed = {"approved", "confirmed", "accepted", "finalized", "ordered", "order",
                  "won", "rejected", "cancelled", "canceled", "archived"}
        if doc.get("approvedQuoteLocked") or doc.get("orderTerms") or str(doc.get("status") or "").lower() in closed:
            raise HTTPException(status_code=409, detail="This quote is locked. Start a new quote for changes.")
    return quote_bulk_markup(body.lines, body.markup)


def _saved_workshop_pack(project_id, request, quote_id=None, version=None, *, drawings=False):
    from WEOS.factory.ledger_store import CONFIRMED_STATUSES
    from WEOS.factory.line_addons import is_line_cancelled
    from WEOS.factory.materials_list import build_quote_materials_list
    from WEOS.factory.shower_offcut_store import load

    try:
        gst, doc = _require_owned_project(project_id, request)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Project not found") from exc
    saved_id = str(doc.get("quotationId") or doc.get("quoteNumber") or project_id)
    if (quote_id and quote_id != saved_id) or (version is not None and version != doc.get("version")):
        raise HTTPException(status_code=409, detail="This saved quote changed. Refresh the project before exporting.")
    if str(doc.get("status") or "").lower() not in CONFIRMED_STATUSES:
        raise HTTPException(status_code=409, detail="Workshop reports are available after this quote is approved.")
    lines = [ln for ln in doc.get("lines") or [] if isinstance(ln, dict) and not is_line_cancelled(ln)]
    if not lines:
        raise HTTPException(status_code=422, detail="This quote has no saved product lines with manufacturing data.")
    options = dict(customer=doc.get("customer"), quote_date=doc.get("quoteDate") or doc.get("updatedAt"),
        colour=doc.get("colour") or doc.get("color"), project_name=doc.get("name"), quote_id=saved_id,
        project_id=project_id, include_elevations=drawings)
    pack = build_quote_materials_list(lines, **options)
    revision = str(doc.get("version") or 1)
    if any(g.get("identity") for g in pack.get("showerPurchasePlan", [])):
        from WEOS.factory.shower_workshop import shower_purchase_plan
        try:
            stock = load(gst,project_id,revision)
        except Exception:
            pack["showerWarehouseUnavailable"] = True
        else:
            pack["showerPurchasePlan"] = shower_purchase_plan(pack["lines"], stock)
            pack["showerWarehouseChecked"] = True
    pack["quoteVersion"] = doc.get("version")
    return gst,doc,revision,pack


def _supplier_pdf_response(pack):
    from WEOS.factory.export_names import export_disposition, export_stem
    from WEOS.factory.supplier_order_pdf import build_supplier_order_pdf

    try:
        pdf = build_supplier_order_pdf(pack)
    except Exception as exc:
        _log.exception("Native supplier order PDF failed")
        raise HTTPException(500, "Supplier Order PDF could not be prepared. The quote is unchanged; reopen the report and retry.") from exc
    filename = export_stem("order", customer=pack.get("customer")) + ".pdf"
    return Response(pdf, media_type="application/pdf", headers={
        "Cache-Control": "private, no-store", "Content-Disposition": export_disposition("attachment", filename)})


@app.get("/api/projects/{project_id}/workshop/{part}", response_class=HTMLResponse)
def api_saved_project_workshop(project_id: str, part: str, request: Request,
                               quoteId: str | None = None, version: int | None = None,
                               format: str = "html") -> Response:
    """Read-only workshop report from the exact approved project, not the active cart."""
    from urllib.parse import quote
    from WEOS.factory.workshop_export import render_workshop_export

    if part not in {"order", "cuts"}:
        raise HTTPException(status_code=404, detail="Unknown workshop report")
    if format not in {"html", "pdf"} or (format == "pdf" and part != "order"):
        raise HTTPException(400, "Native PDF is available for the Supplier Order List.")
    _,_,_,pack = _saved_workshop_pack(project_id,request,quoteId,version,drawings=(format == "html"))
    if format == "pdf":
        return _supplier_pdf_response(pack)
    if pack.get("showerWarehouseChecked"):
        report_base = "/api/projects/" + quote(project_id,safe="") + "/workshop/"
        pack["showerOffcutAction"] = report_base + "offcuts"
        pack["showerOffcutReport"] = report_base + part
    return HTMLResponse(render_workshop_export(pack, part=part), headers={"Cache-Control": "private, no-store"})


class ShowerOffcutBody(BaseModel):
    action: Literal["record", "use"]
    quoteId: str
    version: int | None = None
    stockId: str = ""
    identity: str = ""
    lengthMm: float = 0
    ids: list[str] = Field(default_factory=list, max_length=200)


@app.post("/api/projects/{project_id}/workshop/offcuts")
def api_shower_offcuts(project_id: str, body: ShowerOffcutBody, request: Request) -> dict[str, Any]:
    import re
    from sqlalchemy.exc import IntegrityError
    from WEOS.factory.shower_offcut_store import mutate

    gst,doc,revision,pack = _saved_workshop_pack(project_id,request,body.quoteId,body.version)
    if not pack.get("showerWarehouseChecked"):
        raise HTTPException(409, "Verified workshop stock is unavailable on this order.")
    plans = {p["identity"]:p for p in pack["showerPurchasePlan"] if p.get("identity") and not p.get("hold")}
    piece = None
    ids = []
    if body.action == "record":
        group = plans.get(body.identity)
        if not group or not re.fullmatch(r"[A-Za-z0-9_-]{1,50}",body.stockId):
            raise HTTPException(422,"Choose a verified profile and enter the physical piece label (letters, numbers, - or _).")
        piece = dict(id=body.stockId,identity=body.identity,lengthMm=body.lengthMm,
                     sourceProject=project_id,sourceRevision=revision,sourceQuote=pack["quoteId"],
                     sourceName=str(doc.get("name") or "")[:120])
    else:
        eligible = {b["offcut"]["id"] for p in plans.values() for b in p.get("allocations",[]) if b.get("offcut")}
        if not body.ids or any(i not in eligible for i in body.ids):
            raise HTTPException(409,"The planned stock changed. Reload before recording usage.")
        ids = body.ids
    try:
        mutate(gst,project_id,revision,body.action,piece=piece,used_ids=ids)
    except (ValueError, IntegrityError) as exc:
        raise HTTPException(409, detail=str(exc) if isinstance(exc,ValueError) else "Stock changed. Reload and retry.") from exc
    except ConnectionError as exc:
        raise HTTPException(503, detail=str(exc)) from exc
    return {"ok":True}


@app.post("/api/quote/materials-list")
async def api_quote_materials_list(request: Request) -> Response:
    """Printable materials + hardware list for products already on the quote.

    Scope is quote membership only — callers must pass cart lines that were
    added via Add to cart (never unsaved canvas / form draft).
    """
    from starlette.concurrency import run_in_threadpool
    from WEOS.factory.materials_list import build_quote_materials_list
    from WEOS.factory.workshop_export import render_workshop_export

    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        body = {}
    lines = body.get("lines") or body.get("items") or []
    if not isinstance(lines, list):
        lines = []
    # Drop empty / cancelled stubs — never invent materials from a draft.
    lines = [ln for ln in lines if isinstance(ln, dict) and not ln.get("cancelled")]
    if not lines:
        raise HTTPException(status_code=400, detail="Add products to the quote first (Add to cart)")
    part = body.get("part")
    format = body.get("format") or "html"
    if part is not None and part not in ("order", "cuts"):
        raise HTTPException(status_code=400, detail="Choose Order list or Cutting list")
    if format not in ("html", "pdf") or (format == "pdf" and part != "order"):
        raise HTTPException(400, "Native PDF is available for the Supplier Order List.")
    pack = await run_in_threadpool(
        build_quote_materials_list, lines,
        customer=body.get("customer") or body.get("customerName"),
        quote_date=body.get("date") or body.get("quoteDate"),
        colour=body.get("colour") or body.get("color"),
        project_name=body.get("projectName") or body.get("project"),
        quote_id=body.get("quotationId"),
        project_id=body.get("projectId"), include_elevations=(format == "html"),
    )
    if format == "pdf":
        return await run_in_threadpool(_supplier_pdf_response, pack)
    html = await run_in_threadpool(render_workshop_export, pack, part=part)
    return HTMLResponse(content=html, media_type="text/html; charset=utf-8",
                        headers={"Cache-Control": "private, no-store"})


@app.get("/api/stock")
def api_stock_viewer() -> dict[str, Any]:
    """Reusable aluminium remnant / bar stock for the Stock viewer UI."""
    from WEOS.factory.remnant_stock import stock_viewer_payload

    return stock_viewer_payload()


@app.post("/api/stock/remnants")
async def api_stock_merge_remnants(request: Request) -> dict[str, Any]:
    """Persist quote remnants (>~3 ft) into leftover stock."""
    from WEOS.factory.remnant_stock import merge_remnants_into_stock

    try:
        raw = await request.json()
    except Exception:
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    remnants = raw.get("remnants") or raw.get("leftovers") or []
    if not isinstance(remnants, list):
        remnants = []
    return merge_remnants_into_stock(remnants)


@app.get("/api/sale-units")
def api_sale_units() -> dict[str, Any]:
    from WEOS.factory.live_pricing import SALE_UNITS

    return {"units": SALE_UNITS}


@app.get("/api/customers/markup-history")
def api_customer_markup_history(request: Request, response: Response, customer: str = "", mobile: str = "",
                                customerGst: str = "", excludeProject: str = "") -> dict[str, Any]:
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.customer_markup_history import customer_markup_history

    g = require_company_gst(request)
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return customer_markup_history(g, customer, mobile, customerGst, excludeProject)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/customers/rates")
def api_list_customer_rates(request: Request, gst: str | None = None) -> dict[str, Any]:
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.customer_rates import list_customers_with_rates

    g = require_company_gst(request, gst)
    return {"customers": list_customers_with_rates(company_gst=g)}


@app.get("/api/customers/{customer}/rates")
def api_get_customer_rates(customer: str, request: Request, gst: str | None = None) -> dict[str, Any]:
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.customer_rates import load_customer_rates

    g = require_company_gst(request, gst)
    return load_customer_rates(customer, company_gst=g)


@app.post("/api/customers/rates")
def api_save_customer_rate(body: CustomerRateBody, request: Request, gst: str | None = None) -> dict[str, Any]:
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.customer_rates import save_customer_rate

    g = require_company_gst(request, gst)
    return save_customer_rate(
        body.customer,
        product=body.product,
        selling_rate=body.sellingRate,
        sale_unit=body.saleUnit,
        section_series=body.sectionSeries,
        notes=body.notes,
        company_gst=g,
    )


# ── Company Setup / GST workspace ────────────────────────────────────────────

@app.get("/api/company")
def api_get_company(request: Request, gst: str | None = None) -> dict[str, Any]:
    from WEOS.factory.company_store import load_company_by_gst, public_company_profile
    from WEOS.factory.company_workspace import require_company_gst

    try:
        g = require_company_gst(request, gst)
    except HTTPException:
        return {"ok": False, "loggedIn": False, "companyName": "", "gstNo": ""}
    return public_company_profile(load_company_by_gst(g) or {})


@app.put("/api/company")
@app.post("/api/company")
def api_save_company(body: CompanyBody, request: Request, response: Response, gst: str | None = None) -> dict[str, Any]:
    from WEOS.factory.company_store import (
        company_has_login_pin, is_independent_workspace, load_company_by_gst, mint_workspace_session, save_company_by_gst,
        validate_login_pin, verify_login_pin,
    )
    from WEOS.factory.company_workspace import require_company_gst

    g = require_company_gst(request, gst)
    payload = body.model_dump(exclude_none=True)
    prior_company = load_company_by_gst(g) or {}
    if is_independent_workspace(g) and "email" in payload:
        if payload["email"].strip().casefold() != str(prior_company.get("email") or "").strip().casefold():
            raise HTTPException(400, "This is your verified login email and cannot be changed in Company Settings.")
        payload.pop("email")
    old_pin = payload.pop("oldLoginPin", None)
    if payload.pop("clearLoginPin", False):
        raise HTTPException(status_code=400, detail="A company login PIN is required.")
    new_pin = payload.get("loginPin") or payload.get("deletePin")
    if new_pin is not None:
        try:
            payload["loginPin"] = validate_login_pin(new_pin)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        _limit_pin_attempts(request, "change", g, limit=8)
        if company_has_login_pin(g) and not verify_login_pin(g, old_pin):
            raise HTTPException(status_code=400, detail="Current PIN or password is incorrect.")
        if verify_login_pin(g, new_pin):
            raise HTTPException(status_code=400, detail="Choose a different PIN or password.")
        payload.update(loginSessions=[], pinResetHash=None, pinResetExpiresAt=None, pinResetSentTo=None)
    payload.pop("deletePin", None)
    payload["gstNo"] = g
    try:
        saved = save_company_by_gst(g, payload)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if new_pin is not None:
        saved["sessionToken"] = mint_workspace_session(g, login_pin=new_pin)
        _set_workspace_cookie(response, saved["sessionToken"])
        from WEOS.factory.company_mail import send_pin_changed_email
        saved["notificationSent"] = send_pin_changed_email(prior_company)
    return saved


_pin_attempts: OrderedDict[tuple[str, str, str], tuple[float, int]] = OrderedDict()
_pin_attempts_lock = Lock()


def _limit_pin_attempts(request: Request, action: str, identity: str, *, limit: int,
                        message: str = "Too many PIN attempts. Try again in five minutes.") -> None:
    client = request.client.host if request.client else ""
    key = (action, client, identity.strip().upper()[:150])
    now = monotonic()
    with _pin_attempts_lock:
        expiry, count = _pin_attempts.get(key, (0, 0))
        if now >= expiry:
            expiry, count = now + 300, 0
        if count >= limit:
            raise HTTPException(status_code=429, detail=message)
        _pin_attempts[key] = expiry, count + 1
        _pin_attempts.move_to_end(key)
        if len(_pin_attempts) > 10000:
            _pin_attempts.popitem(last=False)


def _set_workspace_cookie(response: Response, token: str | None, *, installed: bool = False) -> None:
    if token:
        from WEOS.factory.company_store import INSTALLED_SESSION_IDLE_DAYS, SESSION_DAYS

        days = INSTALLED_SESSION_IDLE_DAYS if installed else SESSION_DAYS
        response.set_cookie("weos_workspace", token, httponly=True, secure=True, samesite="strict",
                            path="/api", max_age=days * 86400)
    else:
        response.delete_cookie("weos_workspace", path="/api", httponly=True, secure=True, samesite="strict")


class CompanyWorkspaceOpenBody(BaseModel):
    """JSON body for POST /api/company/workspace/open (login or session restore)."""

    model_config = {"extra": "allow"}

    login: str | None = None
    gstNo: str | None = None
    pin: str | None = None
    sessionToken: str | None = None
    create: bool = False
    includeSummary: bool = True
    restoreSession: bool = False
    installedApp: bool = False
    clientDevice: str | None = Field(None, max_length=24)
    companyName: str | None = None
    email: str | None = None
    phone: str | None = None
    address: str | None = None
    website: str | None = None
    tagline: str | None = None
    state: str | None = None
    stateCode: str | None = None
    pan: str | None = None
    bankDetails: str | None = None
    cin: str | None = None
    terms: str | None = None


@app.post("/api/company/workspace/open")
def api_company_workspace_open(body: CompanyWorkspaceOpenBody, request: Request, response: Response) -> dict[str, Any]:
    """Seller login: GST / company name / mobile + PIN or password (or session)."""
    from WEOS.factory.company_workspace import open_workspace
    from WEOS.factory.company_store import WorkspaceSessionEnded, WorkspaceSessionUnavailable, gst_for_session_token

    dumped = body.model_dump(exclude_none=True)
    gst = dumped.pop("gstNo", None)
    # Default false — create:true is only for explicit first-time registration.
    create = bool(dumped.pop("create", False))
    if create:
        raise HTTPException(409, "Create your account at /signup and verify your email first.")
    pin = dumped.pop("pin", None)
    session_token = dumped.pop("sessionToken", None)
    login = dumped.pop("login", None)
    include_summary = dumped.pop("includeSummary", True)
    installed_app = dumped.pop("installedApp", False)
    client_device = dumped.pop("clientDevice", None)
    restore = dumped.pop("restoreSession", False)
    if pin:
        _limit_pin_attempts(request, "login", str(gst or login or ""), limit=12)
        _limit_pin_attempts(request, "login-global", "", limit=60)
    response.headers["Cache-Control"] = "private, no-store"
    try:
        if restore and not (pin or create or login):
            session_token = session_token or request.cookies.get("weos_workspace")
            if not session_token:
                return {"ok": False, "signedOut": True}
            if not gst:
                gst = gst_for_session_token(session_token, strict=True)
                if not gst:
                    raise WorkspaceSessionEnded("Workspace session ended. Log in with your PIN or password.")
        workspace = open_workspace(
            str(gst or "") or None,
            profile=dumped or None,
            create=create,
            pin=pin,
            session_token=session_token,
            login=login,
            include_summary=include_summary,
            installed_app=installed_app,
        )
        if workspace.get("sessionToken"):
            _set_workspace_cookie(response, workspace["sessionToken"], installed=installed_app)
        first_sign_in = bool(pin and not session_token)
        if (first_sign_in or client_device) and workspace.get("sessionToken") and workspace.get("gstNo"):
            try:
                from WEOS.factory.platform_vendor_activity import record
                record(str(workspace["gstNo"]), "login" if first_sign_in else "launch",
                       device=client_device, installed=installed_app)
            except Exception:
                _log.warning("Could not record workspace launch mode")
        return workspace
    except WorkspaceSessionUnavailable as exc:
        raise HTTPException(status_code=503, detail="Still connecting to your workspace. Please retry.",
                            headers={"Cache-Control": "no-store"}) from exc
    except WorkspaceSessionEnded as exc:
        raise HTTPException(status_code=401, detail=str(exc),
                            headers={"X-WEOS-Workspace-Session": "ended", "Cache-Control": "no-store"}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


class CompanyWorkspaceLogoutBody(BaseModel):
    gstNo: str | None = None
    sessionToken: str | None = None


@app.post("/api/company/workspace/logout")
def api_company_workspace_logout(request: Request, response: Response, body: CompanyWorkspaceLogoutBody | None = None) -> dict[str, Any]:
    from WEOS.factory.company_workspace import logout_workspace

    payload = (body.model_dump(exclude_none=True) if body else {}) or {}
    _set_workspace_cookie(response, None)
    token = payload.get("sessionToken")
    if not token and request.headers.get("sec-fetch-site") not in {"same-site", "cross-site"}:
        token = request.cookies.get("weos_workspace")
    return logout_workspace(session_token=token) if token else {"ok": True, "loggedOut": True}


class CompanyPinResetRequestBody(BaseModel):
    identifier: str | None = Field(None, max_length=32)
    gstNo: str | None = Field(None, max_length=32)
    phone: str | None = Field(None, max_length=32)
    email: str = Field(max_length=254)


@app.post("/api/company/workspace/pin-reset/request")
def api_company_pin_reset_request(body: CompanyPinResetRequestBody, request: Request) -> dict[str, Any]:
    from WEOS.factory.company_workspace import recovery_mobile, request_pin_reset
    import re

    ident = (body.identifier or body.gstNo or body.phone or "").strip()
    gst = bool(re.fullmatch(r"[0-9]{2}[A-Za-z0-9]{13}", ident))
    phone = bool(re.fullmatch(r"[+() .0-9-]{7,25}", ident)) and 7 <= len(recovery_mobile(ident)) <= 15
    if not (gst or phone) or not re.fullmatch(r"[^ @]+@[^ @]+\.[^ @]+", body.email.strip()):
        raise HTTPException(400, "Enter a valid GSTIN or mobile number and your registered email.")
    _limit_pin_attempts(request, "recovery", ident.upper() if gst else recovery_mobile(ident), limit=5)
    _limit_pin_attempts(request, "recovery-email", body.email.strip().casefold(), limit=5)
    _limit_pin_attempts(request, "recovery-global", "", limit=35)
    from WEOS.factory.company_mail import mail_configured
    if not mail_configured():
        raise HTTPException(503, "Reset email is unavailable right now. Please try again later.")
    return request_pin_reset(
        ident, phone=body.phone if body.gstNo and not body.identifier else None, email_address=body.email,
        base_url=_public_base_url(request),
    )


class CompanyPinResetConfirmBody(BaseModel):
    token: str
    pin: str


@app.post("/api/company/workspace/pin-reset/confirm")
def api_company_pin_reset_confirm(body: CompanyPinResetConfirmBody, request: Request, response: Response) -> dict[str, Any]:
    from WEOS.factory.company_workspace import confirm_pin_reset

    _limit_pin_attempts(request, "reset-confirm", "", limit=20)
    try:
        workspace = confirm_pin_reset(body.token, body.pin)
        _set_workspace_cookie(response, workspace.get("sessionToken"))
        return workspace
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc



class OwnerVendorRecoveryBody(BaseModel):
    identifier: str = Field(max_length=35)
    reviewedRecipient: str | None = Field(None, max_length=64)
    ownerPin: str | None = None


def _vendor_recovery_owner() -> str:
    from WEOS.factory.platform_usage import owner_gst
    from WEOS.factory.tenant_catalogue import vendor_gst

    owner = owner_gst()
    if not owner or vendor_gst.get() != owner:
        raise HTTPException(404, detail="Not found")
    return owner


def _owner_recovery_target(identifier: str, owner: str) -> tuple[dict[str, Any], str, str]:
    import re
    from hashlib import sha256
    from WEOS.factory.company_store import is_independent_workspace, iter_company_docs, load_company_by_gst, workspace_access_paused
    from WEOS.factory.company_workspace import recovery_mobile

    ident = identifier.strip()
    if re.fullmatch(r"[0-9]{2}[A-Za-z0-9]{13}", ident) or is_independent_workspace(ident.upper()):
        company = load_company_by_gst(ident.upper())
        hits = [company] if company else []
    elif re.fullmatch(r"[+() .0-9-]{7,25}", ident) and 7 <= len(recovery_mobile(ident)) <= 15:
        mobile = recovery_mobile(ident)
        hits = [doc for doc in iter_company_docs() if recovery_mobile(doc.get("phone")) == mobile]
    else:
        raise HTTPException(400, detail="Enter the vendor's full GSTIN or registered mobile.")
    if len(hits) > 1:
        raise HTTPException(409, detail="This mobile matches multiple workspaces. Use the vendor’s GSTIN.")
    if not hits or hits[0].get("gstNo") == owner:
        raise HTTPException(404, detail="Vendor workspace not found. For your own account use Forgot PIN.")
    doc = hits[0]
    if workspace_access_paused(doc):
        raise HTTPException(409, detail="Re-enable this workspace before sending PIN recovery.")
    email = str(doc.get("email") or "").strip()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise HTTPException(409, detail="This vendor has no registered email. No recovery link was sent.")
    local, _, domain = email.partition("@")
    masked = (local[:2] + "•••@" + domain)[:100]
    marker = sha256(f'{doc["gstNo"]}|{email.casefold()}'.encode()).hexdigest()
    return doc, masked, marker


@app.post("/api/platform/vendor-recovery/lookup")
def api_owner_vendor_recovery_lookup(body: OwnerVendorRecoveryBody, request: Request) -> dict[str, str]:
    owner = _vendor_recovery_owner()
    _limit_pin_attempts(request, "owner-vendor-lookup", owner, limit=25,
                        message="Too many vendor lookups. Wait five minutes.")
    doc, masked, marker = _owner_recovery_target(body.identifier, owner)
    return {"companyName": str(doc.get("companyName") or "Vendor workspace"),
            "registeredEmail": masked, "reviewedRecipient": marker}


@app.post("/api/platform/vendor-recovery/send")
def api_owner_vendor_recovery_send(body: OwnerVendorRecoveryBody, request: Request) -> dict[str, Any]:
    from datetime import datetime, timezone
    from uuid import uuid4
    from WEOS.db.durable_store import put_json
    from WEOS.factory.company_mail import mail_configured, send_pin_reset_email
    from WEOS.factory.company_store import mint_pin_reset_token, verify_login_pin

    owner = _vendor_recovery_owner()
    _limit_pin_attempts(request, "owner-vendor-pin", owner, limit=6,
                        message="Too many recovery attempts. Wait five minutes.")
    if not verify_login_pin(owner, body.ownerPin):
        raise HTTPException(403, detail="Enter your own correct owner PIN to send recovery.")
    doc, _, marker = _owner_recovery_target(body.identifier, owner)
    if marker != body.reviewedRecipient:
        raise HTTPException(409, detail="Review the vendor again before sending the link.")
    if not mail_configured():
        raise HTTPException(503, detail="Recovery email is temporarily unavailable.")
    target = doc["gstNo"]
    _limit_pin_attempts(request, "owner-vendor-email", target, limit=2,
                        message="A recovery email was recently requested for this vendor. Wait five minutes.")
    base = _public_base_url(request)
    try:
        token = mint_pin_reset_token(target)
    except ValueError as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    if not send_pin_reset_email(to_email=str(doc["email"]).strip(),
            company_name=str(doc.get("companyName") or "CutList workspace"),
            reset_url=f"{base.rstrip('/')}/pin-reset?token={token}", assisted=True):
        raise HTTPException(502, detail="The mail service did not confirm the recovery email.")
    put_json("owner-vendor-recovery:" + uuid4().hex, "owner_vendor_recovery", {
        "owner": owner, "target": target, "sentAt": datetime.now(timezone.utc).isoformat(),
    })
    return {"ok": True, "message": "Recovery link sent to the vendor’s registered email."}


@app.post("/api/company/getting-started/claim")
def api_company_getting_started_claim() -> dict[str, bool]:
    from WEOS.factory.company_store import claim_getting_started
    from WEOS.factory.tenant_catalogue import vendor_gst

    gst = vendor_gst.get()
    if not gst:
        raise HTTPException(status_code=401, detail="Sign in to your company workspace.")
    try:
        return {"show": claim_getting_started(gst)}
    except FileNotFoundError:
        raise HTTPException(status_code=401, detail="Sign in to your company workspace.")


@app.post("/api/company/work-activity", status_code=204)
def api_company_work_activity(request: Request):
    """A foreground work signal for the authenticated workspace only."""
    from WEOS.factory.platform_usage import owner_gst
    from WEOS.factory.platform_vendor_activity import record
    from WEOS.factory.tenant_catalogue import vendor_gst

    gst = vendor_gst.get()
    if not gst:
        raise HTTPException(status_code=401, detail="Sign in to your company workspace.")
    owner = owner_gst()
    if not owner or owner == gst:
        return Response(status_code=204)
    _limit_pin_attempts(request, "work-activity", gst, limit=15, message="Activity already recorded recently.")
    try:
        record(gst, "interaction")
    except Exception:
        _log.warning("CutList workspace interaction could not be recorded.")
        raise HTTPException(status_code=503, detail="Activity recording temporarily unavailable")
    return Response(status_code=204)


@app.get("/api/platform/vendors")
def api_platform_vendor_directory(offset: int = Query(0, ge=0), q: str = Query("", max_length=100),
                                  reminders: bool = False) -> dict[str, Any]:
    from WEOS.factory.company_store import displayed_gst, iter_company_docs
    from WEOS.factory.company_workspace import recovery_mobile

    owner = _vendor_recovery_owner()
    term = q.strip().casefold()
    vendors = []
    candidates = []
    for company in iter_company_docs():
        key = company.get("gstNo") or ""
        if not key or key == owner:
            continue
        name = str(company.get("companyName") or "Unnamed workspace")
        phone = recovery_mobile(company.get("phone"))
        mail = str(company.get("email") or "").strip()
        if term and term not in " ".join((name, displayed_gst(key), phone, mail)).casefold():
            continue
        if reminders and (company.get("accountStatus") or "active") == "active":
            from WEOS.factory.first_quote_onboarding import email_for
            candidates.append((key, email_for(company)))
        who, _, domain = mail.partition("@")
        vendors.append({
            "workspaceId": key,
            "name": name,
            "gstin": displayed_gst(key),
            "mobile": ("••••" + phone[-4:]) if phone else "",
            "email": (who[:2] + "•••@" + domain) if domain else "",
            "status": company.get("accountStatus") or "active",
        })
    if reminders:
        from WEOS.factory.first_quote_onboarding import eligibility
        try:
            eligible = eligibility(candidates)
        except Exception as exc:
            raise HTTPException(503, detail="Reminder eligibility is temporarily unavailable.") from exc
        vendors = [{**row, "reminder": eligible[row["workspaceId"]]} for row in vendors
                   if row["workspaceId"] in eligible]
    vendors.sort(key=lambda row: (row["name"].casefold(), row["workspaceId"]))
    page = vendors[offset:offset+24]
    try:
        from WEOS.factory.platform_vendor_activity import summaries
        activity = summaries([row["workspaceId"] for row in page])
    except Exception:
        activity = {}
    for row in page:
        row["activity"] = activity.get(row["workspaceId"])
    return {"vendors": page, "total": len(vendors), "offset": offset, "limit": 24}


class OwnerVendorGuideBody(BaseModel):
    workspaceId: str = Field(max_length=35)
    reviewedRecipient: str = Field(min_length=64, max_length=64)
    ownerPin: str = Field(max_length=64)
    hasQuote: bool = False


def _guide_review_marker(row, doc):
    from hashlib import sha256
    from WEOS.factory.first_quote_onboarding import copy_for

    subject, message = copy_for(row["hasQuote"], doc)
    return sha256(f'{row["recipient"]}\n{subject}\n{message}'.encode()).hexdigest()


@app.get("/api/platform/vendor-guide")
def api_owner_vendor_guide(workspaceId: str = Query(..., max_length=35)):
    from WEOS.factory.company_mail import no_reply_configured
    from WEOS.factory.company_store import load_company_by_gst, workspace_access_paused
    from WEOS.factory.first_quote_onboarding import GUIDE_URL, copy_for, eligibility, email_for, guide_bytes

    owner = _vendor_recovery_owner()
    target = workspaceId.upper()
    doc = load_company_by_gst(target, strict=True) if target != owner else None
    if not doc or workspace_access_paused(doc) or not (email := email_for(doc)):
        raise HTTPException(409, detail="This vendor is no longer eligible for this email.")
    try:
        guide_bytes(WEBSITE_DIR)
        row = eligibility([(target, email)]).get(target)
    except (OSError, ValueError, RuntimeError) as exc:
        raise HTTPException(503, detail="The screenshot guide is temporarily unavailable.") from exc
    if not row or not row["canSend"]:
        raise HTTPException(409, detail="This vendor does not currently need a reminder. Refresh the list.")
    subject, message = copy_for(row["hasQuote"], doc)
    return {"subject": subject, "body": message, "guideUrl": GUIDE_URL,
            "senderReady": no_reply_configured(), "hasQuote": row["hasQuote"],
            "reviewedRecipient": _guide_review_marker(row, doc)}


@app.post("/api/platform/vendor-guide/send")
def api_owner_vendor_guide_send(body: OwnerVendorGuideBody, request: Request):
    from hmac import compare_digest
    from WEOS.factory.company_mail import no_reply_configured, send_email
    from WEOS.factory.company_store import load_company_by_gst, verify_login_pin, workspace_access_paused
    from WEOS.factory.first_quote_onboarding import (
        GUIDE_NAME, copy_for, eligibility, email_for, finish, guide_bytes, reserve,
    )

    owner = _vendor_recovery_owner()
    _require_panel_write_origin(request)
    _limit_pin_attempts(request, "owner-guide-send", owner, limit=16,
                        message="Too many send attempts. Wait five minutes.")
    if not verify_login_pin(owner, body.ownerPin):
        raise HTTPException(403, detail="Enter your own correct owner PIN or password.")
    target = body.workspaceId.upper()
    doc = load_company_by_gst(target, strict=True) if target != owner else None
    if not doc or workspace_access_paused(doc) or not (email := email_for(doc)):
        raise HTTPException(409, detail="This vendor is no longer eligible for this email.")
    try:
        row = eligibility([(target, email)]).get(target)
        if not row:
            raise HTTPException(409, detail="This vendor has used CutList recently and no longer needs a reminder.")
        if not compare_digest(_guide_review_marker(row, doc), body.reviewedRecipient):
            raise HTTPException(409, detail="The recipient or email preview changed. Refresh and review the vendor again.")
        if row["hasQuote"] != body.hasQuote:
            raise HTTPException(409, detail="This account changed. Refresh the list and review the email again.")
        if not row["canSend"]:
            raise HTTPException(409, detail="Wait seven days before sending another reminder.")
        if not no_reply_configured():
            raise HTTPException(503, detail="The CutList no-reply sender is unavailable. No mail was sent.")
        attachment = guide_bytes(WEBSITE_DIR)
        reserve(owner, target, email)
    except ValueError as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    except (OSError, RuntimeError) as exc:
        raise HTTPException(503, detail="Reminder preparation is temporarily unavailable. No mail was sent.") from exc
    accepted = False
    try:
        subject, message = copy_for(row["hasQuote"], doc)
        accepted = send_email(email, subject, message, purpose="vendor-first-quote-guide",
                              attachment=(GUIDE_NAME, attachment))
    except Exception:
        _log.warning("CutList guide mail provider did not confirm dispatch.")
    try:
        finish(email, accepted)
    except Exception:
        _log.error("Could not finalize CutList guide send; durable reservation prevents immediate duplicates.")
    if not accepted:
        raise HTTPException(502, detail="Delivery was not confirmed. The attempt is logged and repeat sending is paused.")
    return {"ok": True, "message": "Guide email accepted by the mail provider."}


class OwnerWorkspaceAction(BaseModel):
    workspaceId: str = Field(max_length=35)
    action: str = Field(max_length=18)
    expectedStatus: str = Field(max_length=18)
    ownerPin: str


@app.post("/api/platform/vendors/action")
def api_platform_vendor_action(body: OwnerWorkspaceAction, request: Request) -> dict[str, Any]:
    from WEOS.factory.company_store import set_workspace_account_status, verify_login_pin

    owner = _vendor_recovery_owner()
    _limit_pin_attempts(request, "owner-vendor-actions", owner, limit=8,
                       message="Too many account actions. Wait five minutes.")
    if not verify_login_pin(owner, body.ownerPin):
        raise HTTPException(403, detail="Enter your own correct owner PIN.")
    try:
        status = set_workspace_account_status(body.workspaceId, actor=owner, action=body.action,
                                              expected=body.expectedStatus)
    except FileNotFoundError as exc:
        raise HTTPException(404, detail="Vendor workspace not found.") from exc
    except ValueError as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    return {"ok": True, "status": status, "message": {
        "active": "Workspace re-enabled. The vendor must sign in again.",
        "disabled": "Workspace disabled. Active sessions and reset links were revoked.",
        "delete-review": "Workspace disabled and flagged for deletion review. No records were deleted.",
    }[status]}

class VendorSignupBody(BaseModel):
    name: str = Field(max_length=120)
    phone: str = Field(max_length=25)
    email: str = Field(max_length=254)
    taxId: str = Field("", max_length=80)


@app.post("/api/company/workspace/signup/request")
def api_vendor_signup(body: VendorSignupBody, request: Request) -> dict[str, Any]:
    from WEOS.factory.company_mail import mail_configured
    from WEOS.factory.vendor_registration import request_vendor_signup

    _limit_pin_attempts(request, "signup", body.email.strip().casefold(), limit=5)
    _limit_pin_attempts(request, "signup-global", "", limit=35)
    if not mail_configured():
        raise HTTPException(503, "Email activation is unavailable right now. Please try again later.")
    try:
        return request_vendor_signup(name=body.name, phone=body.phone, email=body.email,
            tax_id=body.taxId, base_url=_public_base_url(request))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(503, "Email activation is temporarily unavailable.") from exc


@app.post("/api/company/workspace/signup/confirm")
def api_vendor_signup_confirm(body: CompanyPinResetConfirmBody, request: Request) -> dict[str, Any]:
    from WEOS.factory.vendor_registration import confirm_vendor_signup

    _limit_pin_attempts(request, "signup-confirm", "", limit=20)
    try:
        confirm_vendor_signup(body.token, body.pin)
        return {"ok": True}
    except (ValueError, PermissionError) as exc:
        raise HTTPException(400, str(exc)) from exc



class SignupCodeRequestBody(BaseModel):
    name: str = Field(max_length=120)
    phone: str = Field(max_length=25)
    email: str = Field(max_length=254)
    gst: str = Field("", max_length=15)


class SignupCodeConfirmBody(BaseModel):
    challenge: str = Field(max_length=43)
    code: str = Field(max_length=6)
    pin: str = Field(max_length=64)


@app.post("/api/company/workspace/signup/code/request")
def api_signup_code_request(body: SignupCodeRequestBody, request: Request) -> dict[str, Any]:
    from WEOS.factory.company_mail import mail_configured
    from WEOS.factory.vendor_registration import request_signup_code

    _require_panel_write_origin(request)
    _limit_pin_attempts(request, "signup", body.email.strip().casefold(), limit=5)
    _limit_pin_attempts(request, "signup-global", "", limit=35)
    if not mail_configured():
        raise HTTPException(503, "Email verification is temporarily unavailable.")
    try:
        return request_signup_code(name=body.name, phone=body.phone, email=body.email, gst=body.gst)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(503, "Could not send the verification code. Please try again.") from exc


@app.post("/api/company/workspace/signup/code/confirm")
def api_signup_code_confirm(body: SignupCodeConfirmBody, request: Request) -> dict[str, Any]:
    from WEOS.factory.vendor_registration import confirm_signup_code

    _require_panel_write_origin(request)
    _limit_pin_attempts(request, "signup-confirm", "", limit=20)
    try:
        return confirm_signup_code(body.challenge, body.code, body.pin)
    except (ValueError, PermissionError) as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/company/workspace/signup/link/request")
def api_signup_link_request(body: SignupCodeRequestBody, request: Request) -> dict[str, Any]:
    from WEOS.factory.company_mail import mail_configured
    from WEOS.factory.vendor_registration import request_signup_link

    _require_panel_write_origin(request)
    _limit_pin_attempts(request, "signup", body.email.strip().casefold(), limit=5)
    _limit_pin_attempts(request, "signup-global", "", limit=35)
    if not mail_configured():
        raise HTTPException(503, "Email verification is temporarily unavailable.")
    try:
        return request_signup_link(name=body.name, phone=body.phone, email=body.email, gst=body.gst)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(503, "Could not send the verification link. Please try again.") from exc


class SignupLinkConfirmBody(BaseModel):
    token: str = Field(max_length=43)
    pin: str = Field(max_length=64)


@app.post("/api/company/workspace/signup/link/confirm")
def api_signup_link_confirm(body: SignupLinkConfirmBody, request: Request) -> dict[str, Any]:
    from WEOS.factory.vendor_registration import confirm_signup_link

    _require_panel_write_origin(request)
    _limit_pin_attempts(request, "signup-confirm", "", limit=20)
    try:
        return confirm_signup_link(body.token, body.pin)
    except (ValueError, PermissionError) as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/activate-account")
def activate_account_page(token: str = "") -> HTMLResponse:
    return _set_pin_page(token, activate=True)


@app.get("/pin-reset")
def pin_reset_page(token: str = "") -> HTMLResponse:
    return _set_pin_page(token)


def _set_pin_page(token: str, *, activate: bool = False) -> HTMLResponse:
    # Only the generated URL-safe token alphabet is permitted in the script.
    import re

    token = token if re.fullmatch(r"[A-Za-z0-9_-]{43}", token) else ""
    endpoint = "/api/company/workspace/signup/confirm" if activate else "/api/company/workspace/pin-reset/confirm"
    title = "Activate your CutList account" if activate else "Set a new PIN or password"
    intro = ("Choose a PIN or password, then log in with your email or mobile." if activate else
             "Choose a new PIN or password, then log in with your registered details.")
    return HTMLResponse(
        f"""<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<link rel="icon" href="/static/cutlist-icon-32.png"/>
<title>{title}</title>
<style>
body{{font-family:system-ui,sans-serif;background:#e8e3d8;color:#141410;margin:0;padding:1.5rem}}
.card{{max-width:420px;margin:2rem auto;background:#fffdf9;border:1px solid rgba(20,20,16,.12);border-radius:14px;padding:1.2rem}}
label{{display:block;font-size:.78rem;margin:.55rem 0 .2rem}}
input{{width:100%;padding:.5rem .6rem;border-radius:10px;border:1px solid rgba(20,20,16,.18);font:inherit;box-sizing:border-box}}
button{{margin-top:.85rem;background:#0a5a48;color:#fff;border:0;border-radius:10px;padding:.55rem .9rem;font-weight:600;cursor:pointer}}
.muted{{color:#5c584f;font-size:.82rem}}
.err{{color:#8c1f18;font-size:.82rem;min-height:1.1em}}
</style></head><body>
<div class="card">
  <h1 style="font-size:1.2rem;margin:.1rem 0 .35rem">{title}</h1>
  <p class="muted">{intro}</p>
  <label for="mode">Choose sign-in method</label>
  <select id="mode"><option value="6">6-digit PIN</option><option value="4">4-digit PIN</option><option value="password">Password (12–64 characters)</option></select>
  <label for="pin">New PIN or password</label><input id="pin" type="password" inputmode="numeric" maxlength="6" autocomplete="new-password"/>
  <label for="pin2">Confirm PIN or password</label><input id="pin2" type="password" inputmode="numeric" maxlength="6" autocomplete="new-password"/>
  <button type="button" id="go">Save sign-in details</button>
  <p class="err" id="err" role="status"></p>
</div>
<script>
const mode = document.getElementById('mode');
const fields = ['pin','pin2'].map(id => document.getElementById(id));
mode.onchange = () => {{
  for (const field of fields) {{
    field.value = '';
    field.inputMode = mode.value === 'password' ? 'text' : 'numeric';
    field.maxLength = mode.value === 'password' ? 64 : Number(mode.value);
  }}
}};
document.getElementById('go').onclick = async function(){{
  var err = document.getElementById('err'); err.textContent = '';
  var a = fields[0].value, b = fields[1].value;
  if (mode.value === 'password' && !(a.length >= 12 && a.length <= 64 && /\\p{{L}}/u.test(a) && /\\p{{Nd}}/u.test(a))) {{
    err.textContent = 'Use 12–64 characters with letters and numbers.'; return;
  }}
  if (mode.value !== 'password' && (!/^[0-9]+$/.test(a) || a.length !== Number(mode.value))) {{
    err.textContent = 'Enter exactly ' + mode.value + ' digits.'; return;
  }}
  if (a !== b) {{ err.textContent = 'The entries do not match.'; return; }}
  this.disabled = true;
  try {{
    var res = await fetch({json.dumps(endpoint)}, {{
      method:'POST', headers:{{'Content-Type':'application/json'}},
      body: JSON.stringify({{ token: {json.dumps(token or "")}, pin: a }})
    }});
    var j = await res.json();
    if (!res.ok) {{ err.textContent = j.detail || j.message || 'Could not save'; return; }}
    err.style.color = '#0a5a48';
    err.textContent = {json.dumps(activate)} ? 'Account activated. Log in with your email and chosen credential.' : j.notificationSent ? 'PIN saved. Confirmation email sent.' : 'PIN saved. Confirmation email was not sent.';
    setTimeout(function(){{ location.replace({json.dumps('/?install=1' if activate else '/')}); }}, 1200);
  }} catch (e) {{ err.textContent = e.message || 'Network error'; }}
  finally {{ this.disabled = false; }}
}};
</script>
</body></html>""",
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


class CompanyQuotesBulkBody(BaseModel):
    gstNo: str | None = None
    filter: str = "unused"
    pin: str | None = None
    confirm: str | None = None


@app.get("/api/company/quotes")
def api_company_quotes(
    request: Request,
    gst: str | None = None,
    filter: str | None = Query("all"),
) -> dict[str, Any]:
    """List quotes/projects for the logged-in company GST (unused / duplicates / drafts)."""
    from WEOS.factory.company_quotes import list_company_quotes
    from WEOS.factory.company_workspace import require_company_gst

    g = require_company_gst(request, gst)
    try:
        return list_company_quotes(g, filter_key=filter)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/company/quotes/{project_id}")
def api_company_delete_quote(
    project_id: str,
    request: Request,
    gst: str | None = None,
    hard: bool = Query(True),
    pin: str | None = None,
    confirm: str | None = None,
) -> dict[str, Any]:
    """Delete a quote/project from Postgres, scoped to the logged-in company GST. PIN required."""
    from WEOS.factory.company_quotes import delete_company_quote, require_delete_confirm
    from WEOS.factory.company_workspace import require_company_gst

    g = require_company_gst(request, gst)
    try:
        require_delete_confirm(project_id, company_gst=g, pin=pin, confirm=confirm)
        return delete_company_quote(project_id, company_gst=g, hard=hard)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/company/quotes/{project_id}/delete")
def api_company_delete_quote_post(project_id: str, body: QuoteDeleteBody, request: Request) -> dict[str, Any]:
    return api_company_delete_quote(
        project_id,
        request,
        gst=body.gstNo,
        hard=body.hard,
        pin=body.pin,
        confirm=body.confirm,
    )


@app.get("/api/company/quotes/cleanup-preview")
def api_cleanup_preview(offset: int = Query(0, ge=0, le=20000)) -> dict[str, Any]:
    from WEOS.factory.owner_cleanup_preview import workspace_review
    from WEOS.factory.platform_usage import owner_gst
    from WEOS.factory.tenant_catalogue import vendor_gst

    g = vendor_gst.get()
    if not g or g != owner_gst():
        raise HTTPException(status_code=404, detail="Not found")
    return workspace_review(g, owner_gst(), offset=offset)


@app.post("/api/company/quotes/bulk-delete")
def api_company_bulk_delete_quotes(body: CompanyQuotesBulkBody, request: Request) -> dict[str, Any]:
    """Bulk-delete unused / old-draft / duplicate extras for this GST only. PIN required."""
    from WEOS.factory.company_quotes import bulk_delete_unused, require_bulk_delete_confirm
    from WEOS.factory.company_workspace import require_company_gst

    g = require_company_gst(request, body.gstNo)
    from WEOS.factory.platform_usage import owner_gst
    if g == owner_gst():
        raise HTTPException(status_code=409, detail="Bulk deletion is paused. Review empty drafts first; zero balance is not proof.")
    fk = (body.filter or "unused").strip().lower()
    if fk in ("all", "*", ""):
        raise HTTPException(status_code=400, detail="Bulk delete requires filter=unused, old_draft, or duplicate.")
    try:
        require_bulk_delete_confirm(company_gst=g, pin=body.pin, confirm=body.confirm)
        return bulk_delete_unused(g, filter_key=fk)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/projects/{project_id}/share-token")
def api_ensure_share_token(project_id: str) -> dict[str, Any]:
    """Mint or return the durable public scan token for a project."""
    from WEOS.factory.quote_share import ensure_project_share_token

    try:
        doc = load_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if doc.get("offlineUnissued"):
        raise HTTPException(409, detail="Add a real bill-to and use Save Quote before sharing.")
    token = ensure_project_share_token(doc, persist=True)
    return {
        "ok": True,
        "projectId": project_id,
        "shareToken": token,
        "scanPath": f"/q/{token}",
        "scanAltPath": f"/scan/{token}",
    }


@app.get("/api/company/workspace")
def api_company_workspace(
    request: Request,
    gst: str | None = None,
    session: str | None = None,
) -> dict[str, Any]:
    """Return the open (or specified) company workspace hub payload."""
    from WEOS.factory.company_store import load_company_by_gst, public_company_profile
    from WEOS.factory.company_workspace import TOTALS_RULE, build_workspace_summary, require_company_gst

    g = require_company_gst(request, gst)
    company = load_company_by_gst(g) or {}
    summary = build_workspace_summary(g)
    return {
        "ok": True,
        "gstNo": g,
        "company": public_company_profile(company),
        "totalsRule": TOTALS_RULE,
        **summary,
    }


@app.post("/api/company/logo")
async def api_upload_company_logo(file: UploadFile = File(...)) -> dict[str, Any]:
    from WEOS.factory.company_store import save_logo

    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty logo upload")
    return save_logo(raw, filename=file.filename, content_type=file.content_type)


@app.get("/api/company/logo")
def api_get_company_logo() -> Response:
    from WEOS.factory.company_store import logo_file

    lf = logo_file()
    if not lf:
        raise HTTPException(status_code=404, detail="No company logo uploaded")
    mime = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".svg": "image/svg+xml",
        ".gif": "image/gif",
    }.get(lf.suffix.lower(), "application/octet-stream")
    return Response(content=lf.read_bytes(), media_type=mime)


def _media_response(owner: str, kind: str, customer: str | None = None) -> Response:
    from WEOS.factory.media_assets import media_bytes

    raw, mime = media_bytes(owner, kind, customer)  # type: ignore[arg-type]
    if not raw:
        raise HTTPException(status_code=404, detail=f"No {kind} uploaded")
    return Response(content=raw, media_type=mime or "application/octet-stream")


@app.post("/api/company/stamp")
async def api_upload_company_stamp(request: Request, file: UploadFile = File(...)) -> dict[str, Any]:
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.media_assets import MAX_STAMP_BYTES, save_company_stamp

    require_company_gst(request)
    raw = await file.read(MAX_STAMP_BYTES + 1)
    try:
        save_company_stamp(raw)
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(503, detail=str(exc)) from exc
    return {"ok": True, "kind": "stamp"}


@app.get("/api/company/stamp")
def api_get_company_stamp(request: Request) -> Response:
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.media_assets import company_stamp_data

    gst = require_company_gst(request)
    raw = company_stamp_data(gst)
    if not raw:
        raise HTTPException(404, detail="No company stamp uploaded")
    return Response(raw, media_type="image/png", headers={"Cache-Control":"private, no-store",
                                                         "X-Content-Type-Options":"nosniff"})


@app.delete("/api/company/stamp")
def api_delete_company_stamp(request: Request) -> dict[str, Any]:
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.media_assets import save_company_stamp

    require_company_gst(request)
    try:
        save_company_stamp(None)
    except RuntimeError as exc:
        raise HTTPException(503, detail="Could not remove the company stamp. Try again.") from exc
    return {"ok": True}


@app.post("/api/company/signature")
async def api_upload_company_signature(file: UploadFile = File(...)) -> dict[str, Any]:
    from WEOS.factory.media_assets import save_media

    raw = await file.read()
    try:
        return save_media(raw, owner="company", kind="signature", filename=file.filename, content_type=file.content_type)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/company/signature")
def api_get_company_signature() -> Response:
    return _media_response("company", "signature")


# ── Customer profiles + accounts ─────────────────────────────────────────────

@app.get("/api/customers")
def api_list_customers(
    request: Request,
    q: str | None = None,
    gst: str | None = None,
    fy: str | None = None,
    limit: int = 80,
    offset: int = 0,
) -> dict[str, Any]:
    """Company hub customers with projects / advances / balance (not dashes)."""
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.customer_store import find_customers

    g = require_company_gst(request, gst)
    if (q or "").strip():
        merged = find_customers(q or "", company_gst=g or None)
        from WEOS.factory.company_index import hub_customer_rows

        enriched = hub_customer_rows(g, q=q, fy=fy or "all", limit=80, offset=0)
        by_name = {str(c.get("name") or "").strip().lower(): c for c in (enriched.get("items") or [])}
        out = []
        for c in merged[:80]:
            name = str(c.get("name") or "").strip()
            hit = by_name.get(name.lower()) or {}
            out.append({**c, **{k: hit[k] for k in (
                "projectCount", "quoteVersionCount", "totalTaxable", "totalGst", "totalGrand",
                "totalAdvances", "balance", "balanceWithGst", "ledgerUrl", "ledgerPdfUrl", "quoteRatePendingCount",
            ) if k in hit}})
        return {"customers": out, "count": len(out), "query": q, "hasMore": len(merged) > 80}
    from WEOS.factory.company_index import hub_customer_rows

    packed = hub_customer_rows(g, q=None, fy=fy or "current", limit=limit or 80, offset=offset or 0)
    return {
        "customers": packed.get("items") or [],
        "count": packed.get("total") or 0,
        "fy": packed.get("fy"),
        "hasMore": bool(packed.get("hasMore")),
        "lazy": True,
    }


@app.get("/api/customers/{customer}/profile")
def api_get_customer_profile(customer: str, request: Request, gst: str | None = None) -> dict[str, Any]:
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.customer_store import load_customer_profile

    g = require_company_gst(request, gst)
    return load_customer_profile(customer, company_gst=g)


@app.put("/api/customers/{customer}/profile")
@app.post("/api/customers/{customer}/profile")
def api_save_customer_profile(
    customer: str,
    body: CustomerProfileBody,
    request: Request,
    gst: str | None = None,
) -> dict[str, Any]:
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.customer_store import save_customer_profile

    g = require_company_gst(request, gst)
    payload = body.model_dump(exclude_none=True)
    payload["companyGst"] = g
    try:
        return save_customer_profile(customer, payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/customers/{customer}/quotes")
def api_customer_quotes(customer: str, request: Request, gst: str | None = None) -> dict[str, Any]:
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.customer_store import customer_quotes

    g = require_company_gst(request, gst)
    return customer_quotes(customer, company_gst=g)


@app.get("/api/customers/{customer}/ledger")
def api_customer_ledger(customer: str, request: Request, gst: str | None = None) -> dict[str, Any]:
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.ledger_store import build_ledger

    g = require_company_gst(request, gst)
    try:
        return build_ledger(customer, company_gst=g, include_order_accounts=True)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/customers/{customer}/advances")
def api_add_customer_advance(customer: str, body: AdvanceBody, request: Request, background_tasks: BackgroundTasks, gst: str | None = None) -> dict[str, Any]:
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.ledger_store import add_advance

    g = require_company_gst(request, gst)
    payload = body.model_dump(exclude_none=True)
    payload["companyGst"] = g
    payload["customerName"] = customer
    pid = str(payload.get("projectId") or "").strip()
    qid = str(payload.get("quoteId") or "").strip()
    if pid:
        _require_owned_project(pid, request)
    linked = None
    if pid and qid:
        try:
            from WEOS.factory.project_store import _belongs_to_company, load_project

            linked = load_project(pid)
            if not _belongs_to_company(linked, g, include_unscoped=False):
                raise HTTPException(status_code=403, detail="Selected project belongs to another company workspace")
            want_q = re.sub(r"\s+", "", qid).upper()
            live_q = re.sub(r"\s+", "", str(linked.get("quotationId") or linked.get("quoteNumber") or "").strip()).upper()
            live_pid = re.sub(r"\s+", "", str(linked.get("projectId") or "").strip()).upper()
            if want_q not in {live_q, live_pid}:
                raise HTTPException(status_code=400, detail="Selected quote is not on this project")
            cust_slug = re.sub(r"[^a-zA-Z0-9]+", "_", str(customer or "").strip().lower()).strip("_")
            linked_slug = re.sub(r"[^a-zA-Z0-9]+", "_", str(linked.get("customer") or "").strip().lower()).strip("_")
            cust_digits = re.sub(r"\D", "", str(customer or ""))
            linked_digits = re.sub(r"\D", "", str(linked.get("customerMobile") or ""))
            if linked_slug and cust_slug and linked_slug != cust_slug:
                phone_match = (
                    bool(cust_digits and linked_digits)
                    and (cust_digits in linked_digits or linked_digits in cust_digits)
                )
                if not phone_match:
                    raise HTTPException(status_code=400, detail="Selected project belongs to a different customer")
            payload["quoteId"] = linked.get("quotationId") or qid
            payload["quoteVersion"] = linked.get("version") or payload.get("quoteVersion")
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
    try:
        created = add_advance(customer, payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    pid = str(created.get("projectId") or payload.get("projectId") or "").strip()
    entry_type = str(created.get("entryType") or payload.get("entryType") or "advance").strip().lower()
    # Ledger "Mark quote approved" sends false to record money without approving.
    # Older clients omit the flag and still approve when an advance is posted.
    want_approve = payload.get("approveQuote")
    if want_approve is None:
        want_approve = True
    if pid and want_approve and entry_type not in ("refund", "reversal", "return"):
        try:
            from WEOS.factory.ledger_store import CONFIRMED_STATUSES
            from WEOS.factory.project_store import load_project, set_project_status

            doc = load_project(pid)
            st = str(doc.get("status") or "").strip().lower()
            qver = created.get("quoteVersion") if created.get("quoteVersion") is not None else payload.get("quoteVersion")
            note = None
            try:
                if qver is not None and str(qver).strip() != "":
                    note = f"Approved with advance on version v{int(qver)}"
            except (TypeError, ValueError):
                qver = None
            if st in {"rejected", "cancelled", "canceled"}:
                created["projectStatus"] = st
            elif st not in CONFIRMED_STATUSES:
                set_project_status(
                    pid,
                    "approved",
                    source="ledger",
                    by_name="Ledger",
                    note=note,
                    approved_version=int(qver) if str(qver or "").strip().isdigit() else None,
                )
                created["projectStatus"] = "approved"
                if qver is not None:
                    created["approvedVersion"] = qver
            else:
                created["projectStatus"] = st or "approved"
        except Exception:
            _log.debug("advance approve-status stamp skipped for %s", pid, exc_info=True)
    if linked and float(created.get("amount") or 0) > 0 and str(created.get("quoteId") or "") == str(linked.get("quotationId") or ""):
        _queue_order_alert(background_tasks, linked, "payment", created.get("id"))
    return created


@app.delete("/api/customers/{customer}/advances/{advance_id}")
def api_delete_customer_advance(customer: str, advance_id: int, request: Request) -> dict[str, Any]:
    from WEOS.factory.company_workspace import require_company_gst

    gst = require_company_gst(request)
    from WEOS.factory.ledger_store import delete_advance

    try:
        _find_advance(customer, advance_id, gst)
        return delete_advance(customer, advance_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/projects/{project_id}/master-advances")
def api_master_advance(project_id: str, body: AdvanceBody, request: Request, background_tasks: BackgroundTasks, gst: str | None = Query(None)) -> dict[str, Any]:
    """Record an advance against one quote on this Master Ledger job only."""
    from WEOS.factory.company_workspace import require_company_gst

    gst = require_company_gst(request, gst)
    from WEOS.factory.ledger_store import add_advance
    from WEOS.factory.master_ledger import build_master_ledger

    qid = str(body.quoteId or "").strip()
    from WEOS.factory.ledger_store import is_any_quote_id

    try:
        wrap = build_master_ledger(project_id=project_id, company_gst=gst)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    led = wrap.get("ledger") or {}
    quotes = led.get("quotes") or []
    any_quote = is_any_quote_id(qid)
    if not qid:
        raise HTTPException(status_code=400, detail="Select which quote this advance is against, or Any")
    row = None if any_quote else next((q for q in quotes if str(q.get("id")) == qid), None)
    if not any_quote and row is None:
        raise HTTPException(status_code=400, detail="Quote is not on this project")
    customer = (led.get("customer") or body.customerName or "").strip()
    if not customer:
        raise HTTPException(status_code=400, detail="Customer name required")
    payload = body.model_dump(exclude_none=True)
    if row and (str(row.get("projectId") or "") != project_id or row.get("kind") == "version"):
        raise HTTPException(status_code=400, detail="Select the current saved quote on this project.")
    payload["projectId"] = project_id
    payload["companyGst"] = gst
    # The two order-account views use the exact saved quote number. Store
    # the same identity when an advance is made from the Master Ledger.
    selected_no = str((row or {}).get("quotationId") or "").strip()
    if row and row.get("kind") == "weos" and not selected_no:
        raise HTTPException(status_code=400, detail="Save the quote before recording a quote-specific advance.")
    payload["quoteId"] = "any" if any_quote else selected_no if (row or {}).get("kind") == "weos" else qid
    payload["customerName"] = customer
    payload["allowUnscoped"] = True
    try:
        created = add_advance(customer, payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if row and row.get("kind") == "weos" and float(created.get("amount") or 0) > 0:
        _, doc = _require_owned_project(project_id, request, gst)
        if selected_no == str(doc.get("quotationId") or doc.get("quoteNumber") or ""):
            _queue_order_alert(background_tasks, doc, "payment", created.get("id"))
    created["ledger"] = build_master_ledger(project_id=project_id, company_gst=gst).get("ledger")
    return created


def _customer_ledger_document(customer, gst, project_id=None, quote_id=None):
    from WEOS.factory.ledger_store import build_ledger, scope_ledger

    ledger = build_ledger(customer, company_gst=gst, include_order_accounts=True)
    if project_id or quote_id:
        if not project_id:
            raise HTTPException(400,detail="Select the project before choosing a quote.")
        ledger = scope_ledger(ledger,project_id=project_id,quote_id=quote_id,strict_quote=True)
        if not ledger["projects"]:
            raise HTTPException(404,detail="The selected active quote was not found in this customer account.")
    return ledger


@app.get("/api/customers/{customer}/ledger.html")
def api_customer_ledger_html(customer: str, request: Request, gst: str | None = Query(None),
                             project_id: str | None = Query(None,alias="projectId",max_length=60),
                             quote_id: str | None = Query(None,alias="quoteId",max_length=120)) -> HTMLResponse:
    from WEOS.factory.company_store import company_branding, load_company, load_company_by_gst
    from WEOS.factory.ledger_pdf import render_ledger_html

    from WEOS.factory.company_workspace import require_company_gst

    gst = require_company_gst(request, gst)
    try:
        ledger = _customer_ledger_document(customer,gst,project_id,quote_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    co = dict((load_company_by_gst(gst) if gst else None) or load_company() or {})
    branding = company_branding(gst=gst)
    co.update({k: v for k, v in branding.items() if v})
    if branding.get("companyName") and not co.get("companyName"):
        co["companyName"] = branding["companyName"]
    return HTMLResponse(render_ledger_html(ledger, co, base_url=_public_base_url(request)),
                        headers={"Cache-Control":"private, no-store"})


@app.get("/api/customers/{customer}/ledger.pdf")
def api_customer_ledger_pdf(customer: str, request: Request, gst: str | None = Query(None),
                             project_id: str | None = Query(None,alias="projectId",max_length=60),
                             quote_id: str | None = Query(None,alias="quoteId",max_length=120)) -> Response:
    from WEOS.factory.company_workspace import require_company_gst

    gst = require_company_gst(request, gst)
    from WEOS.factory.company_store import company_branding, load_company, load_company_by_gst, logo_file
    from WEOS.factory.ledger_pdf import ledger_filename, render_ledger_pdf

    try:
        ledger = _customer_ledger_document(customer,gst,project_id,quote_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    co = dict((load_company_by_gst(gst) if gst else None) or load_company() or {})
    branding = company_branding(gst=gst)
    co.update({k: v for k, v in branding.items() if v})
    lf = logo_file()
    if lf:
        co["logoPath"] = str(lf)
    pdf = render_ledger_pdf(ledger, co)
    fname = ledger_filename(customer, ledger.get("asOf"))
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Cache-Control":"private, no-store","Content-Disposition": f'inline; filename="{fname}"'},
    )


@app.get("/api/customers/{customer}/ledger.xlsx")
def api_customer_ledger_xlsx(customer: str, request: Request, gst: str | None = Query(None),
                             project_id: str | None = Query(None,alias="projectId",max_length=60),
                             quote_id: str | None = Query(None,alias="quoteId",max_length=120)) -> Response:
    from WEOS.factory.company_workspace import require_company_gst

    gst = require_company_gst(request, gst)
    from WEOS.factory.company_store import company_branding, load_company, load_company_by_gst, logo_file
    from WEOS.factory.export_xlsx import export_ledger_xlsx, safe_xlsx_name

    try:
        ledger = _customer_ledger_document(customer,gst,project_id,quote_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    co = dict((load_company_by_gst(gst) if gst else None) or load_company() or {})
    co.update({k: v for k, v in company_branding(gst=gst).items() if v})
    lf = logo_file()
    if lf:
        co["logoPath"] = str(lf)
    raw = export_ledger_xlsx(ledger, co)
    fname = safe_xlsx_name(customer, "ledger")
    return Response(
        content=raw,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Cache-Control":"private, no-store","Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.post("/api/customers/{customer}/stamp")
async def api_upload_customer_stamp(customer: str, file: UploadFile = File(...)) -> dict[str, Any]:
    from WEOS.factory.media_assets import save_media

    raw = await file.read()
    try:
        return save_media(
            raw, owner="customer", kind="stamp", customer=customer, filename=file.filename, content_type=file.content_type
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/customers/{customer}/stamp")
def api_get_customer_stamp(customer: str) -> Response:
    return _media_response("customer", "stamp", customer)


@app.post("/api/customers/{customer}/signature")
async def api_upload_customer_signature(customer: str, file: UploadFile = File(...)) -> dict[str, Any]:
    from WEOS.factory.media_assets import save_media

    raw = await file.read()
    try:
        return save_media(
            raw,
            owner="customer",
            kind="signature",
            customer=customer,
            filename=file.filename,
            content_type=file.content_type,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/customers/{customer}/signature")
def api_get_customer_signature(customer: str) -> Response:
    return _media_response("customer", "signature", customer)


def _find_advance(customer: str, advance_id: int, gst: str) -> dict[str, Any]:
    from WEOS.factory.ledger_store import build_ledger

    for row in build_ledger(customer, company_gst=gst).get("advances", []):
        if int(row.get("id") or 0) == advance_id:
            return row
    raise FileNotFoundError(f"Advance {advance_id} not found")


def _advance_share_payload(adv: dict[str, Any], ledger: Mapping[str, Any], request: Request) -> dict[str, Any]:
    """Attach public scan token so the slip QR opens the customer account page."""
    from WEOS.factory.project_store import load_project
    from WEOS.factory.quote_share import ensure_project_share_token

    out = dict(adv or {})
    linked = out.get("linkedQuote") if isinstance(out.get("linkedQuote"), Mapping) else {}
    pid = str(out.get("projectId") or linked.get("projectId") or "").strip()
    if pid:
        try:
            doc = load_project(pid)
            tok = ensure_project_share_token(doc, persist=True)
            out["projectId"] = pid
            out["shareToken"] = tok
            out["quoteShareToken"] = tok
            out["quotationId"] = doc.get("quotationId") or out.get("quotationId")
            if not out.get("projectName"):
                out["projectName"] = doc.get("name")
        except Exception:
            _log.debug("advance slip share token skipped for %s", pid, exc_info=True)
    out["publicBaseUrl"] = _public_base_url(request)
    out["qrSuffix"] = "ledger"
    return out


@app.get("/api/customers/{customer}/advances/{advance_id}/slip.pdf")
def api_advance_slip_pdf(customer: str, advance_id: int, request: Request) -> Response:
    from WEOS.factory.company_workspace import require_company_gst

    gst = require_company_gst(request)
    from WEOS.factory.advance_slip_pdf import advance_slip_filename, render_advance_slip_pdf
    from WEOS.factory.company_store import company_branding, load_company, logo_file
    from WEOS.factory.ledger_store import build_ledger, scope_ledger

    try:
        adv = _find_advance(customer, advance_id, gst)
        ledger = build_ledger(customer, company_gst=gst, include_order_accounts=True)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    co = dict(load_company() or {})
    co.update({k: v for k, v in company_branding().items() if v})
    lf = logo_file()
    if lf:
        co["logoPath"] = str(lf)
    # Prefer linked quote display when present on advance
    for p in ledger.get("projects") or []:
        if str(p.get("projectId") or "") and str(p.get("projectId")) == str(adv.get("projectId") or ""):
            adv = {**adv, "projectName": p.get("name"), "linkedQuote": p}
            break
    adv = _advance_share_payload(adv, ledger, request)
    ledger = scope_ledger(
        ledger,
        project_id=str(adv.get("projectId") or "") or None,
        quote_id=str(adv.get("quoteId") or adv.get("quotationId") or "") or None,
    )
    pid=str(adv.get("projectId") or "")
    if pid and adv.get("quoteId"):
        try:
            _,doc=_require_owned_project(pid,request)
            if str(doc.get("quotationId") or "")==str(adv["quoteId"]):
                account=_project_order_account(doc,strict_quote=True)
                if account["approved"] and account["total"]>0:
                    ledger["totals"].update(value=account["total"],billed=account["total"],
                        advances=account["paid"],totalAdvances=account["paid"],balance=account["balance"])
        except HTTPException:
            # Older linked records may no longer have a current project.
            pass
    pdf = render_advance_slip_pdf(adv, company=co, ledger=ledger, customer=customer, stamp_gst=gst)
    fname = advance_slip_filename(customer, adv)
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{fname}"', "Cache-Control":"private, no-store"},
    )


def _linked_receipt_document(customer, advance_id, request):
    from WEOS.factory.company_workspace import require_company_gst
    gst=require_company_gst(request)
    try:
        adv=_find_advance(customer,advance_id,gst)
    except FileNotFoundError as exc:
        raise HTTPException(404,"Payment receipt not found.") from exc
    pid=str(adv.get("projectId") or "")
    if not pid or float(adv.get("amount") or 0)<=0 or str(adv.get("entryType") or "")=="refund":
        raise HTTPException(409,"Only a recorded positive payment linked to a quote can be emailed here.")
    _,doc=_require_owned_project(pid,request)
    qid=str(doc.get("quotationId") or doc.get("quoteNumber") or "")
    if qid != str(adv.get("recordedQuoteId") or adv.get("quoteId") or ""):
        raise HTTPException(409,"Receipt quote linkage requires review before emailing.")
    account=_project_order_account(doc,strict_quote=True)
    payments=account.get("payments") or []
    last=max(payments,key=lambda p:(str(p.get("date") or p.get("paidAt") or ""),int(p.get("id") or 0)),default={})
    final=bool(account["approved"] and account["total"]>0 and abs(account["balance"])<.005
               and str(last.get("id"))==str(advance_id))
    return gst,doc,adv,{"receipt_id":advance_id,"amount":float(adv["amount"]),"final":final}


@app.get("/api/customers/{customer}/advances/{advance_id}/slip-email")
def api_receipt_email_preview(customer: str,advance_id: int,request: Request):
    gst,doc,adv,receipt=_linked_receipt_document(customer,advance_id,request)
    return _document_draft(gst,doc,party=True,receipt=receipt)


@app.post("/api/customers/{customer}/advances/{advance_id}/slip-email")
def api_receipt_email(customer: str,advance_id: int,body: ReceiptMailBody,request: Request):
    from WEOS.factory.company_workspace import require_company_gst
    from WEOS.factory.document_mail import copy_enabled,send_once
    scope=require_company_gst(request)
    auto=body.deliveryMode=="auto"
    if auto and not copy_enabled(scope):
        return {"sent":False,"disabled":True}
    gst,doc,adv,receipt=_linked_receipt_document(customer,advance_id,request)
    message=_document_draft(gst,doc,party=body.deliveryMode=="party",receipt=receipt)
    if body.deliveryMode=="party" and body.reviewedRevision!=message.get("revision"):
        raise HTTPException(409,"Saved document or draft changed. Review it again before sending.")
    if not auto and body.confirmationEmail.strip().casefold()!=message["recipient"].casefold():
        raise HTTPException(409,"The email changed. Review the recipient before sending.")
    _limit_pin_attempts(request,"email-receipt",scope,limit=12,message="Too many receipt emails. Wait five minutes.")
    pdf=api_advance_slip_pdf(customer,advance_id,request)
    return send_once(scope,["receipt",advance_id,doc.get("projectId")],message,_document_email_attachment(pdf))


@app.get("/api/customers/{customer}/advances/{advance_id}/slip.xlsx")
def api_advance_slip_xlsx(customer: str, advance_id: int, request: Request) -> Response:
    from WEOS.factory.company_workspace import require_company_gst

    gst = require_company_gst(request)
    from WEOS.factory.company_store import company_branding, load_company, logo_file
    from WEOS.factory.export_xlsx import export_advance_xlsx, safe_xlsx_name
    from WEOS.factory.ledger_store import build_ledger, scope_ledger

    try:
        adv = _find_advance(customer, advance_id, gst)
        ledger = build_ledger(customer, company_gst=gst, include_order_accounts=True)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    co = dict(load_company() or {})
    co.update({k: v for k, v in company_branding().items() if v})
    lf = logo_file()
    if lf:
        co["logoPath"] = str(lf)
    for p in ledger.get("projects") or []:
        if str(p.get("projectId") or "") and str(p.get("projectId")) == str(adv.get("projectId") or ""):
            adv = {**adv, "projectName": p.get("name"), "linkedQuote": p}
            break
    ledger = scope_ledger(
        ledger,
        project_id=str(adv.get("projectId") or "") or None,
        quote_id=str(adv.get("quoteId") or adv.get("quotationId") or "") or None,
    )
    from WEOS.factory.media_assets import company_stamp_data

    raw = export_advance_xlsx(adv, company=co, ledger=ledger, customer=customer,
                             company_stamp=company_stamp_data(gst))
    fname = safe_xlsx_name(customer, "advance", str(advance_id))
    return Response(
        content=raw,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


def _customer_xlsx_response(
    project_id: str,
    *,
    brand: str | None = None,
    overlay: dict[str, Any] | None = None,
    embed_drawings: str = "thumb",
) -> Response:
    from WEOS.factory.export_xlsx import export_quote_xlsx, prepare_customer_export_payload
    from WEOS.factory.export_names import export_disposition, export_stem
    from WEOS.factory.project_store import load_project

    try:
        doc = load_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if overlay:
        if overlay.get("lines") is not None:
            overlay_lines = _coerce_cart_lines(
                overlay["lines"], existing=doc.get("lines"), keep_preview_svg=True
            )
            if overlay_lines:
                doc["lines"] = overlay_lines
        for _fld in (
            "customer",
            "name",
            "customerMobile",
            "customerAddress",
            "customerEmail",
            "customerGst",
            "description",
            "terms",
            "quotationId",
            "companyGst",
        ):
            if overlay.get(_fld) is not None:
                doc[_fld] = overlay[_fld]
        if overlay.get("persist") and overlay.get("lines") is not None:
            try:
                from WEOS.factory.project_store import save_project

                save_project(doc, action="xlsx-flush")
            except Exception:
                _log.exception("xlsx-flush save failed for %s", project_id)
    payload, co = prepare_customer_export_payload(doc)
    try:
        from WEOS.factory.company_store import company_branding

        gst = str(doc.get("companyGst") or "").strip()
        co_brand = str((company_branding(gst=gst or None) or {}).get("pdfBrand") or "").strip()
        if co_brand:
            payload["brand"] = co_brand
        elif brand and not payload.get("brand"):
            payload["brand"] = brand
    except Exception:
        if brand and not payload.get("brand"):
            payload["brand"] = brand
    ledger = None
    cust = str(doc.get("customer") or payload.get("customer") or "").strip()
    if cust and cust != "—":
        try:
            from WEOS.factory.ledger_store import build_ledger

            ledger = build_ledger(cust, company_gst=str(doc.get("companyGst") or "") or None)
        except Exception:
            ledger = None
    raw = export_quote_xlsx(payload, co, ledger=ledger, embed_drawings=embed_drawings)
    fname = export_stem("customer", customer=cust if cust != "—" else None,
                        number=payload.get("quotationId") or project_id, fallback=doc.get("name") or project_id) + ".xlsx"
    return Response(
        content=raw,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": export_disposition("attachment", fname)},
    )


@app.get("/api/projects/{project_id}/customer.xlsx")
def api_customer_quote_xlsx(
    project_id: str,
    brand: str | None = Query(None),
    drawings: str | None = Query(None),
) -> Response:
    """Excel export mirroring the customer quote PDF (A4 + formulas, no factory BOM)."""
    return _customer_xlsx_response(project_id, brand=brand, embed_drawings=drawings or "thumb")


@app.post("/api/projects/{project_id}/customer.xlsx")
def api_customer_quote_xlsx_post(
    project_id: str,
    body: PdfExportBody | None = None,
    brand: str | None = Query(None),
    drawings: str | None = Query(None),
) -> Response:
    """Live-cart Excel — same overlay as Quote PDF, thumbnail drawings (not full-res PNG)."""
    overlay = (body.model_dump() if body is not None else {}) or {}
    embed = drawings or overlay.get("embedDrawings") or overlay.get("drawings") or "thumb"
    return _customer_xlsx_response(
        project_id,
        brand=brand or overlay.get("brand"),
        overlay=overlay,
        embed_drawings=str(embed or "thumb"),
    )


@app.get("/api/sections")
def api_list_sections() -> dict[str, Any]:
    from WEOS.factory.section_catalogue import ensure_catalogue_imported, list_series
    from WEOS.factory.fixed_glazing_catalogue import fixed_glazing_profiles

    ensure_catalogue_imported()
    return {"series": list_series(), "fixedGlazingProfiles": fixed_glazing_profiles()}


@app.get("/api/sections/{series_id}")
def api_get_section_series(series_id: str) -> dict[str, Any]:
    from WEOS.factory.section_catalogue import get_series

    try:
        result = get_series(series_id)
        from WEOS.factory.tenant_catalogue import vendor_gst
        if not vendor_gst.get():
            from WEOS.api.workspace_boundary import scalar_metadata
            return scalar_metadata(result, ("id", "title", "displayName", "productId", "engineProductId"))
        return result
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/sections/import")
async def api_import_sections(file: UploadFile | None = File(None)) -> dict[str, Any]:
    """Import DETA windows Excel into series-wise section library JSON."""
    from WEOS.factory.section_catalogue import find_excel_path, parse_excel
    from WEOS.factory.tenant_catalogue import write
    import tempfile
    from pathlib import Path

    if file is None:
        raise HTTPException(status_code=400, detail="Upload the workbook for your workspace.")
    raw = await file.read()
    suffix = Path(file.filename or "sections.xlsx").suffix or ".xlsx"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(raw)
        tmp_path = tmp.name
    try:
        imported = parse_excel(find_excel_path(tmp_path))
        for series in imported.get("series", []):
            write("sections", series["id"], series)
        return {"ok": True, **imported}
    finally:
        Path(tmp_path).unlink(missing_ok=True)


@app.post("/api/profiles/import-hardware")
async def api_import_profile_hardware(file: UploadFile | None = File(None)) -> dict[str, Any]:
    """Import ``profile and hardwares weos.xlsx`` → series + hardware library + brands.

    Rates load as editable defaults (Series Setup / Hardware Library). Brand
    defaults: Indian→HIVIC, Imported→CMECH, ETTE→ETTE. Superseded dummy sliding
    stubs are hidden (not deleted).
    """
    from WEOS.factory.profile_hardware_import import import_workspace_profiles
    import tempfile
    from pathlib import Path

    if file is None:
        raise HTTPException(status_code=400, detail="Upload the workbook for your workspace.")
    raw = await file.read()
    suffix = Path(file.filename or "profiles.xlsx").suffix or ".xlsx"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(raw)
        tmp_path = tmp.name
    try:
        return import_workspace_profiles(tmp_path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        Path(tmp_path).unlink(missing_ok=True)


@app.get("/api/profiles/catalogue")
def api_profiles_catalogue() -> dict[str, Any]:
    """Editable profiles catalogue index (series + section rates / dims / powder)."""
    from WEOS.factory.series_consolidation import build_profiles_catalogue, consolidate_series
    from WEOS.factory.section_catalogue import sections_dir
    import json as _json

    from WEOS.factory.tenant_catalogue import vendor_gst

    if vendor_gst.get():
        return build_profiles_catalogue(persist=False)
    path = sections_dir() / "profiles_catalogue.json"
    if not path.is_file():
        consolidate_series(persist=False)
    if path.is_file():
        try:
            return _json.loads(path.read_text(encoding="utf-8-sig"))
        except Exception:
            pass
    return build_profiles_catalogue()


@app.post("/api/profiles/consolidate")
def api_profiles_consolidate() -> dict[str, Any]:
    """Soft-hide orphan/duplicate series and rebuild the profiles catalogue index."""
    from WEOS.factory.series_consolidation import consolidate_series

    return consolidate_series(persist=True)


@app.put("/api/sections/{series_id}")
async def api_put_section_series(series_id: str, request: Request) -> dict[str, Any]:
    """Save an edit to this vendor's section catalogue."""
    from WEOS.factory.section_catalogue import get_series
    from WEOS.factory.tenant_catalogue import write

    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="JSON object required")
    try:
        existing = get_series(series_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    updated = dict(existing)
    for key in (
        "title",
        "displayName",
        "family",
        "sections",
        "designOptions",
        "productId",
        "engineProductId",
    ):
        if key in body:
            updated[key] = body[key]
    updated["id"] = series_id
    updated["productId"] = series_id
    write("sections", series_id, updated)
    return {"ok": True, "series": updated, "persisted": True}


@app.get("/api/quote/copy-suggestions")
def api_quote_copy_suggestions(
    request: Request,
    product: str | None = None,
    gst: str | None = None,
) -> dict[str, Any]:
    """Standard terms + product description chips. Suggestions only — never auto-applied."""
    from WEOS.factory.quote_copy import quote_copy_suggestions

    from WEOS.factory.company_workspace import require_company_gst

    try:
        g = require_company_gst(request, gst)
    except HTTPException:
        return quote_copy_suggestions(product_id=product, include_workspace=False)
    return quote_copy_suggestions(product_id=product, gst=g)


# ── Material weight calculator ────────────────────────────────────────────────

@app.post("/api/engineering/weight")
def api_engineering_weight(body: MaterialWeightBody) -> dict[str, Any]:
    """Compute formula weight with the Universal Weight Engine when params fit."""
    from WEOS.learning.material_formulas import compute_weight

    # Prefer universal engine when caller sends structured dims (weightSource required)
    params = body.params or {}
    if any(
        k in params
        for k in (
            "widthMm",
            "heightMm",
            "thicknessMm",
            "lengthMm",
            "weightPerMeterKg",
            "weightPerMeter",
            "crossSectionAreaMm2",
            "useUniversalEngine",
        )
    ) and params.get("useFormulaEngine") is not True:
        try:
            from WEOS.factory.weight_engine import calculate_material_weight

            dims = {k: v for k, v in params.items() if k not in ("qty", "quantity", "wastePercent", "useUniversalEngine")}
            if "weightPerMeterKg" in dims and "weightPerMeter" not in dims:
                dims["weightPerMeter"] = dims["weightPerMeterKg"]
            qty = float(params.get("qty") or params.get("quantity") or 1)
            dens = params.get("densityKgPerM3")
            waste = params.get("wasteFactor")
            if waste is None and params.get("wastePercent") is not None:
                try:
                    waste = 1.0 + float(params["wastePercent"]) / 100.0
                except (TypeError, ValueError):
                    waste = None
            uni = calculate_material_weight(
                body.material,
                dimensions=dims,
                quantity=qty,
                density=float(dens) if dens is not None else None,
                weight_per_meter=float(params["weightPerMeterKg"])
                if params.get("weightPerMeterKg") is not None
                else None,
                waste_factor=waste,
            )
            # Keep legacy shape for existing UI
            return {
                **uni,
                "ok": bool(uni.get("ok")),
                "weightKg": uni.get("totalWeight"),
                "message": uni.get("formula")
                or (
                    f"{uni.get('sourceLabel')}: {uni.get('totalWeight')} kg"
                    if uni.get("ok")
                    else (uni.get("missingHints") or ["missing data"])[0]
                ),
                "engine": "universal_weight_engine",
            }
        except Exception:
            pass

    try:
        return compute_weight(body.material, params=body.params, formula_key=body.formulaKey, include_memory=False)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class UniversalWeightBody(BaseModel):
    material: str
    dimensions: dict[str, Any] = Field(default_factory=dict)
    quantity: float = 1.0
    density: float | None = None
    unit: str | None = None
    catalogueWeight: float | None = None
    weightPerUnit: float | None = None
    weightPerMeter: float | None = None
    weightSource: str | None = None
    wasteFactor: float | None = None
    learnedWeight: float | None = None
    learnedApproved: bool = False


@app.post("/api/weight/calculate")
def api_weight_calculate(body: UniversalWeightBody) -> dict[str, Any]:
    from WEOS.factory.weight_engine import calculate_material_weight

    return calculate_material_weight(
        body.material,
        dimensions=body.dimensions,
        quantity=body.quantity,
        density=body.density,
        unit=body.unit,
        catalogue_weight=body.catalogueWeight,
        weight_per_unit=body.weightPerUnit,
        weight_per_meter=body.weightPerMeter,
        weight_source=body.weightSource,
        waste_factor=body.wasteFactor,
        learned_weight=body.learnedWeight,
        learned_approved=body.learnedApproved,
    )


@app.post("/api/weight/analyze")
def api_weight_analyze(body: dict[str, Any]) -> dict[str, Any]:
    from WEOS.factory.weight_engine import analyze_missing_weights, sum_product_weights

    items = body.get("items") or body.get("bom") or []
    return {
        "missing": analyze_missing_weights(items),
        "product": sum_product_weights(items, critical_unknown_blocks_total=bool(body.get("blockOnCritical", True))),
    }


# ── PDF Template Designer (handlers) ─────────────────────────────────────────

@app.get("/api/templates/{template_id}")
def api_get_template(template_id: str) -> dict[str, Any]:
    try:
        return load_template(template_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/templates")
def api_create_template(body: TemplateBody) -> dict[str, Any]:
    return create_template(body.model_dump(exclude_none=True))


@app.put("/api/templates/{template_id}")
def api_save_template(template_id: str, body: TemplateBody) -> dict[str, Any]:
    data = body.model_dump(exclude_none=True)
    data["id"] = template_id
    return save_template(template_id, data)


@app.delete("/api/templates/{template_id}")
def api_delete_template(template_id: str) -> dict[str, Any]:
    return delete_template(template_id)


@app.post("/api/templates/preview-pdf")
def api_template_preview_pdf(body: TemplatePreviewRequest) -> Response:
    """Render a preview PDF from a template id or inline template JSON."""
    from WEOS.factory.template_pdf import render_template_pdf
    from WEOS.factory.template_store import save_template as _save

    sample = {
        "projectId": body.projectId or "PRJ-PREVIEW",
        "quotationId": "Q-PREVIEW",
        "customer": "Sample Customer",
        "name": "Template Preview",
        "brand": body.brand,
        "lines": [
            {
                "displayName": "29mm Sliding Window",
                "width": 1440,
                "height": 1800,
                "qty": 2,
                "options": {"glass": "8mm_toughened", "colour": "white", "handle": "premium"},
                "price": {"total": 28500},
                "glass": [{"qty": 2, "width": 650, "height": 1700, "thicknessMm": 8}],
                "cutList": [{"profile": "outer_frame", "length_mm": 1440, "quantity": 2}],
            }
        ],
        "price": {"total": 57000, "categoryTotals": {"Windows": 57000}},
        "combined": {
            "grandTotal": 57000,
            "hardwareRolled": [{"name": "Handle", "qty": 4}, {"name": "Wheel", "qty": 8}],
            "categoryTotals": {"Windows": 57000},
        },
    }
    if body.projectId:
        try:
            doc = load_project(body.projectId)
            sample = {**calculate_project(doc, optimize=True), "customer": doc.get("customer"), "name": doc.get("name"), "brand": body.brand}
        except FileNotFoundError:
            pass

    tid = body.templateId
    if body.template:
        tid = body.template.get("id") or tid or f"{body.brand}_{body.kind}_preview"
        _save(tid, body.template)
        sample["templateId"] = tid
    elif tid:
        sample["templateId"] = tid
    else:
        sample["templateId"] = f"{body.brand}_{body.kind}"

    try:
        pdf = render_template_pdf(sample, kind=body.kind, brand=body.brand, template_id=sample.get("templateId"))
    except Exception:
        _log.exception("template preview render failed (brand=%s kind=%s)", body.brand, body.kind)
        from WEOS.factory.pdf_engine import _minimal_text_pdf

        pdf = _minimal_text_pdf("CutList Template Preview", sample)
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": 'inline; filename="template_preview.pdf"'},
    )


# ── Glass Engine + Glass Library (Part 2) ────────────────────────────────────

@app.get("/api/glass/options")
def api_glass_options() -> dict[str, Any]:
    from WEOS.factory.glass_catalogue import makeup_options

    return makeup_options()


@app.get("/api/glass/library")
def api_glass_library() -> dict[str, Any]:
    from WEOS.factory.glass_catalogue import list_glass

    items = list_glass()
    return {"glass": items, "count": len(items)}


@app.post("/api/glass/library")
def api_glass_library_save(body: GlassSpecBody) -> dict[str, Any]:
    from WEOS.factory.glass_catalogue import save_glass

    return {"ok": True, "glass": save_glass(body.model_dump(exclude_none=True))}


class CatalogueRateBody(BaseModel):
    rate: float = Field(gt=0, allow_inf_nan=False, strict=True)


@app.patch("/api/glass/library/{glass_id}/rate")
def api_glass_library_rate(glass_id: str, body: CatalogueRateBody) -> dict[str, Any]:
    from WEOS.factory.glass_catalogue import get_glass
    from WEOS.factory.tenant_catalogue import write

    try:
        spec = get_glass(glass_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Glass item not found") from exc
    updated = {**spec, "rate":body.rate, "usesSavedRate":True}
    updated.pop("rateBreakdown", None)
    write("glass", glass_id, updated)
    return {"ok":True, "rate":body.rate}


@app.delete("/api/glass/library/{glass_id}")
def api_glass_library_delete(glass_id: str) -> dict[str, Any]:
    from WEOS.factory.glass_catalogue import delete_glass

    try:
        return delete_glass(glass_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/glass/seed")
def api_glass_seed(force: bool = False) -> dict[str, Any]:
    from WEOS.factory.glass_catalogue import seed_default_glass

    return seed_default_glass(force=force, sync_products=True)


@app.get("/api/commercial/defaults")
def api_commercial_defaults() -> dict[str, Any]:
    from WEOS.factory.commercial_defaults import load_commercial_defaults

    return load_commercial_defaults()


@app.post("/api/commercial/defaults")
def api_commercial_defaults_save(body: dict[str, Any]) -> dict[str, Any]:
    from WEOS.factory.commercial_defaults import save_commercial_defaults

    return {"ok": True, "defaults": save_commercial_defaults(body or {})}


@app.post("/api/commercial/apply-glass-defaults")
def api_commercial_apply_glass_defaults() -> dict[str, Any]:
    """Force-seed commercial glass packs + rates and sync to products."""
    from WEOS.factory.glass_catalogue import apply_commercial_glass_defaults

    return apply_commercial_glass_defaults(sync_products=True)


@app.get("/api/glass/cart-options")
def api_glass_cart_options() -> dict[str, Any]:
    """Full glass list for the cart dropdown (defaults + Glass Library extras)."""
    from WEOS.factory.glass_catalogue import cart_glass_options, list_glass
    from WEOS.factory.glass_compatibility import RULES, glass_issue

    opts = cart_glass_options(merge_library=True)
    catalogue = {g.get("id"):g for g in list_glass() if isinstance(g,dict) and g.get("id")}
    valid = {series:[gid for gid,g in catalogue.items() if glass_issue(series,g) is None] for series in RULES}
    from WEOS.factory.tenant_catalogue import vendor_gst
    if not vendor_gst.get():
        from WEOS.api.workspace_boundary import scalar_metadata, GLASS_FIELDS
        opts = [scalar_metadata(o, GLASS_FIELDS) for o in opts]
    from WEOS.factory.sliding_size_rules import RULES as SIZE_RULES
    return {"options": opts, "count": len(opts), "glassCompatibility": {"rules":RULES,"allowedIds":valid,"slidingDimensions":SIZE_RULES}}


@app.post("/api/glass/sync-products")
def api_glass_sync_products() -> dict[str, Any]:
    """Push shared glass options into window product ``rules/glass.json`` files."""
    from WEOS.factory.glass_catalogue import sync_glass_options_to_products

    return sync_glass_options_to_products(merge_library=True)


@app.post("/api/glass/compute")
def api_glass_compute(body: GlassComputeBody) -> dict[str, Any]:
    from WEOS.factory.glass_catalogue import build_glass_spec, size_and_price

    spec = body.spec or {}
    if not spec.get("makeupLabel"):
        spec = build_glass_spec(
            makeup=str(spec.get("makeup") or "single"),
            thickness_mm=spec.get("thicknessMm"),
            overall_mm=spec.get("overallMm"),
            glass1_mm=spec.get("glass1Mm"),
            glass2_mm=spec.get("glass2Mm"),
            air_gap_mm=spec.get("airGapMm"),
            pvb_mm=spec.get("pvbMm"),
            glass3_mm=spec.get("glass3Mm"),
            colour=str(spec.get("colour") or "clear"),
            brand=str(spec.get("brand") or ""),
            toughened=bool(spec.get("toughened")),
            rate=spec.get("rate"),
            rate_unit=str(spec.get("rateUnit") or "sqft"),
            density=float(spec.get("densityKgPerM3") or 2500.0),
            name=spec.get("name"),
        )
    return size_and_price(
        spec,
        clear_width_mm=body.clearWidthMm,
        clear_height_mm=body.clearHeightMm,
        glass_rules=body.glassRules,
        qty=body.qty,
        interlock_left=body.interlockLeft,
        interlock_right=body.interlockRight,
    )


# ── Profile glass-insertion depth → accurate glass size (Part 4) ─────────────

@app.post("/api/glass/size")
def api_glass_size(body: GlassSizeBody) -> dict[str, Any]:
    from WEOS.factory.glass_sizing import compute_glass_size, insertion_from_profile

    if body.insertion is not None:
        if "engagement" in body.insertion or "clearance" in body.insertion:
            insertion = {
                "engagement": body.insertion.get("engagement") or {},
                "clearance": body.insertion.get("clearance") or {},
                "interlockOverlapMm": body.insertion.get("interlockOverlapMm", 0),
            }
        else:
            # Treat a flat dict as a glassInsertion block.
            insertion = insertion_from_profile({"glassInsertion": body.insertion})
    else:
        insertion = insertion_from_profile(body.glassRules)
    return compute_glass_size(
        body.clearWidthMm,
        body.clearHeightMm,
        insertion=insertion,
        interlock_left=body.interlockLeft,
        interlock_right=body.interlockRight,
        label=body.label,
    )


# ── Hardware Engine + Hardware Library + rules (Part 3) ──────────────────────

@app.get("/api/hardware/categories")
def api_hardware_categories() -> dict[str, Any]:
    from WEOS.factory.hardware_catalogue import HARDWARE_CATEGORIES, PER_BASIS

    return {"categories": HARDWARE_CATEGORIES, "perBasis": list(PER_BASIS.keys())}


@app.get("/api/hardware/library")
def api_hardware_library() -> dict[str, Any]:
    from WEOS.factory.hardware_catalogue import list_hardware
    from WEOS.factory.tenant_catalogue import vendor_gst
    from WEOS.factory.workshop_hardware_rates import ID_PREFIX

    items = list_hardware()
    if not vendor_gst.get():
        # Guest calculators can load existing wheel options, but not private
        # workshop cost defaults added to the authenticated rate editor.
        from WEOS.api.workspace_boundary import scalar_metadata, HARDWARE_FIELDS
        items = [scalar_metadata(row, HARDWARE_FIELDS) for row in items
                 if not str(row.get("id") or "").startswith(ID_PREFIX)]
    return {"hardware": items, "count": len(items)}


@app.post("/api/hardware/library")
def api_hardware_library_save(body: HardwareItemBody) -> dict[str, Any]:
    from WEOS.factory.hardware_catalogue import save_hardware

    return {"ok": True, "hardware": save_hardware(body.model_dump(exclude_none=True))}


@app.patch("/api/hardware/library/{hardware_id}/rate")
def api_hardware_library_rate(hardware_id: str, body: CatalogueRateBody) -> dict[str, Any]:
    from WEOS.factory.hardware_catalogue import get_hardware
    from WEOS.factory.tenant_catalogue import write

    try:
        item = get_hardware(hardware_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Hardware item not found") from exc
    write("hardware", hardware_id, {**item, "rate":body.rate})
    return {"ok":True, "rate":body.rate}


@app.delete("/api/hardware/library/{hardware_id}")
def api_hardware_library_delete(hardware_id: str) -> dict[str, Any]:
    from WEOS.factory.hardware_catalogue import delete_hardware

    try:
        return delete_hardware(hardware_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/hardware/seed")
def api_hardware_seed(force: bool = False) -> dict[str, Any]:
    from WEOS.factory.hardware_catalogue import seed_default_hardware

    return seed_default_hardware(force=force)


@app.post("/api/hardware/rules/apply")
def api_hardware_rules_apply(body: HardwareRulesApplyBody) -> dict[str, Any]:
    from WEOS.factory.hardware_catalogue import apply_hardware_rules

    return apply_hardware_rules(body.rules, body.context, leaf_weights_kg=body.leafWeightsKg)


# ── Railing materials gallery ────────────────────────────────────────────────

@app.get("/api/railing/materials/options")
def api_railing_materials_options() -> dict[str, Any]:
    from WEOS.factory.railing_materials import category_options

    return category_options()


@app.get("/api/railing/materials")
def api_railing_materials_list(category: str | None = None) -> dict[str, Any]:
    from WEOS.factory.railing_materials import list_materials, seed_default_materials

    items = list_materials(category=category)
    if not items:
        seed_default_materials()
        items = list_materials(category=category)
    return {"materials": items, "count": len(items)}


@app.post("/api/railing/materials")
def api_railing_materials_save(body: RailingMaterialBody) -> dict[str, Any]:
    from WEOS.factory.railing_materials import save_material
    from WEOS.factory.railing_workspace_stock import is_private_material_id

    if is_private_material_id(body.id or ""):
        raise HTTPException(status_code=404, detail="Railing material not found.")
    return {"ok": True, "material": save_material(body.model_dump(exclude_none=True))}


@app.delete("/api/railing/materials/{material_id}")
def api_railing_materials_delete(material_id: str) -> dict[str, Any]:
    from WEOS.factory.railing_materials import delete_material
    from WEOS.factory.railing_workspace_stock import is_private_material_id

    if is_private_material_id(material_id):
        raise HTTPException(status_code=404, detail="Railing material not found.")
    try:
        return delete_material(material_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/railing/materials/seed")
def api_railing_materials_seed(force: bool = False) -> dict[str, Any]:
    from WEOS.factory.railing_materials import seed_default_materials

    return seed_default_materials(force=force)


# ── Persistent Quotes (PostgreSQL) + Mobile Login ──


class MobileLoginBody(BaseModel):
    # OTP-less login by any one of: mobile, quote number, or name. Name is optional.
    mobile: str | None = None
    name: str | None = None
    quoteNumber: str | None = None


class QuoteBody(BaseModel):
    model_config = {"extra": "allow"}

    quoteId: str | None = None
    quoteNumber: str | None = None
    customerId: int | None = None
    mobile: str | None = None
    customerMobile: str | None = None
    customerName: str | None = None
    projectId: int | None = None
    product: str | None = None
    series: str | None = None
    width: float | None = None
    height: float | None = None
    quantity: int | None = None
    trackCount: float | None = None
    shutterCount: int | None = None
    colour: str | None = None
    glass: Any = None
    hardware: Any = None
    materials: Any = None
    bom: Any = None
    rates: dict[str, Any] | None = None
    lines: list[dict[str, Any]] | None = None
    sellingPrice: float | None = None
    gstPercent: float | None = None
    gstAmount: float | None = None
    grandTotal: float | None = None
    status: str | None = None
    calculation: dict[str, Any] | None = None
    createdBy: str | None = None


def _db_error() -> HTTPException:
    """Consistent 503 when server persistence is offline (never fall back to browser)."""
    return HTTPException(
        status_code=503,
        detail="Server persistence unavailable. Set DATABASE_URL (PostgreSQL) on Railway. Quotes are never stored in the browser.",
    )


@app.post("/api/auth/login")
def api_auth_login(body: MobileLoginBody) -> dict[str, Any]:
    """OTP-less login by mobile, quote number, OR name (name optional).

    Returns the matched customer + their quotes (cross-device; DB is source of truth).
    """
    from WEOS.db.quote_store import login_flexible

    try:
        return login_flexible(mobile=body.mobile, name=body.name, quote_number=body.quoteNumber)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise _db_error() from exc


@app.get("/api/quotes")
def api_list_quotes(
    mobile: str | None = None,
    customerId: int | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    from WEOS.db.quote_store import list_quotes

    try:
        items = list_quotes(mobile=mobile, customer_id=customerId, status=status)
        return {"quotes": items, "count": len(items)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise _db_error() from exc


@app.post("/api/quotes")
def api_create_quote(body: QuoteBody) -> dict[str, Any]:
    from WEOS.db.quote_store import create_quote

    try:
        quote = create_quote(body.model_dump(exclude_none=True), created_by=body.createdBy)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise _db_error() from exc
    return quote


@app.get("/api/quotes/{quote_id}")
def api_get_quote(quote_id: str) -> dict[str, Any]:
    from WEOS.db.quote_store import get_quote

    try:
        return get_quote(quote_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise _db_error() from exc


@app.put("/api/quotes/{quote_id}")
def api_update_quote(quote_id: str, body: QuoteBody) -> dict[str, Any]:
    from WEOS.db.quote_store import update_quote

    try:
        quote = update_quote(quote_id, body.model_dump(exclude_none=True), created_by=body.createdBy)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise _db_error() from exc
    return quote


@app.delete("/api/quotes/{quote_id}")
def api_delete_quote(quote_id: str, gst: str | None = None) -> dict[str, Any]:
    from WEOS.db.quote_store import delete_quote
    from WEOS.factory.company_store import get_active_gst, normalise_gstin

    g = normalise_gstin(gst) if gst else (get_active_gst() or "")
    try:
        return delete_quote(quote_id, company_gst=g or None)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise _db_error() from exc


@app.post("/api/quotes/{quote_id}/duplicate")
def api_duplicate_quote(quote_id: str) -> dict[str, Any]:
    from WEOS.db.quote_store import duplicate_quote

    try:
        return duplicate_quote(quote_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise _db_error() from exc


@app.get("/api/quotes/{quote_id}/versions")
def api_quote_versions(quote_id: str) -> dict[str, Any]:
    from WEOS.db.quote_store import list_versions

    try:
        versions = list_versions(quote_id)
        return {"quoteId": quote_id, "versions": versions, "count": len(versions)}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise _db_error() from exc


@app.get("/api/quotes/{quote_id}/events")
def api_quote_events(quote_id: str) -> dict[str, Any]:
    from WEOS.db.quote_store import list_events

    try:
        events = list_events(quote_id)
        return {"quoteId": quote_id, "events": events, "count": len(events)}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise _db_error() from exc


@app.post("/api/quotes/{quote_id}/finalize")
def api_finalize_quote(quote_id: str) -> dict[str, Any]:
    from WEOS.db.quote_store import finalize_quote

    try:
        quote = finalize_quote(quote_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise _db_error() from exc
    return quote


@app.get("/api/admin/health")
@app.get("/api/health")
def api_admin_health() -> dict[str, Any]:
    """Startup / health diagnostic (Part 10)."""
    checks: dict[str, Any] = {}
    # Database
    try:
        from WEOS.db import health as db_health

        checks["database"] = db_health()
    except Exception as exc:
        checks["database"] = {"status": "ERROR", "error": str(exc)}
    # Quote Store
    try:
        from WEOS.db.quote_store import store_health

        checks["quoteStore"] = store_health()
    except Exception as exc:
        checks["quoteStore"] = {"status": "ERROR", "error": str(exc)}
    def _ok(node: Any) -> bool:
        return isinstance(node, dict) and node.get("status") in ("READY", "CONNECTED")

    overall = "ok" if all(_ok(v) for v in checks.values()) else "degraded"
    from WEOS.factory.platform_usage import owner_gst
    from WEOS.factory.tenant_catalogue import vendor_gst
    if not owner_gst() or vendor_gst.get() != owner_gst():
        return {"status": overall, "version": __version__}
    return {"status": overall, "checks": checks, "version": __version__}


@app.on_event("startup")
def _weos_init_database() -> None:
    """Create quote tables on boot (PostgreSQL in prod, sqlite dev fallback)."""
    try:
        from WEOS.db import init_db

        res = init_db()
        if res.get("ok"):
            _log.info("WEOS DB ready (%s)", res.get("backend"))
        else:
            _log.warning("WEOS DB not ready: %s", res.get("error"))
    except Exception:
        _log.exception("WEOS DB init failed on startup")
    # Shared seeds are shipped with the application. Legacy catalogue snapshots
    # have no vendor owner and must not overwrite the shared seed on startup.
    # Company / customers / projects — same ephemeral-volume problem as products.
    try:
        from WEOS.factory.company_store import bootstrap_company

        _log.info("Company store: %s", bootstrap_company())
    except Exception:
        _log.exception("Company rehydrate failed on startup")
    try:
        from WEOS.factory.customer_store import bootstrap_customers

        _log.info("Customer store: %s", bootstrap_customers())
    except Exception:
        _log.exception("Customer rehydrate failed on startup")
    try:
        from WEOS.factory.project_store import bootstrap_projects

        _log.info("Project store: %s", bootstrap_projects())
    except Exception:
        _log.exception("Project rehydrate failed on startup")


@app.on_event("startup")
def _weos_seed_defaults() -> None:
    """Preload starter glass and hardware catalogues (idempotent)."""
    try:
        from WEOS.factory.glass_catalogue import seed_default_glass

        seed_default_glass()
    except Exception:
        pass
    try:
        from WEOS.factory.hardware_catalogue import seed_default_hardware

        seed_default_hardware()
    except Exception:
        pass
    try:
        from WEOS.factory.workshop_hardware_rates import seed_workshop_hardware_defaults

        seed_workshop_hardware_defaults()
    except Exception:
        _log.exception("Workshop hardware catalogue seed failed")


@app.get("/favicon.ico", include_in_schema=False)
def app_favicon() -> FileResponse:
    return FileResponse(WEBSITE_DIR / "cutlist-icon-32.png", media_type="image/png")


from WEOS.factory.cutlist_guest_demo import CutListDemoInput


@app.post("/api/cutlist/demo")
def api_cutlist_guest_demo(body: CutListDemoInput, request: Request) -> Response:
    """The public demo can only calculate approved fixtures in the shared catalogue."""
    from WEOS.factory.cutlist_guest_demo import cutlist_demo

    _limit_pin_attempts(request, "cutlist-demo", "", limit=90,
                        message="Too many demo requests. Try again in five minutes.")
    try:
        data = cutlist_demo(body)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=422, detail="Demo unavailable for this size or choice. Try a different size or layout.") from exc
    return JSONResponse(data, headers={"Cache-Control":"no-store"})


@app.get("/cutlist", response_class=HTMLResponse, include_in_schema=False)
def cutlist_product_site() -> Response:
    return FileResponse(WEBSITE_DIR / "learn/index.html", media_type="text/html",
                        headers={"Cache-Control": "no-store"})


@app.get("/cutlist/guide", response_class=HTMLResponse, include_in_schema=False)
def cutlist_in_app_guide() -> Response:
    """Reuse the public walkthrough and practice canvas without navigation chrome."""
    page = (WEBSITE_DIR / "learn/index.html").read_text(encoding="utf-8")
    page = page.replace('<html lang="en">', '<html lang="en" class="cutlist-guide">', 1)
    return HTMLResponse(page, headers={
        "Cache-Control": "no-store",
        "X-Robots-Tag": "noindex",
        "X-Frame-Options": "SAMEORIGIN",
        "Content-Security-Policy": "frame-ancestors 'self'",
    })


@app.get("/signup", response_class=HTMLResponse, include_in_schema=False)
@app.get("/login", response_class=HTMLResponse, include_in_schema=False)
def website_auth(request: Request) -> Response:
    response = website_index(request)
    response.headers["X-Robots-Tag"] = "noindex"
    return response


@app.get("/", response_class=HTMLResponse)
def website_index(request: Request) -> Response:
    from WEOS.api.web_shell import serve_index

    return serve_index(WEBSITE_DIR / "index.html", request)


@app.get("/cutlist-push-sw.js", include_in_schema=False)
def cutlist_push_service_worker() -> FileResponse:
    return FileResponse(WEBSITE_DIR / "cutlist-push-sw.js", media_type="application/javascript",
                        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/",
                                 "X-Content-Type-Options": "nosniff"})


@app.head("/weos-app/{revision}.js", include_in_schema=False)
def website_script_revision(revision: str) -> Response:
    """Cheap authenticated revision check before refreshing the editor in place."""
    from WEOS.api.web_shell import _assets
    from WEOS.factory.tenant_catalogue import vendor_gst

    headers = {"Cache-Control":"private, no-store"}
    if not vendor_gst.get():
        return Response(status_code=401, headers=headers)
    index = WEBSITE_DIR / "index.html"
    if not index.is_file():
        return Response(status_code=404, headers=headers)
    _, current, _, _ = _assets(index)
    return Response(status_code=204 if revision == current else 404, headers=headers)


@app.get("/weos-app/{revision}.js", include_in_schema=False)
def website_script(revision: str) -> Response:
    from WEOS.api.web_shell import serve_script

    return serve_script(WEBSITE_DIR / "index.html", revision)


# Private quote expense and labour accounting.
from WEOS.api.advance_costs import router as advance_costs_router
from WEOS.api.labour_portal import router as labour_portal_router

app.include_router(advance_costs_router)
app.include_router(labour_portal_router)

from WEOS.api.railing_workspace_stock import router as railing_workspace_stock_router

app.include_router(railing_workspace_stock_router)


if WEBSITE_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(WEBSITE_DIR)), name="static")
