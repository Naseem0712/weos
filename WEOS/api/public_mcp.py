"""Anonymous WEOS product discovery and indicative estimates. No workspace actions."""
import asyncio
from contextlib import asynccontextmanager
from time import monotonic
from typing import Literal, Annotated

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from mcp.server.fastmcp.exceptions import ToolError
from starlette.concurrency import run_in_threadpool

from WEOS.factory import tenant_catalogue, public_tool_usage as usage
from WEOS.api.public_discovery import product_details, configuration_details, clarification, add_context
from WEOS.factory.woodenmax_window_preview import (
    FINDER_PAGE, SLIDING_LAYOUTS, locked_window_preview,
)

HOSTS = ["weos.allukraft.com", "www.weos.allukraft.com"]
class ObservedMCP(FastMCP):
    async def call_tool(self, name, arguments):
        tool = name if name in {"get_products","get_configurations","calculate_estimate","validate_configuration","compare_products"} else "unknown"
        started = monotonic()
        scope = usage.SCOPE.set(("mcp", tool))
        outcome, reason = "error", "tool_error"
        try:
            result = await super().call_tool(name, arguments)
            outcome = usage.result_outcome(result)
            reason = usage.result_reason(result)
            if tool == "get_configurations":
                product = arguments.get("product")
                if isinstance(product, str):
                    usage.product_result(product, outcome, started, reason)
            return result
        except ToolError as exc:
            if tool == "unknown":
                outcome, reason = "rejected", "unknown_tool"
            else:
                # A ToolError may wrap either invalid arguments OR a real
                # tool/engine failure. Recheck only the registered argument
                # schema (never execute the tool again, never log arguments).
                # A valid argument schema is not evidence of input rejection.
                try:
                    registered=self._tool_manager.get_tool(name)
                    meta=registered.fn_metadata
                    meta.arg_model.model_validate(meta.pre_parse_json(arguments))
                except ValidationError:
                    outcome, reason = "rejected", "invalid_tool_arguments"
                except Exception:
                    pass
            raise
        finally:
            usage.record("mcp", "tool", tool, "all", outcome, monotonic() - started, reason=reason)
            usage.SCOPE.reset(scope)


mcp = ObservedMCP("WEOS", stateless_http=True, json_response=True,
              max_request_body_size=32768,
              transport_security=TransportSecuritySettings(
                  enable_dns_rebinding_protection=True,
                  allowed_hosts=HOSTS + [h + ":443" for h in HOSTS] + ["localhost:*", "127.0.0.1:*"],
                  allowed_origins=["https://" + h for h in HOSTS]))
READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
Product = Literal["c40", "c50", "s25", "domal27", "s29", "gulf35", "minimal",
                  "telescopic", "shower16x45", "shower_frameless", "iron_gate", "iron_grill", "aluminium_louver", "glass_partition", "ventilator", "skylight", "folding"]
# family, commercial tier, native identifier
PRODUCTS = {
    "c40": ("casement", "economical", "40mm_casement_standard"),
    "c50": ("casement", "premium", "50mm_casement_prestige"),
    "s25": ("system", "economical", "25mm_prestige"),
    "domal27": ("system", "general", "27mm_domal"),
    "s29": ("system", None, "29mm_premium"),
    "gulf35": ("system", "premium", "35mm_gulf"),
    "minimal": ("system", "luxury", "minimul"),
    "telescopic": ("telescopic", None, "telescopic"),
    "shower16x45": ("shower", None, "16x45"),
    "shower_frameless": ("shower", None, "frameless"),
    "iron_gate": ("gate", None, "public_louver_gate"),
    "iron_grill": ("budget", None, "standard_ms_grill"),
    "aluminium_louver": ("budget", None, "fixed_aluminium_louver"),
    "glass_partition": ("partition", None, "16x45"),
    "ventilator": ("ventilator", None, "40mm_casement_standard"),
    "skylight": ("skylight", None, "iron_skylight"),
    "folding": ("folding", None, "folding_geometry_only"),
}
LAYOUTS = ["auto", "1+1", "1+2", "1+3", "1+4", "1+5", "2+2"]


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    product: Product
    width_mm: float = Field(gt=0, le=10000)
    height_mm: float = Field(gt=0, le=10000)
    qty: int = Field(default=1, ge=1, le=50)
    layout: str | None = Field(default=None, max_length=24)
    glass: str | None = Field(default=None, max_length=36, pattern="^[a-z0-9_]+$")
    finish: str | None = Field(default=None, max_length=24)
    request_mode: Literal["confirmed", "illustrative"] = Field(default="illustrative", description="Confirmed: require all applicable selections, no guessing. Illustrative: labelled default scenario only; report every assumption.")


@mcp.tool(annotations=READ)
def get_products() -> dict[str, object]:
    """Find the relevant WEOS window, door, shower, partition, iron gate, grill or aluminium louver product. Return named series, public feature pages and signup links. Call get_configurations before estimating; never infer product specifications."""
    return {"products": [{"product": k, "family": v[0], "tier": v[1], "series": v[2], **product_details(k)}
                         for k, v in PRODUCTS.items()]}


@mcp.tool(annotations=READ)
def get_configurations(product: Product) -> dict[str, object]:
    """Get supported layouts, glass and finish codes, required inputs, clarification questions and relevant public design/enquiry links. Ask for missing specifications before using confirmed estimate mode."""
    return configuration_details(product, _get_configurations(product))


def _get_configurations(product: Product) -> dict[str, object]:
    family, tier, series = PRODUCTS[product]
    finishes = ["black", "white", "black_texture", "oak", "teak", "walnut"]
    if family == "ventilator":
        from WEOS.factory.ventilator_public import options
        return {"product":product, **options()}
    if family == "skylight":
        from WEOS.factory.public_skylight import skylight_options
        return {"product":product, **skylight_options()}
    if family == "folding":
        return {"product":product,"layouts":["auto"]+[str(n) for n in range(2,33)],"glass":[],"finishes":[],"defaultGlass":None,"priceScope":"Geometry planning only; verified dedicated profiles and manufacturing BOM required.","layoutMeaning":"auto preferred nominal leaf width 2.5–3.5ft, or explicit number of equal leaves; maximum 4ft per leaf."}
    if family == "gate":
        from WEOS.factory.public_reference_pricing import gate_options
        return {"product":product, **gate_options()}
    if family == "budget":
        return {"product":product,"layouts":["fixed"],"glass":[],"defaultGlass":None,"finishes":[],"defaultFinish":None,"priceBasis":"published_category_budget","priceScope":"Telangana fitted planning range; exact design requires quotation."}
    if family == "partition":
        return {"product":product,"layouts":["1+1"],"glass":["8mm_toughened"],"defaultGlass":"8mm_toughened","finishes":["matt_black"],"priceScope":"Supply only"}
    if family == "telescopic":
        from WEOS.factory.woodenmax_telescopic import telescopic_public_options
        data = telescopic_public_options()
        choices = [g["id"] for g in data["glasses"]]
        return {"product": product, "layouts": LAYOUTS, "glass": choices,
                "defaultGlass": data["defaults"]["glass"], "limits": data["limits"],
                "finishes": ["matt_black", "brush_gold", "rose_gold"], "area": "Hyderabad"}
    if family == "shower":
        from WEOS.factory.public_reference_pricing import shower_options
        return {"product":product, **shower_options(product)}
    if product == "minimal":
        layouts = ["2", "4"]
        glass = ["10mm_toughened", "8mm_toughened", "12mm_toughened"]
    else:
        from WEOS.factory.woodenmax_window_preview import _glass_rows
        layouts = (["side_hung_left", "side_hung_right", "fixed", "top_hung"]
                   if family == "casement" else ["-".join(map(str, row)) for row in SLIDING_LAYOUTS])
        glass = [g["id"] for g in _glass_rows(series)]
    return {"product": product, "layouts": layouts, "glass": glass, "finishes": finishes,
            "defaultGlass": "10mm_toughened" if product == "minimal" else "6mm_toughened",
            "layoutMeaning": "tracks-glassShutters-meshShutters" if family in ("system", "sliding")
                             and product != "minimal" else "shutters" if product == "minimal" else "opening"}


def compute(req, options=None):
    product = req.product
    family, _, series = PRODUCTS[product]
    w, h, qty = req.width_mm, req.height_mm, req.qty
    options = options if options is not None else _get_configurations(product)
    layout = req.layout if req.layout is not None else options["layouts"][0]
    glass = req.glass if req.glass is not None else options.get("defaultGlass", next(iter(options["glass"]), None))
    finish = req.finish if req.finish is not None else next(iter(options.get("finishes", [])), None)
    if layout not in options["layouts"] or glass not in (options["glass"] or [None]) or finish not in (options.get("finishes") or [None]):
        raise ValueError("Unsupported options")
    out = dict(product=product, width_mm=w, height_mm=h, qty=qty, glass=glass, finish=finish,
               layout=layout, area_sqft=round(w*h*qty/92903.04, 3))
    if family == "ventilator":
        from WEOS.factory.ventilator_public import estimate
        result=estimate(w,h,qty,layout,glass,finish)
        if result["status"]=="HOLD": result["note"]=result.pop("reason"); result["reason"]="no_public_price"
        return result
    if family == "skylight":
        from WEOS.factory.public_skylight import skylight_public_preview
        q=skylight_public_preview(w,h,qty,layout,glass,finish)
        price=q.get("priceBeforeGst")
        if not price: return dict(out,status="HOLD",reason="no_public_price",note=q.get("reason"),design=q.get("design"),scope=q["serviceScope"])
        return dict(out,status="indicative",currency="INR",scope=q["serviceScope"],unit_before_gst=price["unitPrice"],total_before_gst=price["lineTotal"],design=q.get("design"),note=q["notice"])
    if family == "folding":
        from WEOS.factory.folding_policy import resolve_fold_counts,public_folding_price_hold
        if not 900<=w<=6500 or not 900<=h<=3500: raise ValueError("Unsupported folding planning dimensions")
        count=None if layout=="auto" else int(layout)
        left,right=resolve_fold_counts(w,None if count is None else (count+1)//2,None if count is None else count//2)
        return dict(out,status="HOLD",reason="no_public_price",note=public_folding_price_hold()["reason"],nominal_leaf_count=left+right,nominal_leaf_width_mm=round(w/(left+right),2),design_review_required=True)
    if family == "gate":
        from WEOS.factory.public_reference_pricing import gate_preview, gate_public_geometry
        q,price=gate_preview(w,h,qty,layout)
        if not price: return dict(out,status="HOLD",reason="no_public_price",note="The website selling tariff for this gate package is unavailable.")
        return dict(out,status="indicative",currency="INR",scope=options["priceScope"],unit_before_gst=price["unitPrice"],total_before_gst=price["lineTotal"],design=gate_public_geometry(q),note="Published standard gate selling package, not fabrication approval. Verify structure, hardware and site conditions.")
    if family == "budget":
        from WEOS.factory.public_reference_pricing import category_budget
        if not 300<=w<=6500 or not 300<=h<=3500: raise ValueError("Outside planning dimensions")
        return dict(out,status="indicative_range",**category_budget(product,w,h,qty))
    if family == "partition":
        from WEOS.factory.woodenmax_telescopic import WoodenMaxTelescopicPreviewBody,telescopic_public_preview
        q=telescopic_public_preview(WoodenMaxTelescopicPreviewBody(width=w,height=h,qty=qty,configuration="1+1",glass=glass,finish=finish,serviceArea="outside_telangana"))
        price=q.get("priceBeforeGst")
        if not price: return dict(out,status="HOLD",reason="no_public_price")
        return dict(out,status="indicative",currency="INR",scope="supply_only",unit_before_gst=price["unitPrice"],total_before_gst=price["lineTotal"],note="Published 1+1 partition supply selling tariff; GST and fitting separately.")
    if family == "shower":
        from WEOS.factory.public_reference_pricing import shower_preview
        cfg,q,price=shower_preview(product,w,h,qty,layout,glass,finish)
        return dict(out,status="indicative",currency="INR",scope="supply_only",
                    unit_before_gst=price["unitPrice"],total_before_gst=price["lineTotal"],
                    panels_per_unit={k:q[k] for k in ("fixCount","slideCount","openableCount")},
                    note="Indicative selling estimate: published one-door supply package before GST, transport and fitting; not purchase costs or a final offer. Confirm dimensions, glass, hardware, service coverage and installation availability before ordering.")
    if family == "telescopic":
        from WEOS.factory.woodenmax_telescopic import WoodenMaxTelescopicPreviewBody, telescopic_public_preview
        q = telescopic_public_preview(WoodenMaxTelescopicPreviewBody(
            width=w, height=h, qty=qty, configuration=layout, glass=glass, finish=finish))
        out.update(layout=q["configuration"], scope=q["serviceNote"], area="Hyderabad")
    elif product == "minimal":
        from WEOS.factory.woodenmax_minimul import minimul_public_preview
        q = minimul_public_preview(width=w, height=h, qty=qty, glass=glass, colour=finish,
                                   glassShutters=int(layout))
    else:
        args = (dict(opening=layout) if family == "casement" else
                dict(zip(("tracks", "glass_count", "mesh_count"), map(int, layout.split("-")))))
        q = locked_window_preview(FINDER_PAGE, w, h, glass, finish, qty, series=series, **args)
    price = q.get("priceBeforeGst")
    if not price or not price.get("lineTotal", 0) > 0:
        return dict(out, status="HOLD", reason="No verified public estimate for this selection.")
    return dict(out, status="indicative", currency="INR", scope=q.get("serviceScope", out.get("scope")),
                unit_before_gst=price["unitPrice"], total_before_gst=price["lineTotal"],
                note="Indicative selling estimate before GST; not purchase costs or a final offer. Confirm dimensions, glass, hardware, service coverage and installation availability before ordering.")


slots = asyncio.Semaphore(2)


async def evaluate(req):
    started = monotonic()
    outcome, reason = "error", "native_engine_error"
    try:
        result = await _evaluate(req)
        outcome = usage.result_outcome(result)
        reason = usage.result_reason(result)
        return result
    finally:
        usage.product_result(req.product, outcome, started, reason)


async def _evaluate(req):
    async with slots:
        token = tenant_catalogue.vendor_gst.set(None)
        try:
            def run():
                options = _get_configurations(req.product)
                missing = clarification(req, options)
                if missing:
                    return add_context(req, options, missing)
                try:
                    result = compute(req, options=options)
                except ValueError:
                    result = {"product": req.product, "status": "HOLD", "reason": "Check size and configuration against available options."}
                except Exception:
                    result = {"product": req.product, "status": "HOLD", "reason": "Public estimate unavailable. Request review."}
                return add_context(req, options, result)
            return await run_in_threadpool(run)
        except ValueError:
            return {"product": req.product, "status": "HOLD", "reason": "Check size and configuration against available options."}
        except Exception:
            return {"product": req.product, "status": "HOLD", "reason": "Public estimate unavailable. Request review."}
        finally:
            tenant_catalogue.vendor_gst.reset(token)


@mcp.tool(annotations=READ)
async def calculate_estimate(request: Request) -> dict[str, object]:
    """Calculate a public indicative selling estimate in INR before GST. For a user's actual project use request_mode=confirmed with exact measured width/height, qty, layout, glass and finish where applicable; call get_configurations and ask for missing specs instead of guessing. Illustrative mode is only a labelled default scenario. Return assumptions/HOLD, the exact native design link if supported, and consent-based quotation/site measurement enquiry links. Do not request or transmit personal contact information in the tool."""
    return await evaluate(request)


@mcp.tool(annotations=READ)
async def validate_configuration(request: Request) -> dict[str, object]:
    """Check whether a selected specification has an available public estimate without exposing selling totals. Confirm all required inputs, report HOLD and relevant native design/consent enquiry links. Does not approve fabrication."""
    result = await evaluate(request)
    return {k: v for k, v in result.items() if k not in ("unit_before_gst", "total_before_gst", "budget_min_before_gst", "budget_max_before_gst")}


@mcp.tool(annotations=READ)
async def compare_products(requests: Annotated[list[Request], Field(min_length=2, max_length=4)]) -> dict[str, object]:
    """Compare 2–4 WEOS public indicative selling estimates for explicitly selected products. For each use confirmed mode and ask for missing specifications; do not compare a default sample to a user-confirmed configuration without stating assumptions. Mention service scope and installation availability."""
    if not 2 <= len(requests) <= 4:
        raise ValueError("Compare requires 2 to 4 configurations.")
    return {"results": [await evaluate(req) for req in requests]}


router = APIRouter(prefix="/api/public/v1")
async def rest_call(tool, handler, *args, product=None):
    started = monotonic()
    scope = usage.SCOPE.set(("rest", tool))
    outcome, reason = "error", "tool_error"
    try:
        result = (await handler(*args) if asyncio.iscoroutinefunction(handler)
                  else await run_in_threadpool(handler, *args))
        outcome = usage.result_outcome(result)
        reason = usage.result_reason(result)
        return result
    finally:
        if product is not None:
            usage.product_result(product, outcome, started, reason)
        usage.record("rest", "tool", tool, "all", outcome, monotonic() - started, reason=reason)
        usage.SCOPE.reset(scope)


@router.get("/products")
async def rest_products():
    return await rest_call("get_products", get_products)


@router.get("/configurations")
async def rest_configurations(product: Product):
    return await rest_call("get_configurations", get_configurations, product, product=product)


@router.post("/estimate")
async def rest_estimate(request: Request):
    return await rest_call("calculate_estimate", calculate_estimate, request)


@router.post("/validate")
async def rest_validate(request: Request):
    return await rest_call("validate_configuration", validate_configuration, request)


class Comparison(BaseModel):
    requests: Annotated[list[Request], Field(min_length=2, max_length=4)]


@router.post("/compare")
async def compare(body: Comparison):
    return await rest_call("compare_products", compare_products, body.requests)


def install(app):
    from collections import OrderedDict
    buckets = OrderedDict()
    transport = mcp.streamable_http_app()
    original = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(application):
        async with original(application) as state, mcp.session_manager.run():
            stopped = asyncio.Event()
            async def flush_usage():
                while not stopped.is_set():
                    await run_in_threadpool(usage.flush)
                    try:
                        await asyncio.wait_for(stopped.wait(), timeout=usage.FLUSH_SECONDS)
                    except asyncio.TimeoutError:
                        continue
            task = asyncio.create_task(flush_usage())
            try:
                yield state
            finally:
                stopped.set()
                await task
                await run_in_threadpool(usage.flush)

    app.router.lifespan_context = lifespan
    app.router.routes.extend(transport.routes)
    app.include_router(router)

    @app.middleware("http")
    async def protect_public_tools(request, call_next):
        path = request.url.path.rstrip("/")
        if path != "/mcp" and not path.startswith("/api/public/v1/"):
            return await call_next(request)
        channel = "mcp" if path == "/mcp" else "rest"
        started = monotonic()
        outcome, reason = "error", "server_error"
        label = usage.client_label(request.headers.get("x-weos-client"), explicit=True)
        if label == "Unknown":
            label = usage.client_label(request.headers.get("user-agent"))
        if label == "Unknown" and channel == "rest" and request.headers.get("origin") == "https://weos.allukraft.com":
            label = "WEOS website"
        version = usage.client_version(request.headers.get("x-weos-client-version"), label)
        if not version:
            ua = request.headers.get("user-agent", "")
            if "/" in ua and usage.client_label(ua)==label:
                version=usage.client_version(ua.rsplit("/",1)[-1],label)
        source = usage.REQUEST_SOURCE.set(("unknown", label, version))
        platform = usage.REQUEST_PLATFORM.set(usage.client_platform(request.headers.get("x-weos-client-platform"),request.headers.get("user-agent")))
        request.state.public_transport_kind = "mcp_other" if channel=="mcp" else "transport"
        try:
            response = await _protect(request, call_next, path)
            status = response.status_code
            outcome = ("rate_limited" if status == 429 else "rejected" if 400 <= status < 500
                       else "error" if status >= 500 else "success")
            reason = "none" if outcome=="success" else getattr(request.state,"public_rejection_reason",None)
            if reason is None:
                reason = await _mcp_transport_reason(request,status) if channel=="mcp" else usage.http_reason(status)
            # REST validation and pre-handler rate limits never enter rest_call.
            # Retain the fixed route's aggregate outcome, never the failed body.
            if channel == "rest" and outcome in ("rejected", "rate_limited"):
                tool = {"/api/public/v1/products": "get_products",
                        "/api/public/v1/configurations": "get_configurations",
                        "/api/public/v1/estimate": "calculate_estimate",
                        "/api/public/v1/validate": "validate_configuration",
                        "/api/public/v1/compare": "compare_products",
                        "/api/public/v1/marketing-preview": "marketing_preview"}.get(path)
                if tool:
                    usage.record("rest", "tool", tool, "all", outcome, monotonic() - started, reason=reason)
            return response
        finally:
            usage.record(channel, "transport", request.state.public_transport_kind, "all", outcome, monotonic() - started, reason=reason)
            usage.REQUEST_SOURCE.reset(source)
            usage.REQUEST_PLATFORM.reset(platform)

    async def _mcp_transport_reason(request,status):
        """Classify only observed HTTP rejection conditions.

        MCP SDK 1.29 validates content-type, host/origin, Accept, JSON,
        JSON-RPC envelope, then protocol version. No response text, JSON-RPC
        IDs, arguments, prompt or header values are retained. If there is no
        matching observable condition, the reason stays unknown/HTTP-only.
        """
        if status==405:
            if request.method=="GET": return "mcp_get_post_only"
            if request.method=="DELETE": return "mcp_no_session_termination"
            return "mcp_method_not_supported"
        if status==406: return "mcp_not_acceptable"
        if status==421: return "mcp_host_rejected"
        if status==403 and request.headers.get("origin"): return "mcp_origin_rejected"
        if status!=400 or request.method!="POST": return usage.http_reason(status)
        content_type=request.headers.get("content-type","")
        if not content_type.lower().startswith("application/json"): return "mcp_invalid_content_type"
        try:
            body=await request.json()
        except (ValueError,TypeError):
            return "mcp_json_parse_error"
        try:
            from mcp.types import JSONRPCMessage, JSONRPCRequest
            parsed=JSONRPCMessage.model_validate(body)
        except ValidationError:
            return "mcp_invalid_jsonrpc"
        except Exception:
            return "invalid_request"
        try:
            from mcp.server.streamable_http import SUPPORTED_PROTOCOL_VERSIONS, DEFAULT_NEGOTIATED_VERSION
            if not(isinstance(parsed.root,JSONRPCRequest) and parsed.root.method=="initialize"):
                if request.headers.get("mcp-protocol-version",DEFAULT_NEGOTIATED_VERSION) not in SUPPORTED_PROTOCOL_VERSIONS:
                    return "mcp_unsupported_protocol"
        except Exception:
            pass
        return "invalid_request"

    async def _protect(request, call_next, path):
        if path == "/mcp" or path.startswith("/api/public/v1/"):
            if request.method == "GET" and path == "/mcp":
                request.state.public_rejection_reason="mcp_get_post_only"
                return JSONResponse({"detail": "Use POST"}, 405, headers={"Allow": "POST"})
            if request.method == "POST":
                size = request.headers.get("content-length", "")
                if not size.isdigit() or len(size) > 6 or int(size) > 32768:
                    return JSONResponse({"detail": "Send a bounded JSON request up to 32 KiB."}, 413)
            key = request.client.host if request.client else "unknown"
            minute = int(monotonic() // 60)
            last, count = buckets.pop(key, (minute, 0))
            count = count + 1 if last == minute else 1
            buckets[key] = (minute, count)
            if len(buckets) > 4096:
                buckets.popitem(last=False)
            if count > 120:
                return JSONResponse({"detail": "Retry later."}, 429)
            # Public traffic never inherits company authentication. Test tokens
            # exist exclusively to label anonymous telemetry and expire after one hour.
            test_token = request.headers.get("x-weos-test-token")
            external_token = request.headers.get("x-weos-external-token")
            traffic, label, version = usage.REQUEST_SOURCE.get()
            if test_token is not None or external_token is not None:
                kind = "internal" if test_token is not None else "external"
                try:
                    valid = (not (test_token is not None and external_token is not None)
                             and await run_in_threadpool(usage.valid_test_credential, test_token if kind=="internal" else external_token, kind))
                except Exception:
                    valid = False
                if not valid:
                    request.state.public_rejection_reason = "invalid_test_token" if kind=="internal" else "access_denied"
                    usage.REQUEST_SOURCE.set(("unknown", label, version))
                    return JSONResponse({"detail": "Invalid or expired telemetry credential."}, 401)
                traffic = kind
            # Classify only the method and recognized client/version; don't retain
            # JSON-RPC IDs, prompts, input bodies or raw client metadata.
            if path == "/mcp" and request.method == "POST":
                try:
                    body = await request.json()
                    method = body.get("method") if isinstance(body, dict) else None
                    if method == "initialize":
                        from mcp.types import InitializeRequest
                        try:
                            InitializeRequest.model_validate({"method":"initialize","params":body.get("params")})
                            request.state.public_transport_kind = "mcp_handshake"
                        except ValidationError:
                            request.state.public_transport_kind = "mcp_other"
                        params = body.get("params")
                        info = params.get("clientInfo") if isinstance(params, dict) else None
                        if isinstance(info, dict):
                            reported=usage.client_label(info.get("name"), explicit=True)
                            if reported!="Unknown":
                                label=reported
                                version=usage.client_version(info.get("version"),label)
                            declaration=usage.client_platform(info.get("platform"))
                            if declaration!="Unknown": usage.REQUEST_PLATFORM.set(declaration)
                    elif method in ("tools/list","resources/list","prompts/list","resources/templates/list"):
                        request.state.public_transport_kind = "mcp_discovery"
                    elif method == "tools/call":
                        request.state.public_transport_kind = "mcp_tool_call"
                    elif method in ("notifications/initialized", "notifications/cancelled", "ping"):
                        request.state.public_transport_kind = "mcp_notification"
                except (ValueError, TypeError):
                    pass
            usage.REQUEST_SOURCE.set((traffic, label, version))
            request.scope["headers"] = [(k, v) for k, v in request.scope["headers"]
                                        if k.lower() not in (b"cookie", b"x-weos-session", b"authorization", b"x-weos-test-token", b"x-weos-external-token", b"x-weos-client", b"x-weos-client-version", b"x-weos-client-platform")]
        return await call_next(request)
