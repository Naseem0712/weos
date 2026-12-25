# WEOS public estimator

Use https://weos.allukraft.com/mcp with Streamable HTTP (POST, JSON responses, stateless).
The official Python SDK 2.4.1 serves modern MCP **2026-07-28** and the legacy
handshake revisions 2024-11-05, 2025-03-26, 2025-06-18 and 2025-11-25 on the
same URL. Modern clients use `server/discover` or direct requests, with
`MCP-Protocol-Version: 2026-07-28`, `Mcp-Method`, and `Mcp-Name` for
tool calls. Their params._meta must supply
`io.modelcontextprotocol/protocolVersion` and
`io.modelcontextprotocol/clientCapabilities`; optional clientInfo is
self-reported. Legacy clients continue using `initialize` then
`tools/list`. The endpoint returns 405 with Allow: POST for GET: WEOS is
stateless and does not offer an SSE subscription/session stream.
Unsupported versions, missing or mismatched routing metadata, unknown tools
and invalid arguments remain explicit errors; do not retry the same invalid
request or loosen the security settings.
See the [official versioning specification](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning).

No account is needed. No quote, customer, vendor, purchase rate or payment tools.
Request sizes in millimetres. Estimates are indicative INR before GST. State the
returned finish, layout, glass, quantity and scope. Never infer a price on HOLD.
Windows use the current India public preview, Minimal is supply only and
telescopic uses the Hyderabad plain preset. Shower estimates use published straight one-door selling tariffs. Standard coated MS louver gates use the existing public gate estimator (16 movement/orientation/infill models); fixed grills and aluminium louvers return published category planning ranges, not exact model prices. 1+1 partition uses the public supply tariff.
Tiers without a commercial assignment are null.

| Tool | HTTP |
|---|---|
| get_products | GET /api/public/v1/products |
| get_configurations | GET /api/public/v1/configurations?product=c40 |
| calculate_estimate | POST /api/public/v1/estimate |
| validate_configuration | POST /api/public/v1/validate |
| compare_products | POST /api/public/v1/compare |

For estimate and validate the REST body is the request below. For MCP pass it
under the argument "request". For comparisons supply "requests" with 2–4 entries.
Sliding layout is tracks-glass shutters-mesh shutters. Read the configuration
options for each product before requesting a specific layout.

For a real measured estimate, use `request_mode: "confirmed"`. Missing applicable
quantity/layout/glass/finish inputs return `HOLD` / `clarification_required` with
questions and no calculated amount. Legacy requests retain explicitly labelled
illustrative defaults. No configuration is silently substituted. Product links and
prefilled native design links include only product and validated technical choices
in the URL fragment; the user chooses Generate. A category planning range remains
a category range, not an exact engineered selling price. Quotation and site
measurement links open the existing consent enquiry workflow; no enquiry is sent
until a user enters contact details, provides consent and submits it.


```json
{"product":"s25","width_mm":2085,"height_mm":1735,"layout":"2-2-0","glass":"5mm_clear_toughened","finish":"white","qty":3}
```

POST bodies require Content-Length and are capped at 32 KiB. Each worker limits
requests to 120 per minute per client address and two concurrent estimates.
Monitor saturation and proxy address handling before a broad rollout.

### Owner-only telemetry panel

The company dashboard's **MCP & API monitoring** shortcut opens a separate owner-only view. Its counters are transport requests, actual tool calls and product selections (do not add these together). The report supports filtered hourly, daily, Monday-based weekly and calendar-month comparisons in IST over a 90-day aggregate retention window; historic daily counts remain intact and older previously-pruned data cannot be recovered. PDF/XLSX exports use the same owner-only filtered report. Historic daily counts remain unknown and cannot be backfilled with client, hour or reason detail.

Owner-issued one-hour scoped identifiers are optional: use the returned header `X-WEOS-Test-Token` only for internal testing, or `X-WEOS-External-Token` only for an owner-approved external integration. The two credentials cannot be interchanged and grant no workspace or pricing access. The public endpoints remain anonymous; an uncredentialed connection is **unknown** even if it supplies a recognized application name. `X-WEOS-Client` and `X-WEOS-Client-Version` are optional self-reported metadata; only known application names and bounded numeric release versions are recorded; unrecognized explicit names become generic Other without raw name/version. Legacy initialize clientInfo is recognized for that request only; modern per-request clientInfo is recognized independently on each request. Stateless HTTP does not associate later calls with a former request. No raw inputs, prompts, credentials, customer details, IPs or user identity are retained by the analytics. Temporary verifiers are separate and expire; counts never reference them. Successful initialize HTTP requests are observed anonymous session starts, not unique sessions or people; REST session counts are unavailable. HTTP status counters are distinct from engineering HOLD/SDK tool rejection counters. Unknown or historical reasons are explicitly labeled unavailable, not guessed.


Ventilators: 40 mm default, minimum four square feet billed per opening; actual dimensions unchanged. Select exact available glazing and hardware; no price on incomplete catalogue inputs. Skylights: standard laminated roof preview with 13.52 mm default; reinforcement, support and access hardware require site verification. Folding: owner-approved indicative aluminium commercial package with minimum billable width and height of 8 ft each, glass allowance separately included; nominal equal-leaf planning, 2.5–3.5 ft preferred and maximum 4 ft per leaf; exact manufacturing BOM remains unverified. Cladding and uPVC temporarily paused for new work; saved records preserved.
