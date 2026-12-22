# Direct WEOS marketing enquiry intake

This is isolated from WEOS company/project databases and from the public Pages preview. Only exact HTTPS POST /software/enquiry on the canonical WEOS hostname is accepted. GET /software/enquiry serves the public contact page via Pages; all other marketing methods remain unchanged.

## Deployment prerequisites
1. Create a dedicated Cloudflare D1 database (for example weos-marketing-enquiries); use the free-tier capacity and verify no billing upgrade is required. Do not connect the WEOS production database.
2. Execute enquiry-schema.sql once on that D1 database. Bind it to the existing optional same-host path Worker as ENQUIRIES.
3. Set a random private ENQUIRY_RATE_SALT secret of at least 32 characters on the Worker, not on Pages or in Git. This HMAC-hashes the Cloudflare-provided network IP for a five-successful-enquiries/hour store limit. Raw network IP addresses are not stored. Configure an additional Cloudflare rate limit/WAF for repeated POST attempts if available within the current plan.
4. Deploy worker.mjs with enquiry.mjs as a bundled import. Keep narrow routes and PAGES_ORIGIN as documented. Do not change the Railway app or DNS. Never proxy enquiry bodies to Pages or Railway.
5. Configure an hourly Cron Trigger (for example 0 * * * *) for the Worker scheduled handler. It deletes contact details at the 90-day expiration and clears network hash keys after one day. The privacy notice states scheduled deletion after 90 days. The same scheduled handler retries pending/failed owner email notifications (up to four attempts, minimum one-hour cooldown, up to 20 records per wake); accepted notifications are not retried. A crash after provider acceptance before state confirmation can cause duplicate notification, so the stable enquiry reference is included. Verify the cron binding before going live.
6. Test the deployment using synthetic records only: valid contact sends HTTP 201 + unique reference, record exists in D1; malformed form fails 400; direct preview form is disabled with canonical link; missing binding returns 503; same-contact burst limited. Delete the test record after validation. Confirm existing app /signup and /login still work.

## Owner retrieval
Only authorized Cloudflare D1 database access can list records. There is no public read endpoint or automatic marketing subscription. Owner email notifications are optional and separate from the durable enquiry record. Bind Cloudflare Email Sending as EMAIL and configure ENQUIRY_FROM (authorized sender) and ENQUIRY_TO (verified owner destination), exclusively in Worker environment. Do not supply destinations from form input. If binding is missing, saved records remain PENDING; a provider failure is recorded FAILED and retried. SENT means the provider accepted the send, not verified mailbox delivery. Query in the authorized dashboard:

    SELECT id, datetime(created_at/1000,'unixepoch') AS received_utc,
           name,email,phone,city,country,purpose,message,source,notification_state,notification_attempts
    FROM enquiries
    WHERE expires_at > unixepoch()*1000
    ORDER BY created_at DESC LIMIT 100;

Delete specific test records by verified UUID through authorized dashboard. Do not paste real customer enquiries into public logs or screenshots. The submit handler returns success only after a confirmed single SQL insert, and returns clear failure or unconfirmed status otherwise; the browser retains entered data after failure. No form contents go into URLs or analytics.

## Verification
Run node marketing-site-router/enquiry_check.mjs (Node 24 local SQLite adapter executes the D1 SQL), node marketing-site-router/worker_check.mjs, python marketing-site-tests/static_check.py and node marketing-site-tests/demo_check.js. Actual Cloudflare D1 and email bindings, cron, owner email delivery, mobile render, live submission and owner query are pending deployment verification.
