"""Owner-only anonymous aggregate reports. No request logs, credentials, or identities."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
import calendar

from WEOS.factory.platform_usage import IST
from WEOS.factory.public_tool_usage import RETENTION_DAYS, TOOLS, PRODUCTS, OUTCOMES, TRAFFIC, CLIENTS, REASONS, PLATFORMS, client_version

PERIODS = {"today", "yesterday", "last7", "last30", "weekly", "monthly", "custom"}
ESTIMATE_TOOLS = {"calculate_estimate", "compare_products"}
DEMAND_TOOLS = ESTIMATE_TOOLS | {"validate_configuration", "marketing_preview"}
SESSION_MEANING = "Successful MCP initialize HTTP requests only; stateless MCP has no durable session identifier. Reconnects/retries may repeat. REST session counts unavailable. Not unique users."
ATTRIBUTION = "Internal/external means the respective scoped credential was verified; the client name/version itself is self-reported, never identity-verified. Unknown includes all uncredentialed and legacy traffic. No personal data, raw inputs, prompts, tokens or IP addresses in this report."
TRAFFIC_LABEL = {"internal":"Internal (test verified)", "external":"External (credential verified)", "unknown":"Unknown"}
STAGES = {"mcp_handshake":"Handshake / initialize", "mcp_discovery":"Discovery", "mcp_tool_call":"Tool-call request",
          "mcp_notification":"Notification / ping", "mcp_other":"Other MCP request", "transport":"HTTP / historical unclassified"}
REASON_LABELS = {"none":"None", "unspecified":"Reason unavailable", "historical_unknown":"Historical reason unavailable",
    "shower_price_review":"Public shower pricing review", "no_public_price":"No verified public selling price",
    "unsupported_configuration":"Unsupported size / configuration (exact cause unavailable)",
    "unsupported_layout":"Unsupported opening / layout","unsupported_glass":"Unsupported glass make-up or thickness","unsupported_finish":"Unsupported finish","unsupported_dimensions":"Unsupported dimensions","native_layout_mismatch":"Native drawing layout mismatch","native_handing_mismatch":"Native hinge direction mismatch","series_catalogue_missing":"Matching series catalogue unavailable","catalogue_components_missing":"Required catalogue component / tariff missing","glass_tariff_missing":"Verified glass tariff missing","design_validation_pending":"Design validation unresolved","fan_package_missing":"Exhaust opening package unverified","louver_package_missing":"Louver blade / retention package unverified", "native_preview_unavailable":"Native preview unavailable",
    "native_engine_error":"Native engine error", "multiple_reasons":"Multiple reasons (see product details)",
    "invalid_tool_arguments":"Invalid tool arguments", "unknown_tool":"Unknown tool", "method_not_allowed":"Method not allowed",
    "body_size":"Request exceeds size limit", "rate_limit":"Rate limit", "invalid_test_token":"Invalid/expired test identifier",
    "invalid_request":"HTTP 400 invalid request (specific cause unavailable)", "unsupported_media":"Unsupported media type",
    "not_found":"Not found", "access_denied":"Access denied", "http_rejected":"Other HTTP rejection",
    "server_error":"HTTP server error", "tool_error":"Tool error (specific cause unavailable)",
    "clarification_required":"More product selections required",
    "mcp_invalid_content_type":"HTTP 400: missing/invalid JSON Content-Type",
    "mcp_json_parse_error":"HTTP 400: malformed JSON",
    "mcp_invalid_jsonrpc":"HTTP 400: invalid JSON-RPC envelope",
    "mcp_unsupported_protocol":"HTTP 400: unsupported MCP protocol version",
    "mcp_header_mismatch":"HTTP 400: MCP routing header does not match the request",
    "mcp_missing_metadata":"HTTP 400: required modern MCP metadata missing",
    "mcp_unknown_method":"HTTP 404: unrecognized MCP method",
    "mcp_get_post_only":"HTTP 405: GET unsupported; WEOS MCP is POST-only",
    "mcp_method_not_supported":"HTTP 405: HTTP method unsupported",
    "mcp_no_session_termination":"HTTP 405: DELETE session termination unsupported in stateless MCP",
    "mcp_not_acceptable":"HTTP 406: required response Accept media type missing",
    "mcp_origin_rejected":"HTTP 403: request origin rejected",
    "mcp_host_rejected":"HTTP 421: request host rejected"}

def _parse_date(value):
    if value is None:
        raise ValueError("Start and end dates are required for a custom range.")
    if not isinstance(value, str) or len(value) != 10:
        raise ValueError("Use dates in YYYY-MM-DD format.")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError("Use dates in YYYY-MM-DD format.") from None

def resolve_period(period, start, end, today):
    if period not in PERIODS:
        raise ValueError("Unknown report period.")
    if period != "custom" and (start is not None or end is not None):
        raise ValueError("Start/end dates apply only to a custom range.")
    if period == "today": a=b=today
    elif period == "yesterday": a=b=today-timedelta(days=1)
    elif period == "last7": a,b=today-timedelta(days=6),today
    elif period == "last30": a,b=today-timedelta(days=29),today
    elif period == "weekly": a,b=today-timedelta(days=today.weekday()),today
    elif period == "monthly": a,b=today.replace(day=1),today
    else: a,b=_parse_date(start),_parse_date(end)
    if a>b or b>today:
        raise ValueError("End date must be on or after start and no later than today (IST).")
    if a<today-timedelta(days=RETENTION_DAYS-1):
        raise ValueError(f"Only the latest {RETENTION_DAYS} days of aggregate data are retained.")
    n=(b-a).days+1
    if period=="monthly":
        pb=a-timedelta(days=1)
        pa=pb.replace(day=1)
        pb=pa.replace(day=min(b.day,calendar.monthrange(pa.year,pa.month)[1]))
    elif period=="weekly":
        pa,pb=a-timedelta(days=7),b-timedelta(days=7)
    else:
        pa,pb=a-timedelta(days=n),a-timedelta(days=1)
    return a,b,pa,pb

def _iso_timestamp(value):
    return datetime.fromtimestamp(value,IST).isoformat(timespec="seconds") if value is not None else None

def _client_group(client):
    if client in {"ChatGPT","Claude","Cursor","Gemini","Unknown"}: return client
    if client=="Claude Code": return "Claude"
    return "Other"

def _normalize_hourly(r):
    # The DB stores only fixed names. Defensively normalize again on download.
    name=r.client if r.client in CLIENTS else "Unknown"
    fields=dict(date=r.date,hour=r.hour,channel=r.channel,level=r.level,tool=r.tool,product=r.product,
                outcome=r.outcome,traffic=r.traffic if r.traffic in TRAFFIC else "unknown",client=name,
                version=client_version(r.client_version,name),reason=r.reason if r.reason in REASONS else "unspecified",
                count=int(r.count),ms=int(r.elapsed_ms),first=r.first_at,last=r.last_at)
    return fields

def _normalize_legacy(r):
    return dict(date=r.date,hour=None,channel=r.channel,level=r.level,tool=r.tool,product=r.product,
                outcome=r.outcome,traffic="unknown",client="Unknown",version="",
                reason="none" if r.outcome=="success" else "historical_unknown",
                count=int(r.count),ms=int(r.elapsed_ms),first=None,last=None)

def _allowed(r):
    return r["channel"] in {"rest","mcp"} and r["level"] in {"transport","tool","product"} and r["tool"] in TOOLS and r["product"] in PRODUCTS and r["outcome"] in OUTCOMES

def _rows(a,b,traffic,channel):
    from sqlalchemy import select, func
    from WEOS.db.engine import init_db, session_scope
    from WEOS.db.models import PublicToolHourly as H, PublicToolDaily as D, PublicToolPlatformHourly as P
    if not init_db().get("ok"): raise RuntimeError("Usage database unavailable")
    with session_scope() as s:
        earliest_candidates=[s.scalar(select(func.min(model.date))) for model in (H,D)]
        earliest=min((d for d in earliest_candidates if d is not None),default=None)
        q=select(H).where(H.date>=a.isoformat(),H.date<=b.isoformat())
        if traffic!="all": q=q.where(H.traffic==traffic)
        if channel!="all": q=q.where(H.channel==channel)
        items=[_normalize_hourly(r) for r in s.scalars(q)]
        if traffic in {"all","unknown"}:
            q=select(D).where(D.date>=a.isoformat(),D.date<=b.isoformat())
            if channel!="all": q=q.where(D.channel==channel)
            items.extend(_normalize_legacy(r) for r in s.scalars(q))
        pq=select(P).where(P.date>=a.isoformat(),P.date<=b.isoformat())
        if traffic!="all": pq=pq.where(P.traffic==traffic)
        if channel!="all": pq=pq.where(P.channel==channel)
        platforms=[]
        for r in s.scalars(pq):
            name=r.client if r.client in CLIENTS else "Unknown"
            row=dict(date=r.date,hour=r.hour,channel=r.channel,level=r.level,tool=r.tool,
                     product="all",outcome=r.outcome,traffic=r.traffic if r.traffic in TRAFFIC else "unknown",
                     client=name,version=client_version(r.client_version,name),
                     platform=r.platform if r.platform in PLATFORMS else "Unknown",
                     count=int(r.count),ms=int(r.elapsed_ms),first=None,last=None)
            if _allowed(row): platforms.append(row)
    return [r for r in items if _allowed(r)], earliest, platforms

def _metrics(rows):
    tr=[r for r in rows if r["level"]=="transport"]
    tools=[r for r in rows if r["level"]=="tool"]
    requests=sum(r["count"] for r in tr)
    attempts=sum(r["count"] for r in tools)
    success=sum(r["count"] for r in tools if r["outcome"]=="success")
    calc=sum(r["count"] for r in rows if r["level"]=="product" and r["tool"] in ESTIMATE_TOOLS and r["outcome"]=="success")
    return dict(requests=requests,toolAttempts=attempts,successfulTools=success,successfulCalculations=calc,
                sessions=sum(r["count"] for r in tr if r["tool"]=="mcp_handshake" and r["outcome"]=="success"),
                handshake=sum(r["count"] for r in tr if r["tool"]=="mcp_handshake"),
                discovery=sum(r["count"] for r in tr if r["tool"]=="mcp_discovery"),
                calculationAttempts=sum(r["count"] for r in tools if r["tool"] in ESTIMATE_TOOLS),
                lastCallIst=_iso_timestamp(max((r["last"] for r in tr if r["last"] is not None),default=None)),
                averageResponseMs=round(sum(r["ms"] for r in tr)/requests,1) if requests else None,
                averageToolMs=round(sum(r["ms"] for r in tools)/attempts,1) if attempts else None,
                toolSuccessRate=round(100*success/attempts,1) if attempts else None,
                hold=sum(r["count"] for r in tools if r["outcome"]=="hold"),
                rejection=sum(r["count"] for r in tools if r["outcome"] in {"rejected","rate_limited"}),
                error=sum(r["count"] for r in tools if r["outcome"]=="error"),
                transportRejections=sum(r["count"] for r in tr if r["outcome"] in {"rejected","rate_limited"}),
                transportErrors=sum(r["count"] for r in tr if r["outcome"]=="error"))

def _table(title,columns,rows):
    return dict(title=title,columns=columns,rows=rows)

def _growth(cur,prev):
    if cur is None or prev is None or prev==0: return None
    return round((cur-prev)*100/prev,1)

METRIC_LABELS=[("requests","Transport requests"),("toolAttempts","Tool attempts"),("successfulTools","Successful tools"),
    ("successfulCalculations","Successful estimate product selections"),("calculationAttempts","Estimate / compare tool attempts"),
    ("handshake","MCP handshake requests"),("discovery","MCP discovery requests"),("sessions","Anonymous MCP session starts"),
    ("hold","Tool HOLD"),("rejection","Tool rejection / rate limit"),("error","Tool errors"),
    ("transportRejections","Transport rejection / rate limit"),("transportErrors","Transport errors"),
    ("averageResponseMs","Avg transport response (ms)"),("averageToolMs","Avg tool time (ms)"),("toolSuccessRate","Tool success rate (%)")]

def _period_table(title,rows,comparison_rows,key,previous_key):
    groups=defaultdict(list); comparison_groups=defaultdict(list)
    for r in rows: groups[key(r)].append(r)
    for r in comparison_rows: comparison_groups[key(r)].append(r)
    data=[]
    for period,group in sorted(groups.items()):
        m=_metrics(group)
        prior=previous_key(period)
        # A missing observed prior bucket is unavailable, not a claimed zero.
        prior_rows=comparison_groups.get(prior)
        p=_metrics(prior_rows) if prior_rows else None
        data.append([period,m["requests"],m["toolAttempts"],m["successfulCalculations"],m["hold"],m["rejection"],m["error"],m["sessions"],m["averageResponseMs"],prior,p["requests"] if p else None,_growth(m["requests"],p["requests"]) if p else None])
    return _table(title,["Period (IST)","Requests","Tool attempts","Successful estimates","HOLD","Rejected","Errors","Session starts","Avg response ms","Previous bucket","Prior observed requests","Growth %"],data)

def _first_seen(group):
    # Earlier hourly schema only recorded last_at. Never infer exact first time
    # from last_at; the earliest recorded hour is the known lower bound.
    def key(r):
        return (r["date"], -1 if r["hour"] is None else r["hour"])
    earliest=min(key(r) for r in group)
    bucket=[r for r in group if key(r)==earliest]
    if earliest[1]<0: return earliest[0]+" (date only)"
    if any(r["first"] is None for r in bucket): return f"{earliest[0]} {earliest[1]:02d}:00 IST (hour only)"
    return _iso_timestamp(min(r["first"] for r in bucket))

def _clients(rows):
    groups=defaultdict(list)
    for r in rows: groups[(r["client"],r["version"],r["traffic"],r["channel"])].append(r)
    data=[]
    for (client,version,traffic,channel),g in groups.items():
        m=_metrics(g)
        seen=[r for r in g if r["level"]=="transport"] or g
        last=max((r["last"] for r in seen if r["last"] is not None),default=None)
        last_date=max(r["date"] for r in seen)
        last_label=_iso_timestamp(last) if last is not None and _iso_timestamp(last)[:10]>=last_date else last_date+" (date only)"
        data.append([_client_group(client),client,version or None,TRAFFIC_LABEL[traffic],channel.upper(),
                     "Not supplied" if client=="Unknown" else "Other name withheld" if client=="Other" else "Self-reported", "Verified scope" if traffic in {"internal","external"} else "Not verified",
                     _first_seen(seen),last_label,m["requests"],m["handshake"],m["discovery"],m["toolAttempts"],m["calculationAttempts"],m["successfulCalculations"]])
    data.sort(key=lambda r:(-r[9],-r[12],r[1],str(r[2])))
    return _table("AI client report",["Client family","Client name","Version","Traffic","Channel","Client name status","Credential status","First observed IST","Last observed IST","Requests","Handshake","Discovery","Tool attempts","Estimate attempts","Successful estimates"],data)


def _platform_table(rows):
    """Supplementary dimension only. Historical totals cannot be platform-split."""
    groups=defaultdict(list)
    for r in rows: groups[(r["client"],r["version"],r["platform"],r["traffic"],r["channel"])].append(r)
    values=[]
    for (client,version,platform,traffic,channel),g in groups.items():
        m=_metrics(g)
        values.append([_client_group(client),client,version or None,platform,
                       "Unavailable" if platform=="Unknown" else "Unverified declaration / UA family",
                       TRAFFIC_LABEL[traffic],channel.upper(),m["requests"],m["handshake"],m["discovery"],
                       m["toolAttempts"],m["calculationAttempts"],m["successfulTools"],m["averageResponseMs"]])
    values.sort(key=lambda r:(-r[7],-r[10],r[1],str(r[2]),r[3]))
    return _table("Declared client platforms (new observations only)",
        ["Client family","Client name","Version","Platform family","Platform status","Traffic","Channel",
         "Requests","Handshake","Discovery","Tool attempts","Estimate attempts","Successful tools","Avg response ms"], values)


def _repeat_cohort_table(rows):
    """Repeated aggregate software cohorts, never sessions, devices or users."""
    groups=defaultdict(list)
    for r in rows:
        if r["level"]=="transport": groups[(r["client"],r["version"],r["traffic"],r["channel"])].append(r)
    values=[]
    for (client,version,traffic,channel),g in groups.items():
        hours={(r["date"],r["hour"]) for r in g if r["hour"] is not None}
        days={r["date"] for r in g}
        count=sum(r["count"] for r in g)
        repeats="Multiple observed days" if len(days)>1 else "Multiple observed hours" if len(hours)>1 else "One observed day / hour"
        values.append([_client_group(client),client,version or None,TRAFFIC_LABEL[traffic],channel.upper(),
                       count,len(days),len(hours) if hours else None,repeats])
    values.sort(key=lambda row:(-row[5],row[1],str(row[2])))
    return _table("Anonymous repeat-cohort activity (not users)",
        ["Client family","Client name","Version","Traffic","Channel","Requests","Observed days","Recorded hour buckets","Cohort activity signal"],values)


_HTTP_CODES={"mcp_invalid_content_type":"400","mcp_json_parse_error":"400","mcp_invalid_jsonrpc":"400",
    "mcp_unsupported_protocol":"400","mcp_header_mismatch":"400","mcp_missing_metadata":"400","mcp_unknown_method":"404","invalid_request":"400","access_denied":"401/403",
    "mcp_origin_rejected":"403","mcp_host_rejected":"421","mcp_get_post_only":"405",
    "mcp_method_not_supported":"405","mcp_no_session_termination":"405","method_not_allowed":"405",
    "mcp_not_acceptable":"406","unsupported_media":"415","invalid_test_token":"401",
    "not_found":"404","body_size":"413","rate_limit":"429","invalid_tool_arguments":"422",
    "server_error":"5xx","http_rejected":"Other 4xx"}

def _transport_rejection_table(rows):
    groups=defaultdict(int)
    for r in rows:
        if r["level"]!="transport" or r["outcome"]=="success": continue
        key=(r["channel"].upper(),TRAFFIC_LABEL[r["traffic"]],STAGES.get(r["tool"],r["tool"]),r["outcome"],
             _HTTP_CODES.get(r["reason"],"Unavailable"),REASON_LABELS.get(r["reason"],"Reason unavailable"))
        groups[key]+=r["count"]
    return _table("Transport HTTP rejection categories",
                  ["Channel","Traffic","Stage","Outcome","HTTP status / class","Recorded reason","Requests"],
                  [[*k,n] for k,n in sorted(groups.items(),key=lambda kv:(-kv[1],kv[0]))])

def _traffic_load(rows):
    """Load is observed request volume/timing, not CPU/RAM or unique visitors."""
    buckets=defaultdict(list)
    for r in rows:
        if r["hour"] is not None and r["level"] in {"transport","tool","product"}:
            buckets[(r["date"],r["hour"])].append(r)
    values=[]
    graph=[]
    for (day,hour),g in sorted(buckets.items()):
        m=_metrics(g)
        unknown_stage=any(r["level"]=="transport" and r["channel"]=="mcp" and r["tool"]=="transport" for r in g)
        discovery=None if unknown_stage else m["discovery"]
        attempts=None if unknown_stage and not any(r["level"]=="tool" for r in g) else m["calculationAttempts"]
        tr=[r for r in g if r["level"]=="transport"]
        rate_limited=sum(r["count"] for r in tr if r["outcome"]=="rate_limited")
        successful=sum(r["count"] for r in tr if r["outcome"]=="success")
        values.append([day,f"{hour:02d}:00",m["requests"],successful,m["transportRejections"],rate_limited,
                       m["transportErrors"],m["averageResponseMs"],m["toolAttempts"],discovery,attempts,
                       m["successfulCalculations"],m["averageToolMs"]])
        graph.append(dict(date=day,hour=hour,requests=m["requests"],toolAttempts=m["toolAttempts"],
                          discovery=discovery,estimateAttempts=attempts))
    return _table("Hourly traffic & load (IST)",["Date","Hour IST","Requests","HTTP success","Rejections / limited",
        "Rate limited","Transport errors","Avg response ms","Tool attempts","Discovery","Estimate attempts",
        "Successful estimate selections","Avg tool ms"],values),graph

def build_report(period="last30",start=None,end=None,traffic="all",channel="all",*,now=None):
    if traffic not in set(TRAFFIC)|{"all"} or channel not in {"all","mcp","rest"}:
        raise ValueError("Invalid traffic or channel filter.")
    now=(now or datetime.now(timezone.utc)).astimezone(IST)
    today=now.date()
    a,b,pa,pb=resolve_period(period,start,end,today)
    retained_start=today-timedelta(days=RETENTION_DAYS-1)
    rows,earliest,platform_rows=_rows(max(pa,retained_start),b,traffic,channel)
    platforms=[r for r in platform_rows if a.isoformat()<=r["date"]<=b.isoformat()]
    cur=[r for r in rows if a.isoformat()<=r["date"]<=b.isoformat()]
    prev=[r for r in rows if pa.isoformat()<=r["date"]<=pb.isoformat()]
    m=_metrics(cur); p=_metrics(prev)
    previous_covered=earliest is not None and earliest<=pa.isoformat() and pa>=retained_start
    current_covered=earliest is not None and earliest<=a.isoformat()
    comparable=previous_covered and current_covered
    note=("Counts are observed aggregate activity, not unique people. The first exact date/hour of older observations cannot be reconstructed. "
          f"Retained aggregate reporting window: {RETENTION_DAYS} days; oldest observed date: {earliest or 'unavailable'}. "
          "Batched counters may omit traffic during a restart or outage. Hourly chart excludes historic daily-only rows. "
          "Successful estimates count successful product selections from estimate/compare, not previews, quote orders or unique users. "
          "Repeated cohort activity groups public client declarations across recorded time buckets only; it cannot identify repeated individuals. "
          "Platform observations are broad self-reported header or User-Agent families; historical traffic without a platform dimension is not reclassified or added to totals. "
          "Hourly load describes observed traffic volume and mean response time, not infrastructure CPU/RAM or latency percentiles. "
          "Historical HTTP and tool error reasons cannot be reconstructed when telemetry did not capture them.")
    if not comparable: note+=" Previous-period growth is unavailable because the baseline is outside confirmed retained data."
    if b==today: note+=" Current IST day is partial; prior-period and bucket growth compare recorded counts, not elapsed-time adjusted. Period bucket rows can be partial due to selected range."
    if (b-a)!=(pb-pa): note+=" Calendar month lengths may differ."
    tables=[]
    tables.append(_table("Overview",["Metric","Value"],[[label,m[k]] for k,label in METRIC_LABELS]+[["Last call IST",m["lastCallIst"]],["Report start",a.isoformat()],["Report end",b.isoformat()]]))
    tables.append(_table("Previous period comparison",["Metric",f"Selected {a.isoformat()} to {b.isoformat()}",f"Prior {pa.isoformat()} to {pb.isoformat()}","Growth %"],
        [[label,m[k],p[k] if previous_covered else None,_growth(m[k],p[k]) if comparable else None] for k,label in METRIC_LABELS]))
    current_types=[traffic] if traffic!="all" else ["internal","external","unknown"]
    breakdown=[]
    for typ in current_types:
        g=_metrics([r for r in cur if r["traffic"]==typ])
        breakdown.append([TRAFFIC_LABEL[typ],g["requests"],g["toolAttempts"],g["successfulCalculations"],g["hold"],g["rejection"],g["error"],g["sessions"],g["averageResponseMs"]])
    tables.append(_table("Traffic sources",["Traffic","Requests","Tool attempts","Successful estimates","HOLD","Rejected","Errors","Session starts","Avg response ms"],breakdown))
    for title,key,prev_key in [("Daily activity",lambda r:r["date"],lambda k:(date.fromisoformat(k)-timedelta(days=1)).isoformat()),
        ("Weekly activity (Monday)",lambda r:(date.fromisoformat(r["date"])-timedelta(days=date.fromisoformat(r["date"]).weekday())).isoformat(),lambda k:(date.fromisoformat(k)-timedelta(days=7)).isoformat()),
        ("Monthly activity",lambda r:r["date"][:7],lambda k:(date.fromisoformat(k+"-01")-timedelta(days=1)).isoformat()[:7])]:
        tables.append(_period_table(title,cur,rows,key,prev_key))
    tables.append(_clients(cur))
    tables.append(_platform_table(platforms))
    tables.append(_repeat_cohort_table(cur))
    stages=defaultdict(int)
    products=defaultdict(lambda:defaultdict(int))
    reasons=defaultdict(int)
    for r in cur:
        if r["level"]=="transport": stages[(r["channel"].upper(),TRAFFIC_LABEL[r["traffic"]],STAGES.get(r["tool"],r["tool"]),r["outcome"])]+=r["count"]
        if r["level"]=="product" and r["tool"] in DEMAND_TOOLS:
            g=products[(r["product"],r["tool"],TRAFFIC_LABEL[r["traffic"]],r["channel"].upper())]
            g["total"]+=r["count"];g[r["outcome"]]+=r["count"];g["ms"]+=r["ms"]
        if r["outcome"]!="success": reasons[(r["level"],r["channel"].upper(),TRAFFIC_LABEL[r["traffic"]],r["tool"],r["product"],r["outcome"],REASON_LABELS.get(r["reason"],"Reason unavailable"))]+=r["count"]
    tables.append(_table("MCP transport stages",["Channel","Traffic","Stage","Outcome","Requests"],[[*k,v] for k,v in sorted(stages.items())]))
    tables.append(_table("Product demand",["Product","Operation","Traffic","Channel","Selections","Success","HOLD","Rejected / limited","Errors","Avg ms"],
        [[*k,g["total"],g["success"],g["hold"],g["rejected"]+g["rate_limited"],g["error"],round(g["ms"]/g["total"],1)] for k,g in sorted(products.items(),key=lambda kv:(-kv[1]["total"],kv[0]))]))
    tables.append(_table("HOLD rejection error reasons",["Measure","Channel","Traffic","Tool","Product","Outcome","Reason","Count"],[[*k,v] for k,v in sorted(reasons.items(),key=lambda kv:(-kv[1],kv[0]))]))
    tables.append(_transport_rejection_table(cur))
    hourly_table,graph=_traffic_load(cur)
    tables.append(hourly_table)
    return dict(startDate=a.isoformat(),endDate=b.isoformat(),generatedAtIst=now.isoformat(timespec="seconds"),
                filters=dict(period=period,traffic=traffic,channel=channel),metrics=m,coverageNote=note,
                attribution=ATTRIBUTION,sessionCountMeaning=SESSION_MEANING,tables=tables,hourlyGraph=graph)
