"""Normalize the public www alias and block Railway-generated URLs."""

from starlette.responses import PlainTextResponse, RedirectResponse


_CANONICAL_ORIGIN = b"https://weos.allukraft.com"
_WWW_ALIAS = "www.weos.allukraft.com"


class BlockRailwayDomainsMiddleware:
    """Reject generated public domains before routes, static files, and CORS.

    Use the actual Host header, never client-supplied X-Forwarded-Host.
    Only the exact www alias redirects; the primary host and health checks are unaffected.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            hosts = [
                value.decode("latin-1").split(":", 1)[0].lower().rstrip(".")
                for key, value in scope.get("headers", [])
                if key.lower() == b"host"
            ]
            if any(host.endswith(".up.railway.app") for host in hosts):
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                else:
                    response = PlainTextResponse(
                        "Forbidden",
                        status_code=403,
                        headers={
                            "X-Robots-Tag": "noindex, nofollow, noarchive",
                            "Cache-Control": "no-store",
                        },
                    )
                    await response(scope, receive, send)
                return
            if _WWW_ALIAS in hosts:
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                    return
                path = scope.get("raw_path") or scope["path"].encode("utf-8")
                if path == b"/":
                    path = b"/cutlist"
                query = scope.get("query_string", b"")
                target = _CANONICAL_ORIGIN + path + (b"?" + query if query else b"")
                await RedirectResponse(target.decode("latin-1"), status_code=308)(scope, receive, send)
                return
        await self.app(scope, receive, send)
