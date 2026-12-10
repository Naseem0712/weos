"""Vendor catalogue overrides keyed by the authenticated workspace."""
import hashlib
import json
import tempfile
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from WEOS.db.durable_store import get_json, list_payloads, put_json
from WEOS.paths import data_dir

vendor_gst: ContextVar[str | None] = ContextVar("vendor_gst", default=None)
http_request: ContextVar[bool] = ContextVar("http_request", default=False)


# Only populated while building a product list. Quotes and subsequent requests
# continue reading current vendor data without a shared or long-lived cache.
_product_read_batch: ContextVar[tuple[str, dict[str, dict[str, Any]]] | None] = ContextVar(
    "vendor_product_read_batch", default=None
)


def _current_product_batch(kind: str) -> dict[str, dict[str, Any]] | None:
    batch = _product_read_batch.get()
    return batch[1] if kind == "products" and batch and batch[0] == vendor_gst.get() else None


@contextmanager
def batch_product_reads():
    gst = vendor_gst.get()
    if not gst or _current_product_batch("products") is not None:
        yield
        return
    prefix = _prefix("products")
    rows = {
        row["key"][len(prefix):]: row["payload"]
        for row in list_payloads("vendor_catalogue", prefix=prefix)
        if row["key"].startswith(prefix) and isinstance(row.get("payload"), dict)
    }
    token = _product_read_batch.set((gst, rows))
    try:
        yield
    finally:
        _product_read_batch.reset(token)


def _prefix(kind: str) -> str:
    return f"vendor-catalogue:{vendor_gst.get()}:{kind}:"


def read(kind: str, item_id: str) -> dict[str, Any] | None:
    if vendor_gst.get():
        batch = _current_product_batch(kind)
        row = batch.get(item_id) if batch is not None else get_json(_prefix(kind) + item_id)
        if isinstance(row, dict):
            return row
    return None


def write(kind: str, item_id: str, row: dict[str, Any]) -> None:
    if not vendor_gst.get() or not put_json(_prefix(kind) + item_id, "vendor_catalogue", row):
        raise RuntimeError("Could not persist vendor catalogue change")


def merge(kind: str, shared: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not vendor_gst.get():
        return shared
    rows = {item["id"]: item for item in shared if isinstance(item, dict) and item.get("id")}
    batch = _current_product_batch(kind)
    overrides = batch.values() if batch is not None else (
        record["payload"] for record in list_payloads("vendor_catalogue", prefix=_prefix(kind))
    )
    for item in overrides:
        if item.get("_hidden"):
            rows.pop(item["id"], None)
        else:
            rows[item["id"]] = item
    return list(rows.values())


def product_bundle_path(item_id: str) -> Path | None:
    """Materialize a durable bundle as an immutable directory for legacy readers."""
    row = read("products", item_id)
    if row is None:
        return None
    files = row["files"]
    digest = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    folder = data_dir() / "vendor-product-cache" / str(vendor_gst.get()) / digest
    if not folder.is_dir():
        folder.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder.parent) as scratch:
            staging = Path(scratch) / "product"
            staging.mkdir()
            for name, content in files.items():
                relative = Path(name)
                if relative.is_absolute() or ".." in relative.parts:
                    raise ValueError("Invalid product bundle path")
                file = staging / relative
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(content, encoding="utf-8")
            try:
                staging.rename(folder)
            except OSError:
                if not folder.is_dir():
                    raise
    return folder
