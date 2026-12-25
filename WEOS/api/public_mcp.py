"""Anonymous WEOS product discovery and indicative estimates. No workspace actions."""
import asyncio
from contextlib import asynccontextmanager
from time import monotonic
from typing import Literal, Annotated

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import (ToolAnnotations, CallToolResult, TextContent,
                       CLIENT_INFO_META_KEY, HEADER_MISMATCH, INVALID_PARAMS,
                       UNSUPPORTED_PROTOCOL_VERSION)
from mcp_types.version import HANDSHAKE_PROTOCOL_VERSIONS, MODERN_PROTOCOL_VERSIONS
from mcp.shared.inbound import (classify_inbound_request, InboundLadderRejection,
                                find_duplicated_routing_header)
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from starlette.concurrency import run_in_threadpool

from WEOS.factory import tenant_catalogue, public_tool_usage as usage
from WEOS.factory.glass_compatibility import RULES as _GLASS_RULES, series_key
from WEOS.factory.sliding_size_rules import PUBLIC_SERIES, RULES as SIZE_RULES, ONLINE_WIDTH_MM, size_issue

def _series_glass_rule(series):
    return _GLASS_RULES.get(series_key(series), {})
from WEOS.api.public_discovery import product_details, configuration_details, clarification, add_context
from WEOS.factory.woodenmax_window_preview import (
    FINDER_PAGE, SLIDING_LAYOUTS, locked_window_preview, _glass_rows as _public_series_glasses,
)

HOSTS = ["weos.allukraft.com", "www.weos.allukraft.com"]
TRANSPORT_SECURITY = TransportSecuritySettings(
    enable_dns_rebinding_protection=True,
    allowed_hosts=HOSTS + [h + ":443" for h in HOSTS] + ["localhost:*", "127.0.0.1:*"],
    allowed_origins=["https://" + h for h in HOSTS],
)
SUPPORTED_VERSIONS = (*MODERN_PROTOCOL_VERSIONS, *HANDSHAKE_PROTOCOL_VERSIONS)
PUBLIC_TOOLS = {"get_products", "get_configurations", "calculate_estimate",
                "validate_configuration", "compare_products"}


class ObservedMCP(MCPServer):
    def __init__(self, name="WEOS"):
        # WEOS has no subscription or server-initiated work. Keep both eras
        # stateless; never expose a long-lived subscription stream.
        super().__init__(name, subscriptions=False, version="2.0.0", log_level=None)

    async def call_tool(self, name, arguments, context=None):
        tool = name if name in PUBLIC_TOOLS else "unknown"
        started = monotonic()
        scope = usage.SCOPE.set(("mcp", tool))
        outcome, reason = "error", "tool_error"
        try:
            if tool == "unknown":
                outcome, reason = "rejected", "unknown_tool"
                return CallToolResult(is_error=True, content=[TextContent(type="text",
                    text="Unknown tool. Call tools/list to discover available WEOS tools.")])
            result = await super().call_tool(name, arguments, context)
            # v2 returns a typed result, not the v1 (content, structured) tuple.
            payload = result.structured_content if isinstance(result, CallToolResult) else None
            outcome = "error" if getattr(result, "is_error", False) else usage.result_outcome(payload)
            reason = "tool_error" if outcome == "error" and payload is None else usage.result_reason(payload)
            if tool == "get_configurations":
                product = arguments.get("product")
                if isinstance(product, str):
                    usage.product_result(product, outcome, started, reason)
            return result
        except ToolError as exc:
            if not isinstance(exc, UnexpectedToolError) and isinstance(exc.__cause__, ValidationError):
                outcome, reason = "rejected", "invalid_tool_arguments"
                message = "Invalid tool arguments. Check tools/list input schema and get_configurations for supported options."
            else:
                outcome, reason = "error", "tool_error"
                message = "WEOS could not complete this tool. Retry later or request review."
            # Return a real MCP error result; never emit exception text or raw
            # rejected values into logs or public outputs.
            return CallToolResult(is_error=True, content=[TextContent(type="text", text=message)])
        finally:
            usage.record("mcp", "tool", tool, "all", outcome, monotonic() - started, reason=reason)
            usage.SCOPE.reset(scope)


mcp = ObservedMCP()
READ = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)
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
    "folding": ("folding", None, "aluminium_folding_commercial"),
}
LAYOUTS = ["auto", "1+1", "1+2", "1+3", "1+4", "1+5", "2+2"]


VENT_FIELDS = ("vent_series","fan_diameter_mm","divider_width_mm","top_height_mm","orientation","exhaust","fan_placement","fan_bay_mm")

def vent_kwargs(req):
    return {("series" if k=="vent_series" else k):getattr(req,k) for k in VENT_FIELDS if getattr(req,k,None) is not None}

class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    product: Product
    width_mm: float = Field(gt=0, le=ONLINE_WIDTH_MM)
    height_mm: float = Field(gt=0, le=10000)
    qty: int = Field(default=1, ge=1, le=50)
    layout: str | None = Field(default=None, max_length=25)
    glass: str | None = Field(default=None, max_length=36, pattern="^[a-z0-9_]+$")
    finish: str | None = Field(default=None, max_length=24)
    request_mode: Literal["confirmed", "illustrative"] = Field(default="illustrative", description="Confirmed: require all applicable selections, no guessing. Illustrative: labelled default scenario only; report every assumption.")
    design_preset: str | None = Field(default=None,max_length=32,pattern=r"^[a-z0-9-]+$",description="Telescopic/1+1 partition gallery ID from get_configurations; plain if omitted.")
    accent_glass: str | None = Field(default=None,max_length=36,pattern=r"^[a-z0-9_]+$",description="Exact compatible contrasting glass for an accent design.")
    service_area: Literal["hyderabad","telangana","outside_telangana"] | None = None
    fabric_mode: Literal["none","inside","alternate-panels","alternate-zones","one-panel","one-zone","all"] | None = Field(default=None,description="Fabric coverage in the selected partition design; none if omitted.")
    fabric_pattern: str | None = Field(default=None,max_length=40,pattern=r"^[a-z0-9-]+$",description="Exact fabric sample ID from get_configurations.")
    fabric_panel: int | None = Field(default=None,ge=1,le=6)
    fabric_zone: str | None = Field(default=None,max_length=8,pattern=r"^1[AB]*$")


    vent_series: Literal["40mm_casement_standard","50mm_casement_prestige"] | None = None
    fan_diameter_mm: float | None = Field(default=None, gt=0, le=2400)
    fan_placement: Literal["below_louvers","above_louvers","left_of_louvers","right_of_louvers","glass_cutout"] | None = None
    fan_bay_mm: float | None = Field(default=None, gt=0, le=2400)
    divider_width_mm: float | None = Field(default=None, gt=0, le=2400)
    top_height_mm: float | None = Field(default=None, gt=0, le=2400)
    orientation: Literal["left","right"] | None = None
    exhaust: bool | None = None

    @model_validator(mode="after")
    def validate_vent_only(self):
        if self.product not in ("telescopic","glass_partition") and any(v is not None for v in (self.design_preset,self.accent_glass,self.service_area,self.fabric_mode,self.fabric_pattern,self.fabric_panel,self.fabric_zone)):
            raise ValueError("Gallery options apply to telescopic and 1+1 glass partitions only")
        if self.product=="glass_partition" and self.service_area not in (None,"outside_telangana"):
            raise ValueError("The 1+1 partition package is supply only")
        if self.product not in PUBLIC_SERIES and self.width_mm>10000:
            raise ValueError("Width exceeds the existing public request bound for this product.")
        if self.product != "ventilator" and (any(getattr(self,k,None) is not None for k in VENT_FIELDS) or self.layout is not None and len(self.layout)>24):
            raise ValueError("Ventilator-specific options require the ventilator product")
        return self


@mcp.tool(annotations=READ)
def get_products() -> dict[str, object]:
    """Find the relevant WEOS window, door, shower, partition, iron gate, grill or aluminium louver product. Return named series, public feature pages and signup links. Call get_configurations before estimating; never infer product specifications."""
    return {"products": [{"product": k, "family": "casement" if k=="ventilator" else v[0], "tier": v[1], "series": v[2], **product_details(k)}
                         for k, v in PRODUCTS.items()]}


@mcp.tool(annotations=READ)
def get_configurations(product: Product) -> dict[str, object]:
    """Get supported layouts, gallery designs with thumbnails where available, glass and finish codes, required inputs, clarification questions and relevant public design/enquiry links. Ask for missing specifications before using confirmed estimate mode."""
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
        from WEOS.factory.folding_public import options
        return {"product":product, **options()}
    if family == "gate":
        from WEOS.factory.public_reference_pricing import gate_options
        return {"product":product, **gate_options()}
    if family == "budget":
        return {"product":product,"layouts":["fixed"],"glass":[],"defaultGlass":None,"finishes":[],"defaultFinish":None,"priceBasis":"published_category_budget","priceScope":"Telangana fitted planning range; exact design requires quotation."}
    if family == "partition":
        from WEOS.factory.woodenmax_telescopic import telescopic_public_options
        data=telescopic_public_options()
        return {"product":product,"layouts":["1+1"],"glass":["8mm_toughened"],"defaultGlass":"8mm_toughened","finishes":["matt_black"],"priceScope":"Supply only",
                "designPresets":[{**d,"allowedGlasses":["8mm_toughened"]} for d in data["designPresets"] if "8mm_toughened" in d["allowedGlasses"]],
                "defaultDesignPreset":"plain","serviceAreas":[{"id":"outside_telangana","label":"Supply only"}], "fabricModes":data["fabricModes"],"fabricPatterns":data["fabricPatterns"]}
    if family == "telescopic":
        from WEOS.factory.woodenmax_telescopic import telescopic_public_options
        data = telescopic_public_options()
        choices = [g["id"] for g in data["glasses"]]
        return {"product": product, "layouts": LAYOUTS, "glass": choices,
                "defaultGlass": data["defaults"]["glass"], "limits": data["limits"], "maximumGlassThicknessMm":_series_glass_rule(series)["maximumMm"],
                "finishes": ["matt_black", "brush_gold", "rose_gold"], "area": "Hyderabad",
                "designPresets":data["designPresets"],"defaultDesignPreset":"plain","serviceAreas":data["serviceAreas"],
                "gallery_url":"https://woodenmax.in/products/telescope-windows/telescopic-slim-sliding-door","fabricModes":data["fabricModes"],"fabricPatterns":data["fabricPatterns"]}
    if family == "shower":
        from WEOS.factory.public_reference_pricing import shower_options
        return {"product":product, **shower_options(product)}
    if product == "minimal":
        layouts = ["2", "4"]
        rows = _public_series_glasses(series)
        glass = [g["id"] for g in rows]
    else:
        from WEOS.factory.woodenmax_window_preview import _glass_rows, CASEMENT_GLASS_LIMITS
        layouts = (["side_hung_left", "side_hung_right", "fixed", "top_hung"]
                   if family == "casement" else ["-".join(map(str, row)) for row in SLIDING_LAYOUTS])
        rows = _glass_rows(series)
        glass = [g["id"] for g in rows]
    return {"product": product, "layouts": layouts, "glass": glass, "finishes": finishes,
            **({"maximumGlassThicknessMm": _series_glass_rule(series).get("maximumMm"),"glassSpecifications":rows}
               if _series_glass_rule(series) else {}),
            "defaultGlass": "10mm_toughened" if product == "minimal" else "6mm_toughened",
            **({"dimensionRules":SIZE_RULES[series]} if series in SIZE_RULES else {}),
            "layoutMeaning": "tracks-glassShutters-meshShutters" if family in ("system", "sliding")
                             and product != "minimal" else "shutters" if product == "minimal" else "opening"}


class PublicSelectionError(ValueError):
    def __init__(self, reason, note):
        super().__init__(note)
        self.reason=reason
        self.note=note

def check_choices(options, layout, glass, finish):
    if layout not in options["layouts"]:
        raise PublicSelectionError("unsupported_layout","Selected opening/layout is not available for this series. Choose an exact supported layout from get_configurations.")
    if glass not in (options["glass"] or [None]):
        raise PublicSelectionError("unsupported_glass","Selected glass make-up or thickness is not available in this series' public catalogue. Ask for a compatible selection or custom quotation; do not substitute.")
    if finish not in (options.get("finishes") or [None]):
        raise PublicSelectionError("unsupported_finish","Selected finish is not available for this public series. Choose an exact supported finish from get_configurations.")

def telescopic_gallery_args(req,options,glass):
    design=req.design_preset or "plain"
    option=next((row for row in options.get("designPresets",[]) if row["id"]==design),None)
    if not option:
        raise PublicSelectionError("unsupported_design","Choose an exact gallery design ID from get_configurations.")
    if glass not in option.get("allowedGlasses",[]):
        raise PublicSelectionError("unsupported_glass","Choose a main glass available for this design from get_configurations.")
    accent=req.accent_glass
    if accent is not None and (accent==glass or accent not in option.get("allowedAccentGlasses",[])):
        raise PublicSelectionError("unsupported_accent_glass","Choose a different, compatible contrasting glass listed for this gallery design.")
    mode=req.fabric_mode or "none"
    if mode not in option.get("allowedFabricModes",[]):
        raise PublicSelectionError("unsupported_fabric_mode","Choose fabric coverage listed for this gallery design.")
    if (req.fabric_pattern and (mode=="none" or not any(x["id"]==req.fabric_pattern for x in options.get("fabricPatterns",[])))) or (mode!="none" and not req.fabric_pattern):
        raise PublicSelectionError("fabric_selection_required","Select an exact fabric pattern and coverage from get_configurations.")
    if mode in ("one-panel","one-zone") and req.fabric_panel is None:
        raise PublicSelectionError("fabric_panel_required","Specify the exact panel number for fabric coverage.")
    if mode=="one-zone" and req.fabric_zone is None:
        raise PublicSelectionError("fabric_zone_required","Specify the exact glass zone for fabric coverage.")
    return {"designPreset":design,"accentGlass":accent,"fabricMode":mode,
            "fabricPattern":req.fabric_pattern,"fabricPanel":req.fabric_panel,"fabricZone":req.fabric_zone,
            "serviceArea":req.service_area or ("outside_telangana" if req.product=="glass_partition" else "hyderabad")}

def check_public_size(product,w,h,layout):
    series=PUBLIC_SERIES.get(product)
    if not series:
        return
    count=int(layout) if product=="minimal" else int(layout.split("-")[1])
    error=size_issue(series,w,h,count)
    if error:
        raise PublicSelectionError("unsupported_dimensions",error)

def selection_hold(product, exc):
    if isinstance(exc,PublicSelectionError):
        return {"product":product,"status":"HOLD","reason":exc.reason,"note":exc.note}
    # Only exact known native messages map to public diagnostic codes. Never
    # serialize arbitrary exception messages, raw inputs or catalogue rates.
    known={
      "Enter valid width and height in millimetres.":("unsupported_dimensions","Width and height must be valid millimetre values within the native preview bounds."),
      "Choose compatible glazing from the series catalogue.":("unsupported_glass","Glazing is not compatible with the selected series' public catalogue."),
      "Choose a supported casement layout.":("unsupported_layout","The requested casement layout is unsupported by the current series."),
      "The selected Euro layout could not be produced.":("native_layout_mismatch","Native drawing did not reproduce the requested casement layout. No fallback or price was released."),
      "The selected Euro handing could not be produced.":("native_handing_mismatch","Native drawing did not reproduce the selected hinge direction. No fallback or price was released."),
      "50 mm Euro profile data is unavailable.":("series_catalogue_missing","The matching casement series catalogue was unavailable."),
      "Profile or track data is unavailable.":("series_catalogue_missing","The matching profile or track catalogue was unavailable."),
      "Preview is unavailable for this size and layout.":("native_layout_mismatch","The native drawing did not reproduce this requested size and layout."),
    }
    reason,note=known.get(str(exc),("unsupported_configuration","The selected size or configuration could not be processed. Exact cause was not verified; request review."))
    return {"product":product,"status":"HOLD","reason":reason,"note":note}

@tenant_catalogue.memoize_export_catalogue_reads
def compute(req, options=None):
    product = req.product
    family, _, series = PRODUCTS[product]
    w, h, qty = req.width_mm, req.height_mm, req.qty
    options = options if options is not None else _get_configurations(product)
    layout = req.layout if req.layout is not None else options["layouts"][0]
    glass = req.glass if req.glass is not None else options.get("defaultGlass", next(iter(options["glass"]), None))
    finish = req.finish if req.finish is not None else next(iter(options.get("finishes", [])), None)
    choices=({**options,"glass":options["glassBySeries"].get(req.vent_series or options["series"],[])} if family=="ventilator" else options)
    check_choices(choices,layout,glass,finish)
    check_public_size(product,w,h,layout)
    out = dict(product=product, width_mm=w, height_mm=h, qty=qty, glass=glass, finish=finish,
               layout=layout, area_sqft=round(w*h*qty/92903.04, 3))
    if family == "ventilator":
        from WEOS.factory.ventilator_public import estimate
        result=estimate(w,h,qty,layout,glass,finish,**vent_kwargs(req))
        if result["status"]=="HOLD": result["note"]=result.pop("reason"); result["reason"]=result.pop("hold_code","no_public_price")
        return result
    if family == "skylight":
        from WEOS.factory.public_skylight import skylight_public_preview
        q=skylight_public_preview(w,h,qty,layout,glass,finish)
        price=q.get("priceBeforeGst")
        if not price: return dict(out,status="HOLD",reason="no_public_price",note=q.get("reason"),design=q.get("design"),scope=q["serviceScope"])
        return dict(out,status="indicative",currency="INR",scope=q["serviceScope"],unit_before_gst=price["unitPrice"],total_before_gst=price["lineTotal"],design=q.get("design"),note=q["notice"])
    if family == "folding":
        from WEOS.factory.folding_public import estimate
        result=estimate(w,h,qty,layout,glass,finish,**vent_kwargs(req))
        if result["status"]=="HOLD": result["note"]=result.pop("reason");result["reason"]="no_public_price"
        return result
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
        q=telescopic_public_preview(WoodenMaxTelescopicPreviewBody(width=w,height=h,qty=qty,configuration="1+1",glass=glass,finish=finish,**telescopic_gallery_args(req,options,glass)))
        price=q.get("priceBeforeGst")
        if not price: return dict(out,status="HOLD",reason="no_public_price")
        return dict(out,status="indicative",currency="INR",scope="supply_only",unit_before_gst=price["unitPrice"],total_before_gst=price["lineTotal"],design_preset=q["designPreset"],accent_glass=q["accentGlass"],service_area=q["serviceArea"],gallery_thumbnail_url=q["designThumbnailUrl"],**(dict(fabric_mode=q["fabricMode"],fabric_pattern=q.get("fabricPattern"),fabric_panel=req.fabric_panel,fabric_zone=req.fabric_zone) if req.fabric_mode else {}),note="Published 1+1 partition supply selling tariff; GST and fitting separately.")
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
            width=w, height=h, qty=qty, configuration=layout, glass=glass, finish=finish,**telescopic_gallery_args(req,options,glass)))
        out.update(layout=q["configuration"], scope=q["serviceNote"], area=q["serviceArea"],
                   design_preset=q["designPreset"],accent_glass=q["accentGlass"],service_area=q["serviceArea"],gallery_thumbnail_url=q["designThumbnailUrl"])
        if req.fabric_mode:out.update(fabric_mode=q["fabricMode"],fabric_pattern=q.get("fabricPattern"),fabric_panel=req.fabric_panel,fabric_zone=req.fabric_zone)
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
        return dict(out, status="HOLD", reason=q.get("publicPriceReason") or "no_public_price", note="No verified public selling estimate for this selection. Confirm matching catalogue and engineering details.", **({"glazingValidation":q["glazingValidation"]} if q.get("glazingValidation") else {}))
    return dict(out, status="indicative", currency="INR", scope=q.get("serviceScope", out.get("scope")),
                unit_before_gst=price["unitPrice"], total_before_gst=price["lineTotal"],
                note="Indicative selling estimate before GST; not purchase costs or a final offer. Confirm dimensions, glass, hardware, service coverage and installation availability before ordering.",
                **({"glazingValidation":q["glazingValidation"]} if q.get("glazingValidation") else {}))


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
            @tenant_catalogue.memoize_export_catalogue_reads
            def run():
                options = _get_configurations(req.product)
                missing = clarification(req, options)
                if missing:
                    return add_context(req, options, missing)
                try:
                    result = compute(req, options=options)
                except ValueError as exc:
                    result = selection_hold(req.product,exc)
                except Exception:
                    result = {"product": req.product, "status": "HOLD", "reason": "Public estimate unavailable. Request review."}
                return add_context(req, options, result)
            return await run_in_threadpool(run)
        except ValueError as exc:
            return selection_hold(req.product,exc)
        except Exception:
            return {"product": req.product, "status": "HOLD", "reason": "Public estimate unavailable. Request review."}
        finally:
            tenant_catalogue.vendor_gst.reset(token)


@mcp.tool(annotations=READ)
async def calculate_estimate(request: Request) -> dict[str, object]:
    """Calculate a public indicative selling estimate in INR before GST. For a user's actual project use request_mode=confirmed with exact measured width/height, qty, layout, glass and finish where applicable; for telescopic choose design_preset and accent_glass when applicable from the gallery; call get_configurations and ask for missing specs instead of guessing. Illustrative mode is only a labelled default scenario. Return assumptions/HOLD, the exact native design link if supported, and consent-based quotation/site measurement enquiry links. Do not request or transmit personal contact information in the tool."""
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
    transport = mcp.streamable_http_app(
        stateless_http=True, json_response=True,
        max_request_body_size=32768, transport_security=TRANSPORT_SECURITY,
    )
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
            if channel == "mcp" and status == 405 and request.method == "GET":
                # GET is a legal 405 for a stateless Streamable HTTP server,
                # not a broken estimate; tell human/integration probes what to do.
                return JSONResponse({"detail": "WEOS MCP uses Streamable HTTP POST. Use server/discover for modern clients or initialize for legacy clients.",
                                     "endpoint": "/mcp", "supportedProtocolVersions": list(SUPPORTED_VERSIONS)},
                                    405, headers={"Allow": "POST", "Cache-Control": "no-store"})
            return response
        finally:
            usage.record(channel, "transport", request.state.public_transport_kind, "all", outcome, monotonic() - started, reason=reason)
            usage.REQUEST_SOURCE.reset(source)
            usage.REQUEST_PLATFORM.reset(platform)

    async def _mcp_transport_reason(request,status):
        """Classify only observed HTTP rejection conditions.

        The SDK validates content type, host/origin, Accept and the JSON-RPC
        envelope; modern requests also require matching routing metadata. No response text, JSON-RPC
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
        if status==404 and request.method=="POST":
            try:
                body=await request.json()
                method=body.get("method") if isinstance(body,dict) else None
                if method not in {"resources/read","prompts/get","completion/complete"}:
                    return "mcp_unknown_method"
            except (TypeError,ValueError):
                pass
        if status!=400 or request.method!="POST": return usage.http_reason(status)
        content_type=request.headers.get("content-type","")
        if not content_type.lower().startswith("application/json"): return "mcp_invalid_content_type"
        try:
            body=await request.json()
        except (ValueError,TypeError):
            return "mcp_json_parse_error"
        try:
            from mcp.types import JSONRPCMessage
            TypeAdapter(JSONRPCMessage).validate_python(body)
        except ValidationError:
            return "mcp_invalid_jsonrpc"
        except Exception:
            return "invalid_request"
        try:
            version = request.headers.get("mcp-protocol-version")
            if version is not None and version not in HANDSHAKE_PROTOCOL_VERSIONS:
                if find_duplicated_routing_header(request.headers.items()):
                    return "mcp_header_mismatch"
                verdict = classify_inbound_request(body, headers=request.headers)
                if isinstance(verdict, InboundLadderRejection):
                    if verdict.code == UNSUPPORTED_PROTOCOL_VERSION:
                        return "mcp_unsupported_protocol"
                    if verdict.code == HEADER_MISMATCH:
                        return "mcp_header_mismatch"
                    if verdict.code == INVALID_PARAMS:
                        # Older clients sometimes send an unsupported header
                        # without a modern envelope; do not call it a valid
                        # negotiation or falsely label supported versions.
                        return "mcp_unsupported_protocol" if version not in SUPPORTED_VERSIONS else "mcp_missing_metadata"
        except Exception:
            pass
        return "invalid_request"

    async def _protect(request, call_next, path):
        if path == "/mcp" or path.startswith("/api/public/v1/"):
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
                    elif method in ("server/discover","tools/list","resources/list","prompts/list","resources/templates/list"):
                        request.state.public_transport_kind = "mcp_discovery"
                    elif method == "tools/call":
                        request.state.public_transport_kind = "mcp_tool_call"
                    elif method in ("notifications/initialized", "notifications/cancelled", "ping"):
                        request.state.public_transport_kind = "mcp_notification"
                    # Modern clientInfo is explicitly self-reported on each
                    # request; it is not an authenticated identity.
                    if isinstance(body, dict):
                        params = body.get("params")
                        meta = params.get("_meta") if isinstance(params, dict) else None
                        modern_info = meta.get(CLIENT_INFO_META_KEY) if isinstance(meta, dict) else None
                        if isinstance(modern_info, dict):
                            reported = usage.client_label(modern_info.get("name"), explicit=True)
                            if reported != "Unknown":
                                label = reported
                                version = usage.client_version(modern_info.get("version"), label)
                            declaration = usage.client_platform(modern_info.get("platform"))
                            if declaration != "Unknown":
                                usage.REQUEST_PLATFORM.set(declaration)
                except (ValueError, TypeError):
                    pass
            usage.REQUEST_SOURCE.set((traffic, label, version))
            request.scope["headers"] = [(k, v) for k, v in request.scope["headers"]
                                        if k.lower() not in (b"cookie", b"x-weos-session", b"authorization", b"x-weos-test-token", b"x-weos-external-token", b"x-weos-client", b"x-weos-client-version", b"x-weos-client-platform")]
        return await call_next(request)
