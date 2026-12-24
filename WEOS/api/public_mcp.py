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
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from WEOS.factory import tenant_catalogue
from WEOS.factory.woodenmax_window_preview import (
    FINDER_PAGE, SLIDING_LAYOUTS, locked_window_preview,
)

HOSTS = ["weos.allukraft.com", "www.weos.allukraft.com"]
mcp = FastMCP("WEOS", stateless_http=True, json_response=True,
              max_request_body_size=32768,
              transport_security=TransportSecuritySettings(
                  enable_dns_rebinding_protection=True,
                  allowed_hosts=HOSTS + [h + ":443" for h in HOSTS] + ["localhost:*", "127.0.0.1:*"],
                  allowed_origins=["https://" + h for h in HOSTS]))
READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
Product = Literal["c40", "c50", "s25", "domal27", "s29", "gulf35", "minimal",
                  "telescopic", "shower16x45", "shower_frameless"]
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


@mcp.tool(annotations=READ)
def get_products() -> dict[str, object]:
    """List WEOS public product IDs and tiers. Null means tier not assigned."""
    return {"products": [{"product": k, "family": v[0], "tier": v[1], "series": v[2]}
                         for k, v in PRODUCTS.items()]}


@mcp.tool(annotations=READ)
def get_configurations(product: Product) -> dict[str, object]:
    """Get layout codes, finishes and glazing choices before estimating. First layout is default."""
    family, tier, series = PRODUCTS[product]
    finishes = ["black", "white", "black_texture", "oak", "teak", "walnut"]
    if family == "telescopic":
        from WEOS.factory.woodenmax_telescopic import telescopic_public_options
        data = telescopic_public_options()
        choices = [g["id"] for g in data["glasses"]]
        return {"product": product, "layouts": LAYOUTS, "glass": choices,
                "defaultGlass": data["defaults"]["glass"], "limits": data["limits"],
                "finishes": ["matt_black", "brush_gold", "rose_gold"], "area": "Hyderabad"}
    if family == "shower":
        return {"product": product, "layouts": ["hinged", "sliding"], "geometryOnly": True,
                "glass": ["10mm_toughened"] if product.endswith("frameless") else ["8mm_toughened"]}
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


def compute(req):
    product = req.product
    family, _, series = PRODUCTS[product]
    w, h, qty = req.width_mm, req.height_mm, req.qty
    options = get_configurations(product)
    layout = req.layout if req.layout is not None else options["layouts"][0]
    glass = req.glass if req.glass is not None else options.get("defaultGlass", options["glass"][0])
    finish = req.finish if req.finish is not None else options.get("finishes", [None])[0]
    if layout not in options["layouts"] or glass not in options["glass"] or finish not in options.get("finishes", [None]):
        raise ValueError("Unsupported options")
    out = dict(product=product, width_mm=w, height_mm=h, qty=qty, glass=glass, finish=finish,
               layout=layout, area_sqft=round(w*h*qty/92903.04, 3))
    if family == "shower":
        from WEOS.factory.shower_engine import compute_shower
        if not (600 <= w <= 3000 and 1000 <= h <= 3000):
            raise ValueError("Review size")
        q = compute_shower(dict(widthMm=w, heightMm=h, operation=layout, shape="straight",
                                frameKind="frameless" if product.endswith("frameless") else "profile",
                                glassThicknessMm=int(glass.split("mm")[0])))
        return dict(out, status="HOLD", reason="Layout only. Public shower pricing requires review.",
                    panels_per_unit={k: q[k] for k in ("fixCount", "slideCount", "openableCount")})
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
    async with slots:
        token = tenant_catalogue.vendor_gst.set(None)
        try:
            return await run_in_threadpool(compute, req)
        except ValueError:
            return {"product": req.product, "status": "HOLD", "reason": "Check size and configuration against available options."}
        except Exception:
            return {"product": req.product, "status": "HOLD", "reason": "Public estimate unavailable. Request review."}
        finally:
            tenant_catalogue.vendor_gst.reset(token)


@mcp.tool(annotations=READ)
async def calculate_estimate(request: Request) -> dict[str, object]:
    """Indicative selling estimate in INR before GST, not a final sale or purchase costs. Dimensions in mm. Report defaults and HOLD as returned; confirm service coverage and installation availability separately."""
    return await evaluate(request)


@mcp.tool(annotations=READ)
async def validate_configuration(request: Request) -> dict[str, object]:
    """Check availability of a public estimate. This does not approve fabrication."""
    result = await evaluate(request)
    return {k: v for k, v in result.items() if k not in ("unit_before_gst", "total_before_gst")}


@mcp.tool(annotations=READ)
async def compare_products(requests: Annotated[list[Request], Field(min_length=2, max_length=4)]) -> dict[str, object]:
    """Compare 2–4 WEOS indicative selling estimates. Mention differences in scope, glazing, layouts and unconfirmed installation availability."""
    if not 2 <= len(requests) <= 4:
        raise ValueError("Compare requires 2 to 4 configurations.")
    return {"results": [await evaluate(req) for req in requests]}


router = APIRouter(prefix="/api/public/v1")
router.get("/products")(get_products)
router.get("/configurations")(get_configurations)
router.post("/estimate")(calculate_estimate)
router.post("/validate")(validate_configuration)


class Comparison(BaseModel):
    requests: Annotated[list[Request], Field(min_length=2, max_length=4)]


@router.post("/compare")
async def compare(body: Comparison):
    return await compare_products(body.requests)


def install(app):
    from collections import OrderedDict
    buckets = OrderedDict()
    transport = mcp.streamable_http_app()
    original = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(application):
        async with original(application) as state, mcp.session_manager.run():
            yield state

    app.router.lifespan_context = lifespan
    app.router.routes.extend(transport.routes)
    app.include_router(router)

    @app.middleware("http")
    async def protect_public_tools(request, call_next):
        path = request.url.path.rstrip("/")
        if path == "/mcp" or path.startswith("/api/public/v1/"):
            if request.method == "GET" and path == "/mcp":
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
            request.scope["headers"] = [(k, v) for k, v in request.scope["headers"]
                                        if k.lower() not in (b"cookie", b"x-weos-session", b"authorization")]
        return await call_next(request)
