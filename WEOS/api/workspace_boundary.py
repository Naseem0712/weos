"""Explicit anonymous API surface; new workspace routes are private by default.

Customer scan routes have their separate OTP/share authorization in server.py.
Public calculators are intentionally narrow adapters, never raw engines.
"""
PUBLIC_READ = frozenset({
    "/api/version", "/api/health", "/api/company",
    "/api/products", "/api/sections", "/api/finishes",
    "/api/glass/cart-options", "/api/hardware/categories", "/api/hardware/library",
    "/api/railing/materials/options", "/api/shower/partition-glass",
    "/api/public/woodenmax/window-options", "/api/public/woodenmax/telescopic-options",
    "/api/public/v1/products", "/api/public/v1/configurations",
})
PUBLIC_POST = frozenset({
    "/api/company/workspace/open", "/api/company/workspace/logout",
    "/api/company/workspace/pin-reset/request", "/api/company/workspace/pin-reset/confirm",
    "/api/company/workspace/signup/request", "/api/company/workspace/signup/confirm",
    "/api/company/workspace/signup/code/request", "/api/company/workspace/signup/code/confirm",
    "/api/company/workspace/signup/link/request", "/api/company/workspace/signup/link/confirm",
    "/api/cutlist/demo", "/api/public/package-quote",
    "/api/public/woodenmax/domal-preview", "/api/public/woodenmax/window-preview",
    "/api/public/woodenmax/minimul-preview", "/api/public/woodenmax/gate-preview",
    "/api/public/woodenmax/swing-estimate", "/api/public/woodenmax/cnc-louver-estimate",
    "/api/public/woodenmax/louver-gate-estimate", "/api/public/woodenmax/telescopic-preview",
    "/api/public/v1/estimate", "/api/public/v1/validate", "/api/public/v1/compare",
    "/api/public/v1/marketing-preview",
})


def is_public_api(method: str, path: str) -> bool:
    if not path.startswith("/api/"):
        return True
    if path.startswith("/api/public/quote/"):
        # Existing customer OTP/share gate applies before handlers.
        return True
    if path in {"/api/platform/usage", "/api/platform/public-tool-usage", "/api/platform/public-tool-test-token",
                "/api/platform/public-tool-report", "/api/platform/public-tool-report/export",
                "/api/platform/vendors", "/api/platform/vendor-guide",
                "/api/platform/vendor-recovery/lookup", "/api/platform/vendor-recovery/send",
                "/api/platform/vendor-guide/send", "/api/platform/vendors/action"}:
        # Existing platform owner guard denies all unauthenticated/tenant sessions
        # with 404. Keep its non-disclosure behavior, without exempting future routes.
        return True
    if method in {"GET", "HEAD"}:
        gallery_prefix="/api/public/woodenmax/telescopic-gallery/"
        # Static public gallery only, single preset ID. The route validates the
        # name against its fixed catalogue and never accepts a filesystem path.
        if path.startswith(gallery_prefix):
            name=path[len(gallery_prefix):]
            return bool(name) and len(name)<=32 and all(c in "abcdefghijklmnopqrstuvwxyz0123456789-" for c in name)
        return (path in PUBLIC_READ or path.startswith("/api/sections/")
                or path.startswith("/api/public/package-quote/") and path != "/api/public/package-quote/save")
    if method == "POST":
        return path in PUBLIC_POST
    return method == "OPTIONS"  # CORS preflight, not an API data operation.


def scalar_metadata(data, keys):
    """Project selected scalar metadata fields, never copy arbitrary nested payloads."""
    return {k: data[k] for k in keys if k in data and
            (data[k] is None or isinstance(data[k], (str, int, float, bool)))}


GLASS_FIELDS = ("id", "name", "label", "display_label", "specLine", "makeup", "thicknessMm",
                "overallMm", "glass1Mm", "glass2Mm", "glass3Mm", "airGapMm", "pvbMm",
                "colour", "toughened", "argon", "fillGas")
HARDWARE_FIELDS = ("id", "name", "label", "category", "type", "perBasis", "basis",
                   "capacityKg", "maxWeightKg", "weightCapacityKg", "size", "finish", "colour")
FINISH_FIELDS = ("id", "name", "label", "kind", "family", "hex", "apply")
