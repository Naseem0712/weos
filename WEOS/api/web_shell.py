"""Serve the V1 shell separately from its public, content-versioned script."""

from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import re

from fastapi import Request
from fastapi.responses import HTMLResponse, Response


@lru_cache(maxsize=1)
def _prepare(index: Path, mtime_ns: int, size: int, motion_mtime: int | None = None, room_mtime: int | None = None):
    original = index.read_text(encoding="utf-8")
    if motion_mtime is not None:
        motion = index.with_name("cutlist-slide-demo.js")
        version = sha256(motion.read_bytes()).hexdigest()[:12]
        original = re.sub(r"/static/cutlist-slide-demo\.js(?:\?v=[^\" ]*)?(?=\")",
                          f"/static/cutlist-slide-demo.js?v={version}", original, count=1)
    if room_mtime is not None:
        room = index.with_name("room-view.js")
        version = sha256(room.read_bytes()).hexdigest()[:12]
        original = re.sub(r"/static/room-view\.js(?:\?v=[^\" ]*)?(?=\")",
                          f"/static/room-view.js?v={version}", original, count=1)
    front, start, rest = original.partition("\n<script>\n")
    script, end, tail = rest.rpartition("\n</script>")
    if not (start and end and tail.strip() == "</body>\n</html>"):
        # Keep the original page functional if its template layout changes.
        return original, None, None, '"' + sha256(original.encode()).hexdigest() + '"', {}
    # Classic scripts share the existing application's lexical scope. Each optional
    # view is served under the exact same content revision to avoid mixing releases.
    library_marker = "\n/* ── Admin Product Library ── */\n"
    template_marker = "\n/* ── Template Designer ── */\n"
    optional_end = "\nif ($('btnFxWeight'))"
    leading, start, tail_script = script.partition(library_marker)
    library, middle, tail_script = tail_script.partition(template_marker)
    templates, end_optional, rest_script = tail_script.partition(optional_end)
    bundles = {}
    if start and middle and end_optional:
        bundles = {
            "library": (start + library).encode("utf-8"),
            "templates": (middle + templates).encode("utf-8"),
        }
        fingerprint = ",".join(sha256(chunk).hexdigest() for chunk in bundles.values())
        script = leading + end_optional + rest_script + "\n// Tool bundle hashes: " + fingerprint + "\n"
    js = script.encode("utf-8")
    revision = sha256(js).hexdigest()
    # A missing bundle (for example during a deploy) should show a useful message
    # rather than leaving the initial loading panel on screen indefinitely.
    script_tag = (
        f'<script defer src="/weos-app/{revision}.js" onerror="'
        "const hint = () => { const text = document.getElementById('workspaceStartupText'); "
        "if (text) text.textContent = 'CutList could not load. Refresh this tab to try again.'; "
        "const panel = document.getElementById('workspaceStartupNotice'); "
        "if (panel) panel.classList.remove('hidden'); }; "
        "if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', hint, {once:true}); "
        'else hint();"></script>'
    )
    html = front.replace("</head>", script_tag + "\n</head>", 1) + tail
    etag = '"' + sha256(html.encode()).hexdigest() + '"'
    return html, revision, js, etag, bundles


def _prepared_assets(index: Path):
    stats = index.stat()
    motion = index.with_name("cutlist-slide-demo.js")
    motion_mtime = motion.stat().st_mtime_ns if motion.is_file() else None
    room = index.with_name("room-view.js")
    room_mtime = room.stat().st_mtime_ns if room.is_file() else None
    return _prepare(index, stats.st_mtime_ns, stats.st_size, motion_mtime, room_mtime)


def _assets(index: Path):
    return _prepared_assets(index)[:4]


def serve_index(index: Path, request: Request) -> Response:
    if not index.is_file():
        return HTMLResponse("<h1>CutList</h1><p>UI missing.</p>", status_code=503)
    html, _, _, etag = _assets(index)
    headers = {"ETag": etag, "Cache-Control": "private, no-cache"}
    requested = {part.strip().removeprefix("W/") for part in request.headers.get("if-none-match", "").split(",")}
    if etag in requested or "*" in requested:
        return Response(status_code=304, headers=headers)
    return HTMLResponse(html, headers=headers)


def serve_script(index: Path, revision: str) -> Response:
    if index.is_file():
        _, current, js, _, bundles = _prepared_assets(index)
        base, separator, chunk = revision.partition("-")
        payload = bundles.get(chunk) if separator else js
        if payload is not None and base == current:
            return Response(payload, media_type="application/javascript", headers={
                "Cache-Control": "public, max-age=31536000, immutable",
                "X-Content-Type-Options": "nosniff",
            })
    return Response(status_code=404, headers={"Cache-Control": "no-store"})
