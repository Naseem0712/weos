# Anonymous marketing aggregates (existing Cloudflare D1)

Do not create or purchase a service. Execute `marketing-usage-schema.sql` against the **existing** ENQUIRIES D1 from the authorized Cloudflare dashboard before updating the route Worker. Bundle `marketing-usage.mjs` with `worker.mjs` and `enquiry.mjs`; existing bindings, routes, Pages origin and cron stay unchanged. Release static marketing assets and MCP source marker after this migration. No public statistics endpoint is added. Existing enquiry records and mail delivery are unaffected.

An actual MCP response may append fixed `?source=weos_mcp` to a WEOS marketing link. No identifier, prompt, contact data or specifications are in the query. The Worker accepts the marker only when it is the sole query parameter, strips all queries before forwarding to Pages, and preserves only that fixed marker on a local redirect. Other channels remain `other`. It is a self-reported/referral label, not proof of the visitor's identity or application. No cross-page/session/cookie linkage is performed. Native configuration stays in URL fragments. Existing consented enquiry POST carries optional fixed channel/intent labels; these are not stored on individual enquiry records. Only the aggregate increments after a successful contact-record insertion. No tracking request is added to the browser.

Counts represent **successful 200 HTML page requests**, not unique visitors or humans (bots and repeated loads may count; 304, HEAD, assets, redirects and errors are excluded). Enquiry counts represent accepted consented submissions, not paid orders or distinct people. Do not divide one series by the other and report it as a verified conversion rate: no person/session linkage exists. Counts are daily IST and intentionally limited to known public pages/labels. Aggregate writes use `waitUntil`, are fail-open under missing schema or quota errors, and may be incomplete; never claim lossless metrics. Existing free-tier D1 quotas apply. Keep 90 calendar days; One best-effort bounded aggregate-only cleanup is attempted once per IST day per warm Worker isolate on a successful page or accepted enquiry (up to 500 expired aggregate buckets). With no traffic, expired aggregate rows remain until the next eligible request. The existing no-cron state is unchanged; historical enquiry records are not pruned by this task.

Owner-only read via authorized Cloudflare D1 SQL console (no public API):

```sql
SELECT day,channel,kind, SUM(request_count) AS count
FROM marketing_daily GROUP BY day,channel,kind ORDER BY day DESC,channel,kind;
SELECT day,page,channel,intent,SUM(request_count) AS accepted_enquiries
FROM marketing_daily WHERE kind='enquiry' GROUP BY day,page,channel,intent ORDER BY day DESC;
```

Local offline verification: `node marketing-site-router/marketing-usage-check.mjs`, existing `worker_check.mjs`, `enquiry_check.mjs`, and discovery link frontend tests. Production traffic/analytics are not tested until explicit deployment and normal organic usage; do not generate artificial calls during monitoring blackout. Confirm migration, Worker binding, and cron through authorized configuration UI before enabling.
