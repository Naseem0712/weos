# WEOS public estimator

Use https://weos.allukraft.com/mcp with Streamable HTTP (POST, JSON responses, stateless).
No account is needed. No quote, customer, vendor, purchase rate or payment tools.
Request sizes in millimetres. Estimates are indicative INR before GST. State the
returned finish, layout, glass, quantity and scope. Never infer a price on HOLD.
Windows use the current India public preview, Minimal is supply only and
telescopic uses the Hyderabad plain preset. Showers support layout only.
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

```json
{"product":"s25","width_mm":2085,"height_mm":1735,"layout":"2-2-0","glass":"5mm_clear_toughened","finish":"white","qty":3}
```

POST bodies require Content-Length and are capped at 32 KiB. Each worker limits
requests to 120 per minute per client address and two concurrent estimates.
Monitor saturation and proxy address handling before a broad rollout.
