"""Stamp / signature image assets for company + customer documents.

Persisted as durable blobs (same pattern as company logo) with a filesystem
cache under ``data_dir()/company`` or ``data_dir()/customers/{slug}``.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Literal

from WEOS.factory.tenant_catalogue import http_request, vendor_gst
from WEOS.paths import data_dir

_log = logging.getLogger("weos.media_assets")

Kind = Literal["stamp", "signature", "logo"]
Owner = Literal["company", "customer"]

_EXT = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
    "image/svg+xml": ".svg",
    "image/gif": ".gif",
}


def _slug(name: str) -> str:
    import re

    s = re.sub(r"[^a-zA-Z0-9]+", "_", (name or "").strip().lower()).strip("_")
    return s or "customer"


def _owner_dir(owner: Owner, customer: str | None = None) -> Path:
    root = data_dir()
    if vendor_gst.get():
        root = root / "vendor-media" / vendor_gst.get()
    if owner == "company":
        d = root / "company"
    else:
        d = root / "customers" / _slug(customer or "customer")
    d.mkdir(parents=True, exist_ok=True)
    return d


def blob_key(owner: Owner, kind: Kind, customer: str | None = None) -> str:
    gst = vendor_gst.get()
    prefix = f"vendor-media:{gst}:" if gst else ""
    if owner == "company":
        return f"{prefix}company:{kind}"
    return f"{prefix}customer:{_slug(customer or 'customer')}:{kind}"


def save_media(
    raw: bytes,
    *,
    owner: Owner,
    kind: Kind,
    customer: str | None = None,
    filename: str | None = None,
    content_type: str | None = None,
) -> dict[str, Any]:
    if not raw:
        raise ValueError("Empty upload")
    if kind not in ("stamp", "signature", "logo"):
        raise ValueError("kind must be stamp or signature")
    ct = (content_type or "").lower() or None
    ext = _EXT.get(ct or "")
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
    folder = _owner_dir(owner, customer)
    for old in folder.glob(f"{kind}.*"):
        try:
            old.unlink()
        except OSError:
            pass
    dest = folder / f"{kind}{ext}"
    dest.write_bytes(raw)
    key = blob_key(owner, kind, customer)
    try:
        from WEOS.db.durable_store import put_blob

        put_blob(
            key,
            kind=f"{owner}_{kind}",
            raw=raw,
            content_type=ct,
            filename=dest.name,
            payload={"owner": owner, "kind": kind, "customer": customer},
        )
    except Exception:
        _log.exception("%s %s DB put failed", owner, kind)
    url = (
        f"/api/company/{kind}"
        if owner == "company"
        else f"/api/customers/{_slug(customer or '')}/{kind}"
    )
    return {"ok": True, "kind": kind, "owner": owner, "path": str(dest), "url": url, "contentType": ct}


def _ensure_cache(owner: Owner, kind: Kind, customer: str | None = None) -> Path | None:
    folder = _owner_dir(owner, customer)
    existing = list(folder.glob(f"{kind}.*"))
    if existing:
        return existing[0]
    try:
        from WEOS.db.durable_store import get_blob

        raw, content_type, filename = get_blob(blob_key(owner, kind, customer))
    except Exception:
        return None
    if not raw:
        return None
    ext = Path(filename).suffix.lower() if filename else None
    if not ext and content_type:
        ext = _EXT.get(content_type.lower())
    ext = ext or ".png"
    dest = folder / f"{kind}{ext}"
    try:
        dest.write_bytes(raw)
        return dest
    except OSError:
        return None


MAX_STAMP_BYTES = 3 * 1024 * 1024


def stamp_png(raw: bytes) -> bytes:
    """Normalize to a transparent-safe PNG without metadata or active content."""
    from io import BytesIO
    from PIL import Image, ImageOps, UnidentifiedImageError

    if not raw or len(raw) > MAX_STAMP_BYTES:
        raise ValueError("Choose a stamp photo up to 3 MB.")
    try:
        with Image.open(BytesIO(raw)) as source:
            if source.format not in {"PNG", "JPEG", "WEBP"} or source.width * source.height > 12_000_000:
                raise ValueError
            image = ImageOps.exif_transpose(source).convert("RGBA")
            image.thumbnail((750, 750))
            out = BytesIO()
            image.save(out, format="PNG", optimize=True)
            return out.getvalue()
    except (ValueError, OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise ValueError("Upload a readable PNG, JPG or WebP stamp.") from exc


def save_company_stamp(raw: bytes | None) -> None:
    from WEOS.db.durable_store import put_blob

    if not vendor_gst.get():
        raise ValueError("Sign in to a company before changing its stamp.")
    # Empty bytes mark explicit deletion, even for old installs with a local copy.
    png = stamp_png(raw) if raw is not None else b""
    if not put_blob(blob_key("company", "stamp"), kind="company_stamp", raw=png,
                    content_type="image/png", filename="stamp.png",
                    payload={"normalizedStamp": True, "deleted": not png}):
        raise RuntimeError("The stamp was not saved. Try again.")


def company_stamp_data(gst: str | None = None) -> bytes | None:
    from WEOS.db.durable_store import get_blob, get_json

    scope = gst or vendor_gst.get()
    if not scope:
        return None
    token = vendor_gst.set(scope)
    try:
        key = blob_key("company", "stamp")
        raw, _, _ = get_blob(key)
        if raw == b"":
            return None
        if raw and (get_json(key) or {}).get("normalizedStamp") is True:
            return raw
        if raw is None:
            # Backward-compatible for stamps uploaded before durable storage.
            legacy = next(iter(_owner_dir("company").glob("stamp.*")), None)
            if legacy and legacy.stat().st_size <= MAX_STAMP_BYTES:
                raw = legacy.read_bytes()
        return stamp_png(raw) if raw else None
    except (OSError, ValueError):
        return None
    finally:
        vendor_gst.reset(token)


def media_file(owner: Owner, kind: Kind, customer: str | None = None) -> Path | None:
    if http_request.get() and not vendor_gst.get():
        return None
    if owner == "company" and kind == "stamp" and vendor_gst.get():
        png = company_stamp_data()
        if not png:
            return None
        from hashlib import sha256
        path = _owner_dir(owner) / ("receipt-stamp-" + sha256(png).hexdigest()[:24] + ".png")
        try:
            if not path.is_file():
                from os import replace
                from tempfile import NamedTemporaryFile
                with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
                    temp.write(png)
                replace(temp.name, path)
            return path
        except OSError:
            return None
    return _ensure_cache(owner, kind, customer)


def media_bytes(owner: Owner, kind: Kind, customer: str | None = None) -> tuple[bytes | None, str | None]:
    path = media_file(owner, kind, customer)
    if not path or not path.is_file():
        return None, None
    mime = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".svg": "image/svg+xml",
        ".gif": "image/gif",
    }.get(path.suffix.lower(), "application/octet-stream")
    try:
        return path.read_bytes(), mime
    except OSError:
        return None, None


def draw_stamp_signature_block(
    c,
    *,
    x: float,
    y: float,
    width: float,
    company_name: str = "",
    customer_name: str = "",
    stamp_path: str | Path | bytes | None = None,
    signature_path: str | Path | None = None,
    company_signature_path: str | Path | None = None,
    left_label: str = "Authorized Signatory",
    right_label: str = "Received by / Customer",
) -> float:
    """Draw a bottom stamp+signature block. ``y`` is the top of the block; returns bottom y."""
    from reportlab.lib.utils import ImageReader

    col_w = (width - 20) / 2.0
    left_x = x
    right_x = x + col_w + 20
    img_h = 48.0
    img_w_max = min(col_w - 8, 120.0)

    def _draw_img(path: str | Path | bytes | None, cx: float, cy: float, max_width: float = img_w_max) -> None:
        from io import BytesIO
        if not path:
            return
        try:
            img = ImageReader(BytesIO(path) if isinstance(path, bytes) else str(path))
            iw, ih = img.getSize()
            if iw <= 0 or ih <= 0:
                return
            scale = min(max_width / float(iw), img_h / float(ih))
            dw, dh = iw * scale, ih * scale
            c.drawImage(img, cx, cy - dh, width=dw, height=dh, mask="auto")
        except Exception:
            pass

    if stamp_path and company_signature_path:
        _draw_img(stamp_path, left_x + 4, y, min(img_w_max, col_w/2-8))
        _draw_img(company_signature_path, left_x + col_w/2 + 4, y, min(img_w_max, col_w/2-8))
    else:
        _draw_img(stamp_path or company_signature_path, left_x + 4, y)
    _draw_img(signature_path, right_x + 4, y)

    c.setStrokeColorRGB(0.55, 0.55, 0.55)
    c.setLineWidth(0.6)
    line_y = y - img_h - 6
    c.line(left_x, line_y, left_x + col_w - 10, line_y)
    c.line(right_x, line_y, right_x + col_w - 10, line_y)
    c.setFillColorRGB(0.25, 0.25, 0.25)
    c.setFont("Helvetica", 8)
    c.drawString(left_x, line_y - 12, left_label)
    c.drawString(right_x, line_y - 12, right_label)
    if company_name:
        c.setFont("Helvetica", 7)
        c.drawString(left_x, line_y - 24, str(company_name)[:40])
    if customer_name:
        c.setFont("Helvetica", 7)
        c.drawString(right_x, line_y - 24, str(customer_name)[:40])
    return line_y - 32


def resolve_doc_images(
    *,
    customer: str | None = None,
) -> dict[str, Path | None]:
    """Company stamp+sign for authorized block; customer stamp+sign when available."""
    co_stamp = media_file("company", "stamp")
    co_sign = media_file("company", "signature")
    cu_stamp = media_file("customer", "stamp", customer) if customer else None
    cu_sign = media_file("customer", "signature", customer) if customer else None
    return {
        "companyStamp": co_stamp,
        "companySignature": co_sign,
        "customerStamp": cu_stamp,
        "customerSignature": cu_sign,
        # Convenience for authorized (left) / received (right). Keep company
        # signature on the company side; never mirror it into the customer side.
        "authImage": co_sign or co_stamp,
        "recvImage": cu_sign or cu_stamp,
    }
