"""Public documentation for the anonymous WEOS ChatGPT plugin.

Static, read-only, no company workspace lookup or contact intake. The support
link points to the existing, independently hosted WEOS enquiry form.
"""
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, PlainTextResponse

router = APIRouter(include_in_schema=False)
SITE = Path(__file__).resolve().parents[1] / "website" / "plugin"
_HEADERS = {
    "Cache-Control": "public, max-age=300",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'none'; img-src 'self'; style-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
}


def _page(name: str) -> FileResponse:
    return FileResponse(SITE / name, media_type="text/html", headers=_HEADERS)


@router.get("/plugin")
def plugin_home():
    return _page("index.html")


@router.get("/plugin/support")
def plugin_support():
    return _page("support.html")


@router.get("/plugin/privacy")
def plugin_privacy():
    return _page("privacy.html")


@router.get("/plugin/terms")
def plugin_terms():
    return _page("terms.html")


@router.get("/plugin/style.css")
def plugin_css():
    return FileResponse(SITE / "style.css", media_type="text/css", headers=_HEADERS)


@router.get("/plugin/logo.png")
def plugin_logo():
    return FileResponse(SITE / "logo.png", media_type="image/png", headers=_HEADERS)


@router.get("/.well-known/mcp-registry-auth")
def mcp_registry_identity():
    # This is the public verification key only. The private signing key remains
    # offline, outside the server and source repository.
    return PlainTextResponse(
        (SITE / "mcp-registry-auth").read_text(encoding="ascii"),
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )
