"""Anonymous public tool statistics: bounded hourly counters, not request logs."""
from __future__ import annotations

import logging
import hashlib
import re
import secrets
from time import time
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from threading import Lock
from time import monotonic

from WEOS.factory.platform_usage import IST

RETENTION_DAYS = 90
FLUSH_SECONDS = 30
MAX_BUCKETS = 5000
TOOLS = frozenset({"get_products", "get_configurations", "calculate_estimate",
                   "validate_configuration", "compare_products", "marketing_preview", "unknown", "transport", "mcp_handshake", "mcp_discovery", "mcp_tool_call", "mcp_notification", "mcp_other"})
PRODUCTS = frozenset({"c40", "c50", "s25", "domal27", "s29", "gulf35", "minimal",
                      "telescopic", "shower16x45", "shower_frameless", "folding", "glass_partition",
                      "railing", "staircase", "aluminium_louver", "iron_gate", "iron_grill",
                      "cladding", "pergola", "skylight", "ventilator", "all"})
OUTCOMES = frozenset({"success", "hold", "error", "rejected", "rate_limited"})
TRAFFIC = frozenset({"internal", "external", "unknown"})
CLIENTS = frozenset({"ChatGPT", "Claude", "Codex", "Claude Code", "Cursor", "VS Code", "Gemini",
                     "MCP Inspector", "Windsurf", "Cline", "WEOS website", "Other", "Unknown"})
REASONS = frozenset({"none", "unspecified", "historical_unknown", "shower_price_review",
                     "no_public_price", "unsupported_configuration", "native_preview_unavailable",
                     "unsupported_layout","unsupported_glass","unsupported_finish","unsupported_dimensions","native_layout_mismatch","native_handing_mismatch","series_catalogue_missing","catalogue_components_missing","glass_tariff_missing","design_validation_pending","fan_package_missing","louver_package_missing",
                     "native_engine_error", "multiple_reasons", "clarification_required", "invalid_tool_arguments", "unknown_tool",
                     "method_not_allowed", "body_size", "rate_limit", "invalid_test_token",
                     "invalid_request", "unsupported_media", "not_found", "access_denied", "http_rejected",
                     "server_error", "tool_error", "mcp_invalid_content_type",
                     "mcp_json_parse_error", "mcp_invalid_jsonrpc", "mcp_unsupported_protocol",
                     "mcp_get_post_only", "mcp_method_not_supported", "mcp_no_session_termination",
                     "mcp_not_acceptable", "mcp_origin_rejected", "mcp_host_rejected", "mcp_header_mismatch", "mcp_missing_metadata", "mcp_unknown_method"})
PLATFORMS = frozenset({"Windows", "macOS", "Linux", "Android", "iOS", "Web", "Unknown"})
REQUEST_SOURCE = ContextVar("public_tool_request_source", default=("unknown", "Unknown", ""))
REQUEST_PLATFORM = ContextVar("public_tool_request_platform", default="Unknown")
SCOPE = ContextVar("public_tool_usage_scope", default=None)
_log = logging.getLogger(__name__)
_lock = Lock()
_flush_lock = Lock()
_pending = {}
_pruned_day = None


def day(now=None):
    return (now or datetime.now(timezone.utc)).astimezone(IST).date().isoformat()


def cutoff(today):
    return (datetime.fromisoformat(today).date() - timedelta(days=RETENTION_DAYS - 1)).isoformat()


def client_label(value, *, explicit=False):
    """Only recognized app names, never raw client-provided strings or versions."""
    if not isinstance(value, str) or len(value) > 128:
        return "Unknown"
    name = value.strip().casefold()
    aliases = {"chatgpt": "ChatGPT", "openai chatgpt": "ChatGPT", "chatgpt desktop": "ChatGPT",
               "claude": "Claude", "claude desktop": "Claude", "claude-ai": "Claude",
               "claude code": "Claude Code", "claude-code": "Claude Code", "codex": "Codex",
               "codex-cli": "Codex", "cursor": "Cursor", "vscode": "VS Code", "vs code": "VS Code",
               "visual studio code": "VS Code", "gemini": "Gemini", "gemini-cli": "Gemini",
               "mcp inspector": "MCP Inspector", "mcp-inspector": "MCP Inspector",
               "windsurf": "Windsurf", "cline": "Cline", "weos website": "WEOS website"}
    if name in aliases:
        return aliases[name]
    # Match standard product/version user agents only, without retaining the version.
    match = re.fullmatch(r"([a-z][a-z0-9 -]{0,32})/[0-9][a-z0-9.+_-]{0,40}", name)
    label = aliases.get(match.group(1), "Unknown") if match else "Unknown"
    # Only a supplied clientInfo/header earns the generic Other category.
    # Never retain arbitrary unrecognized client names or their versions.
    return "Other" if explicit and name and label == "Unknown" else label


def client_version(value, label):
    # Numeric release versions only; no arbitrary client text or build metadata.
    if label in {"Other", "Unknown"} or not isinstance(value, str) or len(value) > 16:
        return ""
    return value if re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,3}){0,2}", value) else ""


def client_platform(declared=None, user_agent=None):
    """Return broad platform labels, never retain the declaration or raw UA.

    Explicit and UA labels remain self-reported hints, not verified identity.
    No full OS/browser version, device model, fingerprint or IP is collected.
    """
    aliases = {"windows":"Windows", "win32":"Windows", "win64":"Windows",
               "mac":"macOS", "macos":"macOS", "darwin":"macOS", "mac os":"macOS",
               "linux":"Linux", "android":"Android", "ios":"iOS", "ipados":"iOS",
               "iphone":"iOS", "ipad":"iOS", "web":"Web", "browser":"Web"}
    if isinstance(declared, str) and len(declared) <= 32:
        label = aliases.get(declared.strip().casefold())
        if label: return label
    if not isinstance(user_agent, str) or len(user_agent) > 512:
        return "Unknown"
    ua = user_agent.casefold()
    if re.search(r"(?<![a-z])(?:iphone|ipad|ipod|ios)(?![a-z])", ua): return "iOS"
    if re.search(r"(?<![a-z])android(?![a-z])", ua): return "Android"
    if "windows nt" in ua or re.search(r"(?<![a-z])windows(?![a-z])", ua): return "Windows"
    if "macintosh" in ua or "mac os x" in ua or re.search(r"(?<![a-z])(?:macos|darwin)(?![a-z])", ua): return "macOS"
    if re.search(r"(?<![a-z])linux(?![a-z])", ua): return "Linux"
    return "Unknown"


def issue_test_credential(kind="internal"):
    """Called only after verified platform owner authentication. One-hour scope."""
    from sqlalchemy import delete
    from WEOS.db.engine import init_db, session_scope
    from WEOS.db.models import PublicToolTestCredential as M
    if not init_db().get("ok"):
        raise RuntimeError("Test credential storage unavailable")
    if kind not in ("internal", "external"):
        raise ValueError("Invalid credential type")
    token = secrets.token_urlsafe(32)
    now = int(time())
    with session_scope() as session:
        session.execute(delete(M).where(M.expires <= now))
        session.add(M(digest=hashlib.sha256(token.encode()).hexdigest(), kind=kind, expires=now + 3600))
    return {"token": token, "expiresInSeconds": 3600, "header": "X-WEOS-Test-Token" if kind=="internal" else "X-WEOS-External-Token", "traffic": kind}


def valid_test_credential(token, kind="internal"):
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        return False
    from WEOS.db.engine import init_db, session_scope
    from WEOS.db.models import PublicToolTestCredential as M
    if not init_db().get("ok"):
        return False
    with session_scope() as session:
        row = session.get(M, hashlib.sha256(token.encode()).hexdigest())
        return bool(row and row.kind == kind and row.expires > int(time()))


def record(channel, level, tool, product, outcome, elapsed, *, now=None, reason="none"):

    """Only fixed labels, a date and aggregate integer counters enter telemetry."""
    if channel not in ("mcp", "rest") or level not in ("transport", "tool", "product"):
        return
    if tool not in TOOLS or product not in PRODUCTS or outcome not in OUTCOMES:
        return
    at = (now or datetime.now(timezone.utc)).astimezone(IST)
    traffic, client, version = REQUEST_SOURCE.get()
    if traffic not in TRAFFIC or client not in CLIENTS:
        traffic, client, version = "unknown", "Unknown", ""
    if outcome == "success":
        reason = "none"
    elif reason not in REASONS or reason == "none":
        reason = "unspecified"
    platform = REQUEST_PLATFORM.get() if level in {"transport", "tool"} else "Unknown"
    if platform not in PLATFORMS: platform = "Unknown"
    key = (at.date().isoformat(), at.hour, channel, level, tool, product, outcome, traffic, client, client_version(version, client), reason, platform)
    ms = min(300_000, max(0, round(elapsed * 1000)))
    with _lock:
        if key not in _pending and len(_pending) >= MAX_BUCKETS:
            return
        count, total, last, first = _pending.get(key, (0, 0, 0, int(at.timestamp())))
        _pending[key] = (count + 1, total + ms, max(last, int(at.timestamp())), min(first, int(at.timestamp())))


def result_outcome(result):
    if isinstance(result, tuple) and len(result) == 2:
        result = result[1]
    if not isinstance(result, dict):
        return "success"
    if isinstance(result.get("results"), list):
        statuses = [result_outcome(item) for item in result["results"]]
        return "error" if "error" in statuses else "hold" if "hold" in statuses else "success"
    if result.get("status") == "HOLD":
        return "error" if result.get("reason") in ("Public estimate unavailable. Request review.", "native_engine_error") else "hold"
    return "success"


def result_reason(result):
    if isinstance(result, tuple) and len(result) == 2:
        result = result[1]
    if not isinstance(result, dict):
        return "unspecified"
    if isinstance(result.get("results"), list):
        reasons = {result_reason(item) for item in result["results"] if result_outcome(item) != "success"}
        return next(iter(reasons)) if len(reasons) == 1 else "multiple_reasons" if reasons else "none"
    if result.get("status") != "HOLD":
        return "none"
    reason = result.get("reason")
    mapping = {"Layout only. Public shower pricing requires review.": "shower_price_review",
               "No verified public estimate for this selection.": "no_public_price",
               "Check size and configuration against available options.": "unsupported_configuration",
               "Public estimate unavailable. Request review.": "native_engine_error",
               "native_engine_error": "native_engine_error",
               "shower_price_review": "shower_price_review",
               "no_public_price": "no_public_price",
               "unsupported_configuration": "unsupported_configuration",
               "native_preview_unavailable": "native_preview_unavailable",
               "clarification_required": "clarification_required"}
    if isinstance(reason,str) and reason in REASONS: return reason
    return mapping.get(reason, "unspecified") if isinstance(reason, str) else "unspecified"


def http_reason(status):
    return {400:"invalid_request", 401:"access_denied", 403:"access_denied", 404:"not_found",
            405:"method_not_allowed", 413:"body_size", 415:"unsupported_media",
            422:"invalid_tool_arguments", 429:"rate_limit"}.get(status, "server_error" if status >= 500 else "http_rejected")


def product_result(product, outcome, started, reason="none"):
    scope = SCOPE.get()
    if scope and product in PRODUCTS and product != "all":
        record(scope[0], "product", scope[1], product, outcome, monotonic() - started, reason=reason)


def _persist(rows, today, *, prune):
    from sqlalchemy import delete, case
    from WEOS.db.engine import init_db, session_scope
    from WEOS.db.models import PublicToolDaily as Legacy, PublicToolHourly as M, PublicToolPlatformHourly as P

    if not init_db().get("ok"):
        raise RuntimeError("Usage database unavailable")
    earliest = cutoff(today)
    with session_scope() as s:
        dialect = s.get_bind().dialect.name
        if dialect == "postgresql":
            from sqlalchemy.dialects.postgresql import insert
        elif dialect == "sqlite":
            from sqlalchemy.dialects.sqlite import insert
        else:
            raise RuntimeError("Unsupported usage database")
        if prune:
            s.execute(delete(M).where(M.date < earliest))
            s.execute(delete(Legacy).where(Legacy.date < earliest))
            s.execute(delete(P).where(P.date < earliest))
            from WEOS.db.models import PublicToolTestCredential
            s.execute(delete(PublicToolTestCredential).where(PublicToolTestCredential.expires <= int(time())))
        # Canonical aggregate remains keyed by its original columns; collapse
        # platform variants before updating. Supplemental table is a separate
        # reporting dimension, *not* additional requests or users.
        canon, platform_rows = {}, {}
        for k, (count,total,last,first) in rows.items():
            if not earliest <= k[0] <= today: continue
            key=k[:11]
            a,b,c,d=canon.get(key,(0,0,last,first))
            canon[key]=(a+count,b+total,max(c,last),min(d,first))
            if k[3] in {"transport","tool"}:
                pk=(k[0],k[1],k[2],k[3],k[4],k[6],k[7],k[8],k[9],k[11])
                a,b=platform_rows.get(pk,(0,0))
                platform_rows[pk]=(a+count,b+total)
        # Sort locking order across workers and bound each SQL statement.
        values = [dict(date=k[0], hour=k[1], channel=k[2], level=k[3], tool=k[4], product=k[5],
                       outcome=k[6], traffic=k[7], client=k[8], client_version=k[9], reason=k[10], count=v[0], elapsed_ms=v[1], last_at=v[2], first_at=v[3])
                  for k, v in sorted(canon.items())]
        for offset in range(0, len(values), 100):
            query = insert(M).values(values[offset:offset + 100])
            s.execute(query.on_conflict_do_update(
                index_elements=["date", "hour", "channel", "level", "tool", "product", "outcome", "traffic", "client", "client_version", "reason"],
                set_={"count": M.count + query.excluded.count,
                      "elapsed_ms": M.elapsed_ms + query.excluded.elapsed_ms,
                      "last_at": case((M.last_at >= query.excluded.last_at, M.last_at), else_=query.excluded.last_at),
                      # Null means earlier events had no exact first time. Never invent it.
                      "first_at": case((M.first_at.is_(None), None), (M.first_at <= query.excluded.first_at, M.first_at), else_=query.excluded.first_at)}))
        platform_values=[dict(date=k[0],hour=k[1],channel=k[2],level=k[3],tool=k[4],outcome=k[5],
                              traffic=k[6],client=k[7],client_version=k[8],platform=k[9],count=v[0],elapsed_ms=v[1])
                         for k,v in sorted(platform_rows.items())]
        for offset in range(0,len(platform_values),100):
            query=insert(P).values(platform_values[offset:offset+100])
            s.execute(query.on_conflict_do_update(
                index_elements=["date","hour","channel","level","tool","outcome","traffic","client","client_version","platform"],
                set_={"count":P.count+query.excluded.count,"elapsed_ms":P.elapsed_ms+query.excluded.elapsed_ms}))


def flush(*, now=None):
    """Best-effort bulk flush. No database I/O occurs on a public request."""
    global _pruned_day
    if not _flush_lock.acquire(blocking=False):
        return
    try:
        today = day(now)
        with _lock:
            rows = dict(_pending)
            _pending.clear()
        if not rows and _pruned_day == today:
            return
        try:
            _persist(rows, today, prune=_pruned_day != today)
            _pruned_day = today
        except Exception:
            # Never emit exception payloads or any request data to telemetry logs.
            _log.warning("Public tool daily aggregate flush unavailable.")
            earliest = cutoff(today)
            with _lock:
                for key, (count, total, last, first) in rows.items():
                    if key[0] < earliest or (key not in _pending and len(_pending) >= MAX_BUCKETS):
                        continue
                    a, b, c, d = _pending.get(key, (0, 0, 0, first))
                    _pending[key] = (a + count, b + total, max(c, last), min(d, first))
    finally:
        _flush_lock.release()


def summary(*, now=None, days=30):
    from sqlalchemy import select, func
    from WEOS.db.engine import init_db, session_scope
    from WEOS.db.models import PublicToolDaily as Legacy, PublicToolHourly as M
    if not init_db().get("ok"):
        raise RuntimeError("Usage database unavailable")
    today = day(now)
    days = max(1, min(RETENTION_DAYS, days))
    start = (datetime.fromisoformat(today).date() - timedelta(days=days - 1)).isoformat()
    with session_scope() as s:
        # Aggregate daily for the long-range report; only the most recent two
        # calendar days carry hourly detail. Legacy observations have no hour.
        fields = [M.date, M.channel, M.level, M.tool, M.product, M.outcome, M.traffic, M.client, M.client_version, M.reason]
        rows = s.execute(select(*fields, func.sum(M.count), func.sum(M.elapsed_ms), func.max(M.last_at))
                         .where(M.date >= start, M.date <= today).group_by(*fields)
                         .order_by(M.date.desc())).all()
        data = [dict(zip(("date","channel","level","tool","product","outcome","traffic","client","clientVersion","reason"), r[:10]),
                     calls=r[10], averageMs=round(r[11]/r[10]) if r[10] else None, lastCallIst=datetime.fromtimestamp(r[12],IST).isoformat()) for r in rows]
        olds = s.scalars(select(Legacy).where(Legacy.date >= start, Legacy.date <= today))
        data.extend(dict(date=r.date, channel=r.channel, level=r.level, tool=r.tool,
                     product=r.product, outcome=r.outcome, traffic="unknown", client="Unknown", clientVersion="", lastCallIst=None,
                     reason="none" if r.outcome=="success" else "historical_unknown",
                     calls=r.count, averageMs=round(r.elapsed_ms/r.count) if r.count else None) for r in olds)
        hour_start = max(start, (datetime.fromisoformat(today).date()-timedelta(days=1)).isoformat())
        hour_fields = [M.date,M.hour,M.channel,M.level,M.traffic,M.tool]
        hours = s.execute(select(*hour_fields,func.sum(M.count)).where(M.date>=hour_start,M.date<=today,
                          M.level.in_(("transport","tool"))).group_by(*hour_fields)
                          .order_by(M.date.desc(),M.hour.desc())).all()
        hourly = [dict(date=r[0],hour=r[1],channel=r[2],level=r[3],traffic=r[4],tool=r[5],calls=r[6]) for r in hours]
    return {"timezone": "Asia/Kolkata", "retentionDays": RETENTION_DAYS, "days": days,
            "startDate": start, "endDate": today, "flushIntervalSeconds": FLUSH_SECONDS,
            "unit": "calls, not unique users", "mode": "best effort; unflushed counts can be lost on abrupt restart",
            "scope": "public MCP and REST v1 only", "rows": data, "hourly": hourly,
            "lastCallIst": max((r["lastCallIst"] for r in data if r.get("lastCallIst")), default=None),
            "anonymousSessionStarts": sum(r["calls"] for r in data if r["level"]=="transport" and r["tool"]=="mcp_handshake" and r["outcome"]=="success"),
            "sessionCountMeaning": "Successful MCP initialize HTTP requests only; stateless transport has no durable session identity. Reconnects/retries can repeat; REST anonymous session count unavailable.",
            "attribution": "Internal and external require the respective valid scoped credential; other traffic is unknown, including all historical data. Recognized client labels and version are self-reported, not verified identities."}
