"""Company profile store — seller identity keyed by GSTIN (multi-tenant).

Persisted to Postgres (``durable_records``) when DATABASE_URL is available, with
a local filesystem cache under ``data_dir()/company`` for fast reads and offline
dev. Company name renders in UPPERCASE on documents.

* ``company:gst:{GSTIN}`` — durable per-workspace seller profile (source of truth)
* ``company:profile`` — active workspace mirror (PDF branding / legacy API)
* ``company:active_gst`` — which GSTIN is currently open
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping

from WEOS.paths import data_dir, website_dir

_log = logging.getLogger("weos.company_store")

_COMPANY_GST_PREFIX = "company:gst:"
_COMPANY_KEY = "company:profile"
_ACTIVE_GST_KEY = "company:active_gst"
_LOGO_KEY = "company:logo"


def normalise_gstin(gst: str | None) -> str:
    """Uppercase alphanumeric GSTIN (strip spaces / dashes). Empty if blank."""
    raw = re.sub(r"[^A-Za-z0-9]", "", (gst or "").strip()).upper()
    return raw



def is_independent_workspace(key: str | None) -> bool:
    return bool(re.fullmatch(r"CLW[A-F0-9]{32}", str(key or "")))


def displayed_gst(key: str | None) -> str:
    value = str(key or "")
    return "" if is_independent_workspace(value) else value


def workspace_gst_percent(key: str | None) -> float:
    """GST-less workspaces do not add the legacy automatic Indian GST."""
    return 0.0 if is_independent_workspace(key) else 18.0

def company_gst_key(gst: str) -> str:
    g = normalise_gstin(gst)
    if not g:
        raise ValueError("GSTIN required")
    return _COMPANY_GST_PREFIX + g


def hash_delete_pin(pin: str, gst: str | None = None) -> str:
    """SHA-256 of company delete PIN (GST-scoped). Never store the PIN itself."""
    g = normalise_gstin(gst)
    raw = f"weos-delete-pin|{g}|{str(pin or '').strip()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def verify_delete_pin(gst: str, pin: str | None) -> bool:
    """True when the typed PIN matches the stored company delete PIN."""
    g = normalise_gstin(gst)
    typed = str(pin or "").strip()
    if not g or not typed:
        return False
    doc = load_company_by_gst(g) or {}
    stored = str(doc.get("deletePinHash") or "").strip()
    if not stored:
        return False
    return stored == hash_delete_pin(typed, g)


def company_has_delete_pin(gst: str | None = None, doc: Mapping[str, Any] | None = None) -> bool:
    if isinstance(doc, Mapping) and doc.get("deletePinHash"):
        return True
    g = normalise_gstin(gst or (doc or {}).get("gstNo") if isinstance(doc, Mapping) else gst)
    if not g:
        return False
    row = load_company_by_gst(g) or {}
    return bool(str(row.get("deletePinHash") or "").strip())


def hash_login_pin(pin: str, gst: str | None = None) -> str:
    """SHA-256 of the 4-digit company login PIN. Never store the PIN itself."""
    g = normalise_gstin(gst)
    raw = f"weos-login-pin|{g}|{str(pin or '').strip()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def normalise_login_pin(pin: str | None) -> str:
    digits = re.sub(r"\D", "", str(pin or ""))
    return digits


def validate_login_pin(pin: str | None) -> str:
    """Wire compatibility: the historical pin field carries either login credential."""
    typed = str(pin or "")
    if re.fullmatch(r"[0-9]{4}|[0-9]{6}", typed.strip()):
        return typed.strip()
    if (12 <= len(typed) <= 64 and not any(ord(c) < 32 or ord(c) == 127 or 0xD800 <= ord(c) <= 0xDFFF for c in typed)
            and any(c.isalpha() for c in typed) and any(c.isdecimal() for c in typed)):
        return typed
    raise ValueError("Use a 4- or 6-digit PIN, or a 12–64 character password with letters and numbers.")


def _login_kdf(typed: str, gst: str, salt: bytes) -> bytes:
    return hashlib.scrypt(f"{gst}\0{typed}".encode("utf-8"), salt=salt,
                          n=2**15, r=8, p=1, maxmem=64*1024*1024, dklen=32)


def _new_login_hash(typed: str, gst: str) -> str:
    salt = secrets.token_bytes(16)
    return f"scrypt-v1${salt.hex()}${_login_kdf(typed, gst, salt).hex()}"


def _matches_login_hash(stored: str, typed: str, gst: str) -> bool:
    if stored.startswith("scrypt-v1$"):
        try:
            _, salt, digest = stored.split("$")
            if len(salt) != 32 or len(digest) != 64:
                return False
            return secrets.compare_digest(bytes.fromhex(digest), _login_kdf(typed, gst, bytes.fromhex(salt)))
        except (ValueError, UnicodeError):
            return False
    # Existing SHA-256 records are only valid for historical four-digit PINs.
    return (bool(re.fullmatch(r"[0-9]{4}", typed)) and bool(re.fullmatch(r"[0-9a-f]{64}", stored))
            and secrets.compare_digest(stored, hash_login_pin(typed, gst)))


def verify_login_pin(gst: str, pin: str | None) -> bool:
    g = normalise_gstin(gst)
    try:
        typed = validate_login_pin(pin)
    except ValueError:
        return False
    if not g:
        return False
    doc = load_company_by_gst(g) or {}
    stored = str(doc.get("loginPinHash") or "").strip()
    return _matches_login_hash(stored, typed, g)


def company_has_login_pin(gst: str | None = None, doc: Mapping[str, Any] | None = None) -> bool:
    if isinstance(doc, Mapping) and str(doc.get("loginPinHash") or "").strip():
        return True
    g = normalise_gstin(gst or ((doc or {}).get("gstNo") if isinstance(doc, Mapping) else gst))
    if not g:
        return False
    row = load_company_by_gst(g) or {}
    return bool(str(row.get("loginPinHash") or "").strip())


def hash_session_token(token: str, gst: str | None = None) -> str:
    g = normalise_gstin(gst)
    raw = f"weos-ws-session|{g}|{str(token or '').strip()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def public_company_profile(doc: Mapping[str, Any] | None) -> dict[str, Any]:
    """Company payload safe for API / UI — never includes PIN hashes or sessions."""
    out = dict(doc or {})
    has_del = bool(str(out.get("deletePinHash") or "").strip() or out.get("hasDeletePin"))
    has_login = bool(str(out.get("loginPinHash") or "").strip() or out.get("hasLoginPin"))
    email = str(out.get("email") or "").strip()
    out.pop("deletePinHash", None)
    out.pop("deletePin", None)
    out.pop("loginPinHash", None)
    out.pop("loginPin", None)
    out.pop("pin", None)
    out.pop("loginSessions", None)
    out.pop("pinResetHash", None)
    out.pop("pinResetExpiresAt", None)
    out.pop("pinResetSentTo", None)
    out["hasDeletePin"] = has_del
    out["hasLoginPin"] = has_login
    out["hasEmail"] = bool(email)
    out["withoutGst"] = is_independent_workspace(out.get("gstNo"))
    return out

_LOGO_EXT = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
    "image/svg+xml": ".svg",
    "image/gif": ".gif",
}

_FIELDS = (
    "companyName",
    "address",
    "website",
    "gstNo",
    "phone",
    "email",
    "tagline",
    "state",
    "stateCode",
    "pan",
    "bankDetails",
    "cin",
    "terms",
    "pdfBrand",
    "currency",
    "taxId",
)


def company_dir() -> Path:
    d = data_dir() / "company"
    d.mkdir(parents=True, exist_ok=True)
    return d


def company_path() -> Path:
    return company_dir() / "profile.json"


def _empty() -> dict[str, Any]:
    return {
        "companyName": "",
        "address": "",
        "website": "",
        "gstNo": "",
        "phone": "",
        "email": "",
        "tagline": "Design • Calculate • Manufacture • Quote",
        "state": "",
        "stateCode": "",
        "pan": "",
        "bankDetails": "",
        "cin": "",
        "terms": "",
        "pdfBrand": "",
        "currency": "INR",
        "logoPath": None,
        "logoUrl": None,
        "hasDeletePin": False,
        "hasLoginPin": False,
        "updatedAt": None,
        "persisted": False,
    }


def _read_file() -> dict[str, Any] | None:
    path = company_path()
    if not path.is_file():
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return None
    if not isinstance(doc, dict):
        return None
    return doc


def _write_file(doc: dict[str, Any]) -> None:
    company_path().write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _db_put(doc: dict[str, Any], *, key: str = _COMPANY_KEY) -> bool:
    try:
        from WEOS.db.durable_store import put_json

        clean = {k: v for k, v in doc.items() if k not in ("persisted", "storage")}
        return put_json(key, "company", clean)
    except Exception:
        _log.exception("company DB put failed")
        return False


def _db_get(key: str = _COMPANY_KEY) -> dict[str, Any] | None:
    try:
        from WEOS.db.durable_store import get_json

        payload = get_json(key)
        return payload if isinstance(payload, dict) else None
    except Exception:
        _log.exception("company DB get failed")
        return None


def get_active_gst() -> str | None:
    from WEOS.factory.tenant_catalogue import http_request, vendor_gst

    if http_request.get():
        return vendor_gst.get()
    try:
        from WEOS.db.durable_store import get_json

        payload = get_json(_ACTIVE_GST_KEY)
        if isinstance(payload, dict):
            g = normalise_gstin(payload.get("gstNo"))
            return g or None
    except Exception:
        pass
    # Fall back to active profile GST.
    doc = _db_get(_COMPANY_KEY) or _read_file() or {}
    g = normalise_gstin(doc.get("gstNo") if isinstance(doc, dict) else "")
    return g or None


def set_active_gst(gst: str) -> str:
    g = normalise_gstin(gst)
    if not g:
        raise ValueError("GSTIN required")
    try:
        from WEOS.db.durable_store import put_json

        put_json(_ACTIVE_GST_KEY, "company_active", {"gstNo": g})
    except Exception:
        _log.exception("set_active_gst failed")
    # Keep legacy active profile in sync for PDF /api/company.
    by_gst = load_company_by_gst(g)
    if by_gst:
        clean = {k: v for k, v in by_gst.items() if k not in ("persisted", "storage")}
        _write_file(clean)
        _db_put(clean, key=_COMPANY_KEY)
    return g


class WorkspaceSessionUnavailable(ConnectionError):
    """A storage problem is not evidence that a login expired."""


class WorkspaceSessionEnded(PermissionError):
    """The durable store confirms the credential is missing or revoked."""


def load_company_by_gst(gst: str, *, strict: bool = False) -> dict[str, Any] | None:
    g = normalise_gstin(gst)
    if not g:
        return None
    if strict:
        from WEOS.db.durable_store import get_json

        try:
            payload = get_json(company_gst_key(g), strict=True)
        except Exception as exc:
            raise WorkspaceSessionUnavailable("Workspace storage temporarily unavailable.") from exc
    else:
        payload = _db_get(company_gst_key(g))
    if isinstance(payload, dict):
        base = _empty()
        base.update(payload)
        base["gstNo"] = g
        base["persisted"] = True
        base["storage"] = "db"
        return base
    return None


def save_company_by_gst(gst: str, payload: Mapping[str, Any], *, create_only: bool = False, _reset_hash: str | None = None) -> dict[str, Any]:
    g = normalise_gstin(gst) or normalise_gstin(payload.get("gstNo"))
    if not g:
        raise ValueError("GSTIN required to save company workspace")
    from WEOS.db.durable_store import mutate_json
    from WEOS.factory.platform_usage import owner_gst
    from WEOS.factory.tenant_catalogue import http_request

    protected_owner = g == owner_gst() and http_request.get()

    def edit(current, session):
        if protected_owner:
            # The platform owner is provisioned by the operator, never public signup.
            if not isinstance(current, dict) or not current.get("gstNo"):
                raise PermissionError("This workspace must be set up by the operator.")
            if payload.get("email") is not None:
                saved_email = str(current.get("email") or "").strip().casefold()
                submitted_email = str(payload["email"]).strip().casefold()
                if saved_email != submitted_email:
                    raise PermissionError("The owner recovery email cannot be changed in Company Settings.")
        if create_only and isinstance(current, dict):
            raise PermissionError("Workspace already exists; log in with its PIN.")
        doc = {**_empty(), **(current or {})}
        if create_only:
            doc["gettingStartedPending"] = True
        if workspace_access_paused(doc) and (_reset_hash is not None or payload.get("pinResetHash")):
            raise ValueError("Workspace access is disabled.")
        if _reset_hash is not None and (
                not secrets.compare_digest(str(doc.get("pinResetHash") or ""), _reset_hash)
                or str(doc.get("pinResetExpiresAt") or "") <= datetime.now(timezone.utc).isoformat()):
            raise ValueError("This PIN reset link is invalid or has expired")
        for key in _FIELDS:
            if key in payload and payload[key] is not None:
                doc[key] = str(payload[key])
        if "currency" in doc:
            try:
                from WEOS.factory.currency import normalize_currency_code

                doc["currency"] = normalize_currency_code(doc.get("currency"))
            except Exception:
                doc["currency"] = str(doc.get("currency") or "INR").strip().upper() or "INR"
        if "quoteWorkType" in payload:
            work_type = payload["quoteWorkType"]
            if work_type not in ("all", "windows", "telescopic", "iron", "railing", "shower", "louver", "pergola", "surface", "ventilator", "bifold"):
                raise ValueError("Choose a supported quote work type.")
            doc["quoteWorkType"] = work_type
        doc["gstNo"] = g
        if payload.get("logoPath") is not None:
            doc["logoPath"] = str(payload["logoPath"]) or None
        if payload.get("logoUrl") is not None:
            doc["logoUrl"] = str(payload["logoUrl"]) or None
        _apply_delete_pin(doc, payload, gst=g)
        _apply_login_pin(doc, payload, gst=g)
        if payload.get("loginSessions") == [] or "loginPin" in payload or "pin" in payload or payload.get("clearLoginPin"):
            _replace_sessions(doc, [], session)
        for key in ("pinResetHash", "pinResetExpiresAt", "pinResetSentTo"):
            if key in payload:
                doc[key] = payload[key]
        doc["updatedAt"] = datetime.now(timezone.utc).isoformat()
        clean = {
            k: v
            for k, v in doc.items()
            if k not in ("persisted", "storage", "hasDeletePin", "hasLoginPin", "hasEmail", "deletePin", "loginPin", "pin")
        }
        return clean

    clean = mutate_json(company_gst_key(g), "company", edit, create=True)
    doc = dict(clean)
    # Auth state belongs only to the GST-scoped authoritative record.
    mirror = {k: v for k, v in clean.items() if k not in
              ("loginSessions", "pinResetHash", "pinResetExpiresAt", "pinResetSentTo")}
    _write_file(mirror)
    _db_put(mirror, key=_COMPANY_KEY)
    try:
        from WEOS.db.durable_store import put_json

        put_json(_ACTIVE_GST_KEY, "company_active", {"gstNo": g})
    except Exception:
        pass
    doc["persisted"] = True
    doc["storage"] = "db"
    return public_company_profile(doc)


def claim_getting_started(gst: str) -> bool:
    """Atomically show the first-run guide only once per newly created workspace."""
    from WEOS.db.durable_store import mutate_json

    claimed = False

    def edit(doc, _session):
        nonlocal claimed
        if isinstance(doc, dict) and doc.get("gettingStartedPending") is True and not workspace_access_paused(doc):
            claimed = True
            return {**doc, "gettingStartedPending": False}
        return doc

    mutate_json(company_gst_key(gst), "company", edit)
    return claimed


def load_company() -> dict[str, Any]:
    """Load active company profile — prefer GST workspace, then legacy key/file."""
    from WEOS.factory.tenant_catalogue import http_request, vendor_gst

    base = _empty()
    if http_request.get():
        gst = vendor_gst.get()
        return load_company_by_gst(gst) or base if gst else base
    active_gst = get_active_gst()
    db_doc = load_company_by_gst(active_gst) if active_gst else None
    if db_doc is None:
        db_doc = _db_get()
    file_doc = _read_file()
    source = None
    if db_doc:
        base.update(db_doc)
        source = "db"
        # Keep filesystem cache warm for logo_file / PDF paths.
        try:
            _write_file({k: v for k, v in base.items() if k not in ("persisted", "storage")})
        except Exception:
            pass
        _ensure_logo_cache()
        # Promote legacy profile into GST key when GSTIN is present.
        g = normalise_gstin(base.get("gstNo"))
        if g and load_company_by_gst(g) is None:
            _db_put({k: v for k, v in base.items() if k not in ("persisted", "storage")}, key=company_gst_key(g))
            source = "db+promoted"
    elif file_doc:
        base.update(file_doc)
        source = "file"
        # Migrate legacy file → DB when possible.
        if _db_put(base):
            source = "file+migrated"
        g = normalise_gstin(base.get("gstNo"))
        if g:
            _db_put({k: v for k, v in base.items() if k not in ("persisted", "storage")}, key=company_gst_key(g))
    base["persisted"] = source in ("db", "file+migrated", "db+promoted")
    base["storage"] = source or "empty"
    if base.get("gstNo"):
        base["gstNo"] = normalise_gstin(base.get("gstNo"))
    base["hasDeletePin"] = bool(str(base.get("deletePinHash") or "").strip())
    base["hasLoginPin"] = bool(str(base.get("loginPinHash") or "").strip())
    return base


def _apply_delete_pin(doc: dict[str, Any], payload: Mapping[str, Any], *, gst: str) -> None:
    """Store hashed delete PIN; never persist the typed PIN."""
    if payload.get("clearDeletePin"):
        doc.pop("deletePinHash", None)
        doc["hasDeletePin"] = False
        return
    if "deletePin" not in payload or payload.get("deletePin") is None:
        return
    pin = str(payload.get("deletePin") or "").strip()
    if not pin:
        return
    doc["deletePinHash"] = hash_delete_pin(pin, gst)
    doc["hasDeletePin"] = True


def _apply_login_pin(doc: dict[str, Any], payload: Mapping[str, Any], *, gst: str) -> None:
    """Store a salted hash; never persist the typed PIN or password."""
    if payload.get("clearLoginPin"):
        doc.pop("loginPinHash", None)
        doc["hasLoginPin"] = False
        return
    raw = payload.get("loginPin")
    if raw is None and "pin" in payload:
        raw = payload.get("pin")
    if raw is None:
        return
    pin = validate_login_pin(raw)
    doc["loginPinHash"] = _new_login_hash(pin, normalise_gstin(gst))
    doc["hasLoginPin"] = True


def save_company(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Save active company; when GSTIN present, also upsert the GST workspace."""
    gst = normalise_gstin(payload.get("gstNo") if payload.get("gstNo") is not None else None)
    if not gst:
        gst = normalise_gstin((load_company() or {}).get("gstNo") or "")
    if gst:
        return save_company_by_gst(gst, payload)

    doc = load_company()
    for key in _FIELDS:
        if key in payload and payload[key] is not None:
            doc[key] = str(payload[key])
    if payload.get("logoPath") is not None:
        doc["logoPath"] = str(payload["logoPath"]) or None
    if payload.get("logoUrl") is not None:
        doc["logoUrl"] = str(payload["logoUrl"]) or None
    _apply_delete_pin(doc, payload, gst="")
    doc["updatedAt"] = datetime.now(timezone.utc).isoformat()
    clean = {k: v for k, v in doc.items() if k not in ("persisted", "storage", "hasDeletePin", "deletePin")}
    _write_file(clean)
    ok = _db_put(clean)
    doc["persisted"] = ok
    doc["storage"] = "db" if ok else "file"
    if not ok:
        _log.warning("Company saved to filesystem only — set DATABASE_URL for durable storage")
    return public_company_profile(doc)


def save_logo(raw: bytes, filename: str | None = None, content_type: str | None = None) -> dict[str, Any]:
    ext = None
    ct = (content_type or "").lower() or None
    if ct and ct in _LOGO_EXT:
        ext = _LOGO_EXT[ct]
    if not ext and filename:
        suffix = Path(filename).suffix.lower()
        if suffix in {".png", ".jpg", ".jpeg", ".webp", ".svg", ".gif"}:
            ext = ".jpg" if suffix == ".jpeg" else suffix
            if not ct:
                ct = {
                    ".png": "image/png",
                    ".jpg": "image/jpeg",
                    ".webp": "image/webp",
                    ".svg": "image/svg+xml",
                    ".gif": "image/gif",
                }.get(ext)
    ext = ext or ".png"
    ct = ct or "image/png"
    from WEOS.factory.tenant_catalogue import vendor_gst
    from WEOS.factory.media_assets import save_media

    gst = vendor_gst.get()
    if gst:
        media = save_media(raw, owner="company", kind="logo", filename=filename, content_type=ct)
        return save_company_by_gst(gst, {"logoPath": media["path"], "logoUrl": media["url"]})
    for old in company_dir().glob("logo.*"):
        try:
            old.unlink()
        except OSError:
            pass
    dest = company_dir() / f"logo{ext}"
    dest.write_bytes(raw)
    try:
        from WEOS.db.durable_store import put_blob

        put_blob(
            _LOGO_KEY,
            kind="company_logo",
            raw=raw,
            content_type=ct,
            filename=f"logo{ext}",
            payload={"ext": ext},
        )
    except Exception:
        _log.exception("company logo DB put failed")
    doc = load_company()
    doc["logoPath"] = str(dest)
    doc["logoUrl"] = "/api/company/logo"
    doc["updatedAt"] = datetime.now(timezone.utc).isoformat()
    clean = {k: v for k, v in doc.items() if k not in ("persisted", "storage")}
    _write_file(clean)
    _db_put(clean)
    return doc


def _ensure_logo_cache() -> Path | None:
    """If DB has a logo blob and the filesystem cache is empty, restore it."""
    existing = list(company_dir().glob("logo.*"))
    if existing:
        return existing[0]
    try:
        from WEOS.db.durable_store import get_blob

        raw, content_type, filename = get_blob(_LOGO_KEY)
    except Exception:
        return None
    if not raw:
        return None
    ext = None
    if filename:
        ext = Path(filename).suffix.lower() or None
    if not ext and content_type:
        ext = _LOGO_EXT.get(content_type.lower())
    ext = ext or ".png"
    dest = company_dir() / f"logo{ext}"
    try:
        dest.write_bytes(raw)
        return dest
    except OSError:
        return None


def default_logo_file() -> Path | None:
    """The bundled CutList wordmark used when the company has no uploaded logo."""
    logo = website_dir() / "cutlist-logo.png"
    return logo if logo.is_file() else None


def logo_file() -> Path | None:
    """Effective logo: the company's uploaded logo when present, else the bundled
    CutList default. Company upload always overrides the default."""
    from WEOS.factory.tenant_catalogue import http_request
    from WEOS.factory.media_assets import media_file

    if http_request.get():
        return media_file("company", "logo") or default_logo_file()
    _ensure_logo_cache()
    doc = load_company()
    p = doc.get("logoPath")
    if p and Path(p).is_file():
        return Path(p)
    for cand in company_dir().glob("logo.*"):
        return cand
    return default_logo_file()


def logo_data_url() -> str | None:
    lf = logo_file()
    if not lf:
        return None
    try:
        raw = lf.read_bytes()
    except OSError:
        return None
    mime = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".webp": "image/webp",
        ".svg": "image/svg+xml",
        ".gif": "image/gif",
    }.get(lf.suffix.lower(), "image/png")
    return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"


PDF_BRANDS = ("marqt", "woodenmax", "allkraft")
PDF_BRAND_LABELS = {
    "marqt": "MAR-QT Style",
    "woodenmax": "WoodenMax",
    "allkraft": "AllKraft",
}


def resolve_pdf_brand(doc: Mapping[str, Any] | None = None, *, gst: str | None = None) -> str:
    """Logged-in company's quote layout only — never a random other brand."""
    if not isinstance(doc, Mapping) or not doc:
        g = normalise_gstin(gst or "")
        doc = (load_company_by_gst(g) if g else None) or load_company() or {}
    raw = str(doc.get("pdfBrand") or doc.get("brand") or "").strip().lower().replace("-", "").replace(" ", "")
    if raw == "mar-qt":
        raw = "marqt"
    if raw in PDF_BRANDS:
        return raw
    blob = " ".join(
        str(doc.get(k) or "")
        for k in ("companyName", "name", "tagline", "gstNo")
    ).lower()
    if "woodenmax" in blob or "wooden max" in blob:
        return "woodenmax"
    if "allkraft" in blob or "all kraft" in blob or "allukraft" in blob:
        return "allkraft"
    if "mar-qt" in blob or "marqt" in blob:
        return "marqt"
    return "marqt"


def company_branding(gst: str | None = None) -> dict[str, Any]:
    """Branding dict for PDF templates. Company name in UPPERCASE for headers.

    When ``gst`` is set, prefer that workspace profile (quote's company GST)
    over the currently open hub — so ALLUKRAFT quotes never print WoodenMax.
    """
    doc: dict[str, Any] = {}
    g = normalise_gstin(gst or "")
    if g:
        by = load_company_by_gst(g)
        if isinstance(by, dict) and (by.get("companyName") or by.get("gstNo")):
            doc = dict(by)
    if not doc:
        doc = load_company()
    name = (doc.get("companyName") or "").strip()
    branding: dict[str, Any] = {}
    if name:
        branding["companyName"] = name.upper()
        branding["logoText"] = name.upper()
    for key in (
        "address", "website", "phone", "email", "tagline", "taxId",
        "state", "stateCode", "pan", "bankDetails", "cin", "terms",
    ):
        val = (doc.get(key) or "").strip()
        if val:
            branding[key] = val
    if tax := displayed_gst(doc.get("gstNo")):
        branding["gstNo"] = tax
    try:
        from WEOS.factory.currency import normalize_currency_code

        branding["currency"] = normalize_currency_code(doc.get("currency") or "INR")
    except Exception:
        branding["currency"] = str(doc.get("currency") or "INR").strip().upper() or "INR"
    branding["pdfBrand"] = resolve_pdf_brand(doc, gst=gst)
    lf = logo_file()
    if lf:
        branding["logoPath"] = str(lf)
    return branding


def bootstrap_company() -> dict[str, Any]:
    """On boot: rehydrate filesystem cache from DB (or migrate file → DB)."""
    doc = load_company()
    _ensure_logo_cache()
    return {"ok": True, "storage": doc.get("storage"), "hasName": bool((doc.get("companyName") or "").strip())}


SESSION_DAYS = 30
INSTALLED_SESSION_IDLE_DAYS = 365
PIN_RESET_HOURS = 1


def clear_active_gst(gst: str | None = None) -> None:
    """Clear the server active-workspace pointer (logout)."""
    want = normalise_gstin(gst) if gst else ""
    current = get_active_gst() or ""
    if want and current and want != current:
        return
    try:
        from WEOS.db.durable_store import put_json

        put_json(_ACTIVE_GST_KEY, "company_active", {"gstNo": ""})
    except Exception:
        _log.exception("clear_active_gst failed")


def iter_company_docs() -> list[dict[str, Any]]:
    """All GST workspace profiles (DB first, then local file)."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    try:
        from WEOS.db.durable_store import list_payloads

        for row in list_payloads(kind="company", prefix="company:gst:") or []:
            payload = row.get("payload") if isinstance(row, dict) else None
            if not isinstance(payload, dict):
                continue
            g = normalise_gstin(payload.get("gstNo"))
            if not g or g in seen:
                continue
            seen.add(g)
            doc = dict(payload)
            doc["gstNo"] = g
            out.append(doc)
    except Exception:
        _log.debug("iter_company_docs DB list skipped", exc_info=True)
    file_doc = _read_file()
    if isinstance(file_doc, dict):
        g = normalise_gstin(file_doc.get("gstNo"))
        if g and g not in seen:
            out.append(dict(file_doc))
    return out


_SESSION_INDEX_PREFIX = "weos:workspace-session:"
_SESSION_INDEX_KIND = "workspace_session"


def _session_key(raw: str) -> str:
    return _SESSION_INDEX_PREFIX + hashlib.sha256(("weos-workspace-index|" + raw).encode()).hexdigest()


def _session_matches(sessions, gst: str, raw: str) -> bool:
    digest = hash_session_token(raw, gst)
    now = datetime.now(timezone.utc).isoformat()
    return any(isinstance(item, dict)
               and secrets.compare_digest(str(item.get("hash") or ""), digest)
               and str(item.get("expiresAt") or "") > now
               for item in sessions or [])


def _replace_sessions(doc, sessions, session):
    # Delete locators for evicted sessions in the same transaction. Old unindexed
    # rows lack indexKey; an old backfilled locator may be stale but never authorizes.
    from sqlalchemy import delete
    from WEOS.db.models import DurableRecord

    keep = {item.get("indexKey") for item in sessions}
    stale = [item["indexKey"] for item in (doc.get("loginSessions") or [])
             if isinstance(item, dict) and isinstance(item.get("indexKey"), str)
             and item["indexKey"].startswith(_SESSION_INDEX_PREFIX)
             and item["indexKey"] not in keep]
    if stale:
        session.execute(delete(DurableRecord).where(DurableRecord.kind == _SESSION_INDEX_KIND,
                                                    DurableRecord.key.in_(stale)))
    doc["loginSessions"] = sessions



def set_workspace_account_status(gst: str, *, actor: str, action: str, expected: str) -> str:
    """Disable access atomically; a deletion request retains all customer data."""
    from WEOS.db.durable_store import mutate_json

    key = normalise_gstin(gst)
    if not key or key == normalise_gstin(actor):
        raise ValueError("You cannot change the owner workspace here.")
    if action not in {"disable", "enable", "request-delete"}:
        raise ValueError("Unknown workspace action.")

    def edit(current, session):
        if not isinstance(current, dict):
            raise FileNotFoundError("Vendor workspace not found.")
        doc = dict(current)
        status = str(doc.get("accountStatus") or "active")
        if status != expected:
            raise ValueError("This vendor’s status changed. Refresh the list and review again.")
        new_status = {"enable":"active", "disable":"disabled", "request-delete":"delete-review"}[action]
        if status == new_status:
            return doc
        _replace_sessions(doc, [], session)
        doc.update(accountStatus=new_status, pinResetHash=None, pinResetExpiresAt=None,
                   accountStatusChangedAt=datetime.now(timezone.utc).isoformat(), accountStatusChangedBy=actor)
        return doc

    updated = mutate_json(company_gst_key(key), "company", edit)
    return str(updated.get("accountStatus") or "active")


def workspace_access_paused(doc: Mapping[str, Any] | None) -> bool:
    return str((doc or {}).get("accountStatus") or "active") in {"disabled", "delete-review"}


def mint_workspace_session(gst: str, *, login_pin: str | None = None,
                           previous_token: str | None = None, installed_app: bool = False) -> str:
    """Persist indexed opaque credentials and the scoped authority atomically."""
    from WEOS.db.durable_store import insert_json_if_missing, mutate_json

    g = normalise_gstin(gst)
    if not g:
        raise ValueError("GSTIN required")
    token = "w2_" + secrets.token_urlsafe(32)
    key = _session_key(token)

    def edit(current, session):
        doc = dict(current or {})
        if workspace_access_paused(doc):
            raise PermissionError("Workspace access is disabled.")
        if login_pin is not None:
            stored = str(doc.get("loginPinHash") or "")
            if not _matches_login_hash(stored, login_pin, g):
                raise PermissionError("Incorrect PIN or password.")
        if previous_token and not _session_matches(doc.get("loginSessions"), g, previous_token.strip()):
            raise PermissionError("Workspace session expired. Log in with its PIN or password.")
        now = datetime.now(timezone.utc)
        sessions = [item for item in (doc.get("loginSessions") or []) if isinstance(item, dict)
                    and str(item.get("expiresAt") or "") > now.isoformat()]
        sessions.append({"hash": hash_session_token(token, g), "indexKey": key,
                         "createdAt": now.isoformat(), "expiresAt": (now + timedelta(days=INSTALLED_SESSION_IDLE_DAYS if installed_app else SESSION_DAYS)).isoformat()})
        _replace_sessions(doc, sessions[-8:], session)
        insert_json_if_missing(session, key, _SESSION_INDEX_KIND, {"gstNo": g})
        return doc

    mutate_json(company_gst_key(g), "company", edit)
    return token


def renew_installed_workspace_session(gst: str, token: str) -> str:
    return renew_workspace_session(gst, token, installed_app=True)


def renew_workspace_session(gst: str, token: str, *, installed_app: bool = False) -> str:
    """Extend only a still-valid credential, without rotating it on refresh."""
    from WEOS.db.durable_store import insert_json_if_missing, mutate_json

    g = normalise_gstin(gst)
    raw = str(token or "").strip()
    if not g or not raw:
        raise PermissionError("Workspace session expired. Log in with its PIN or password.")
    digest = hash_session_token(raw, g)
    key = _session_key(raw)

    def edit(current, session):
        doc = dict(current or {})
        if workspace_access_paused(doc):
            raise PermissionError("Workspace access is disabled.")
        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()
        current_sessions = [item for item in (doc.get("loginSessions") or []) if isinstance(item, dict)
                            and str(item.get("expiresAt") or "") > now_iso]
        previous = next((item for item in current_sessions
                         if secrets.compare_digest(str(item.get("hash") or ""), digest)), None)
        if previous is None:
            raise PermissionError("Workspace session expired. Log in with its PIN or password.")
        days = INSTALLED_SESSION_IDLE_DAYS if installed_app else SESSION_DAYS
        expiry = max(str(previous["expiresAt"]), (now + timedelta(days=days)).isoformat())
        renewed = {**previous, "expiresAt": expiry, "indexKey": key}
        _replace_sessions(doc, [item for item in current_sessions if item is not previous] + [renewed], session)
        if previous.get("indexKey") != key:
            insert_json_if_missing(session, key, _SESSION_INDEX_KIND, {"gstNo": g})
        return doc

    try:
        mutate_json(company_gst_key(g), "company", edit)
    except FileNotFoundError as exc:
        raise PermissionError("Workspace session expired. Log in with its PIN or password.") from exc
    return raw


def gst_for_session_token(token: str | None, *, strict: bool = False) -> str | None:
    """One indexed query for new credentials; transparently backfill old ones."""
    import re
    from sqlalchemy import literal, select
    from sqlalchemy.orm import aliased
    from WEOS.db.durable_store import insert_json_if_missing, mutate_json
    from WEOS.db.engine import init_db, session_scope
    from WEOS.db.models import DurableRecord

    raw = str(token or "").strip()
    legacy = re.fullmatch(r"[A-Za-z0-9_-]{32}", raw)
    if not legacy and not re.fullmatch(r"w2_[A-Za-z0-9_-]{43}", raw):
        return None
    if not init_db().get("ok"):
        if strict:
            raise WorkspaceSessionUnavailable("Workspace storage temporarily unavailable.")
        return None
    key = _session_key(raw)
    company = aliased(DurableRecord)
    locator_gst = DurableRecord.payload["gstNo"].as_string()
    try:
        with session_scope() as session:
            hit = session.execute(select(locator_gst, company.payload["loginSessions"], company.payload["accountStatus"].as_string())
                .outerjoin(company, company.key == literal(_COMPANY_GST_PREFIX) + locator_gst)
                .where(DurableRecord.key == key, DurableRecord.kind == _SESSION_INDEX_KIND)).first()
            if hit is not None:
                gst = normalise_gstin(hit[0])
                return gst if gst and hit[2] not in {"disabled", "delete-review"} and _session_matches(hit[1], gst, raw) else None
            if not legacy:
                return None
            rows = session.execute(select(DurableRecord.payload["gstNo"].as_string(),
                                          DurableRecord.payload["loginSessions"],
                                          DurableRecord.payload["accountStatus"].as_string())
                .where(DurableRecord.kind == "company", DurableRecord.key.like(_COMPANY_GST_PREFIX + "%")))
            found = next((g for g, items, status in rows if normalise_gstin(g)
                          and status not in {"disabled", "delete-review"} and _session_matches(items, g, raw)), None)
        if found:
            def backfill(current, session):
                doc = dict(current or {})
                items = doc.get("loginSessions")
                if workspace_access_paused(doc) or not _session_matches(items, found, raw):
                    raise PermissionError("Session has ended")
                digest = hash_session_token(raw, found)
                doc["loginSessions"] = [{**item, "indexKey": key} if isinstance(item, dict)
                                        and item.get("hash") == digest else item for item in items]
                insert_json_if_missing(session, key, _SESSION_INDEX_KIND, {"gstNo": found})
                return doc

            mutate_json(company_gst_key(found), "company", backfill)
            return found
    except (PermissionError, FileNotFoundError):
        return None
    except Exception:
        _log.exception("Workspace session lookup failed")
        if strict:
            raise WorkspaceSessionUnavailable("Workspace storage temporarily unavailable.")
    return None


def verify_workspace_session(gst: str, token: str | None) -> bool:
    g = normalise_gstin(gst)
    raw = str(token or "").strip()
    if not g or not raw:
        return False
    doc = load_company_by_gst(g) or {}
    return not workspace_access_paused(doc) and _session_matches(doc.get("loginSessions"), g, raw)


def revoke_workspace_session(gst: str, token: str | None = None, *, all_sessions: bool = False) -> None:
    from WEOS.db.durable_store import mutate_json

    g = normalise_gstin(gst)
    if not g:
        return
    digest = hash_session_token(str(token or "").strip(), g)

    def edit(current, session):
        doc = dict(current or {})
        items = [] if all_sessions or not token else [
            item for item in (doc.get("loginSessions") or []) if isinstance(item, dict) and item.get("hash") != digest]
        _replace_sessions(doc, items, session)
        return doc

    try:
        mutate_json(company_gst_key(g), "company", edit)
    except FileNotFoundError:
        return


def mint_pin_reset_token(gst: str) -> str:
    g = normalise_gstin(gst)
    if not g:
        raise ValueError("GSTIN required")
    token = secrets.token_urlsafe(32)
    digest = hashlib.sha256(f"weos-pin-reset|{g}|{token}".encode("utf-8")).hexdigest()
    exp = datetime.now(timezone.utc) + timedelta(hours=PIN_RESET_HOURS)
    save_company_by_gst(
        g,
        {
            "pinResetHash": digest,
            "pinResetExpiresAt": exp.isoformat(),
        },
    )
    return token


def consume_pin_reset_token(token: str, new_pin: str) -> dict[str, Any]:
    """Set a new login PIN from an emailed reset token. Returns the company GST."""
    raw = str(token or "").strip()
    pin = validate_login_pin(new_pin)
    if not raw:
        raise ValueError("Reset link is missing")
    now = datetime.now(timezone.utc).isoformat()
    for doc in iter_company_docs():
        g = normalise_gstin(doc.get("gstNo"))
        stored = str(doc.get("pinResetHash") or "").strip()
        exp = str(doc.get("pinResetExpiresAt") or "")
        if not g or not stored or not exp or exp < now:
            continue
        digest = hashlib.sha256(f"weos-pin-reset|{g}|{raw}".encode("utf-8")).hexdigest()
        if digest != stored:
            continue
        save_company_by_gst(
            g,
            {
                "loginPin": pin,
                "pinResetHash": None,
                "pinResetExpiresAt": None,
                "loginSessions": [],
            },
            _reset_hash=digest,
        )
        return {"ok": True, "gstNo": g, "companyName": doc.get("companyName"), "email": doc.get("email")}
    raise ValueError("This PIN reset link is invalid or has expired")
