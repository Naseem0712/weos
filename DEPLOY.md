# Deploy WEOS on Railway

## One-time setup

1. Push this repo to GitHub (`https://github.com/Naseem0712/weos.git`).
2. In [Railway](https://railway.app): **New Project → Deploy from GitHub** → select the repo.
3. Railway builds the `Dockerfile` (see `railway.toml`) and starts via `start.sh`:
   ```bash
   /bin/sh /app/start.sh
   # → uvicorn WEOS.api.main:app --host 0.0.0.0 --port "$PORT"
   ```
   (`start.sh` expands `PORT` in a real shell — do not pass literal `$PORT` to uvicorn.)
4. Open the public URL; check `/health` and `/api/version`.

No manual Nixpacks tweaks are required. The image installs Cairo system libs so `svglib` / `rlpycairo` can install cleanly.

## Environment variables

| Variable | Default | Purpose |
|----------|---------|---------|
| `PORT` | `8000` (local) | Listen port (Railway sets this) |
| `WEOS_HOST` | `127.0.0.1` local / `0.0.0.0` via start cmd | Bind host |
| `WEOS_PORT` | `8000` | Fallback if `PORT` unset (`run_weos.py`) |
| `WEOS_DATA_DIR` | `WEOS/` package dir | Writable root for projects + output |
| `WEOS_PROJECTS_DIR` | `$WEOS_DATA_DIR/projects` | Project JSON store |
| `WEOS_OUTPUT_DIR` | `$WEOS_DATA_DIR/output` | Calculate/export artifacts |
| `WEOS_STOCK_DIR` | `WEOS/stock` | Stock inventory JSON |
| `WEOS_KB_DIR` | `<repo>/knowledge_base` | Learning knowledge base |

For persistence across deploys, attach a Railway volume and set `WEOS_DATA_DIR` to the mount path (e.g. `/data`).

## Email delivery

Before deploying email verification, configure these variables on the WEOS Railway service:

| Variable | Purpose |
|----------|---------|
| `SMTP_HOST` | SMTP provider hostname |
| `SMTP_PORT` | `587` for STARTTLS or `465` for implicit TLS |
| `SMTP_USER` and `SMTP_PASS` | SMTP credentials supplied by the provider |
| `SMTP_FROM_EMAIL` | Verified sender alias. Falls back to `SMTP_FROM`, then `SMTP_USER` |
| `SMTP_FROM_NAME` | Sender display name, such as AlluKraft CutList |
| `SMTP_SECURE` | Enable implicit TLS. Port `465` always uses implicit TLS |
| `WEOS_OTP_SECRET` | Stable random secret for hashing verification codes. Falls back to `SMTP_PASS` |
| `WEOS_PUBLIC_BASE_URL` | Public HTTPS origin used in PIN reset links |

Railway enables outbound SMTP on Pro and above. Confirm the Railway service can reach the SMTP provider and a test code reaches a controlled inbox before enabling email verification for live customers. Vendors can save the recipient email under the customer's profile.

## Local parity

```bash
pip install -r requirements.txt
python run_weos.py
# or: PORT=8000 uvicorn WEOS.api.main:app --host 127.0.0.1 --port $PORT
```

## Health checks

- `GET /health` — liveness
- `GET /api/version` — app name, version, build info
