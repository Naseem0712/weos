"""Vendor catalogue overrides keyed by the authenticated workspace."""
import copy
import hashlib
import json
import tempfile
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from pathlib import Path
from typing import Any

from WEOS.db.durable_store import get_json, get_json_many, list_payloads, put_json
from WEOS.paths import data_dir

vendor_gst: ContextVar[str | None] = ContextVar("vendor_gst", default=None)
http_request: ContextVar[bool] = ContextVar("http_request", default=False)


# Only populated while building a product list. Quotes and subsequent requests
# continue reading current vendor data without a shared or long-lived cache.
_product_read_batch: ContextVar[tuple[str, dict[str, dict[str, Any]]] | None] = ContextVar(
    "vendor_product_read_batch", default=None
)



_export_reads: ContextVar[dict[tuple[Any, ...], Any] | None] = ContextVar(
    "vendor_export_reads", default=None
)


def memoize_export_catalogue_reads(func):
    """Reuse tenant catalogue lookups only within one synchronous export."""
    @wraps(func)
    def wrapped(*args, **kwargs):
        token = _export_reads.set({})
        try:
            return func(*args, **kwargs)
        finally:
            _export_reads.reset(token)
    return wrapped

def calculation_snapshot(key, load):
    """Reuse an internal read-only input inside the current calculation only."""
    memo = _export_reads.get()
    if memo is None:
        return load()
    scoped = (vendor_gst.get(), "calculation_snapshot", key)
    if scoped not in memo:
        memo[scoped] = load()
    return memo[scoped]


def memoize_export_normalization(func):
    """Reuse exact JSON profile normalization during this export only.

    These calculators return mutable dictionaries. Never share a result with
    another line, workspace or export, and don't cache non-JSON caller inputs.
    """
    @wraps(func)
    def wrapped(raw):
        memo = _export_reads.get()
        if memo is None or type(raw) is not dict:
            return func(raw)
        # Prefix this namespace away from the existing catalogue row keys.
        try:
            encoded = json.dumps(raw, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError, RecursionError):
            return func(raw)
        if len(encoded) > 131072:
            return func(raw)
        key = (vendor_gst.get(), func, encoded)
        hit = memo.get(key)
        if hit is not None and hit[0] == raw:
            return copy.deepcopy(hit[1])
        result = func(raw)
        if len(memo) < 512:
            memo[key] = (copy.deepcopy(raw), copy.deepcopy(result))
        return result
    return wrapped


def memoize_export_section(func):
    """Fast path for repeated flat section rows; a fresh dict per caller."""
    @wraps(func)
    def wrapped(raw):
        memo = _export_reads.get()
        scalar_types = (str, int, float, bool, type(None))
        if memo is None or type(raw) is not dict or len(raw) > 50:
            return func(raw)
        if any(type(k) is not str or type(v) not in scalar_types or
               isinstance(v, str) and len(v) > 2048 for k, v in raw.items()):
            return func(raw)
        key = (vendor_gst.get(), func, repr(raw))
        if key in memo:
            return dict(memo[key])
        result = func(raw)
        if len(memo) < 512:
            memo[key] = dict(result)
        return result
    return wrapped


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


def prefetch_calculation_reads(items: list[tuple[str, str]]) -> None:
    """Prime selected exact reads within this calculation for its current tenant only."""
    gst = vendor_gst.get()
    memo = _export_reads.get()
    if not gst or memo is None:
        return
    requested = {
        _prefix(kind) + item_id: (gst, kind, item_id)
        for kind, item_id in items
        if item_id and (gst, kind, item_id) not in memo
    }
    if not requested:
        return
    rows = get_json_many(list(requested))
    if rows is not None:
        for key, scoped in requested.items():
            memo[scoped] = rows.get(key)


def read(kind: str, item_id: str) -> dict[str, Any] | None:
    gst = vendor_gst.get()
    if gst:
        batch = _current_product_batch(kind)
        if batch is not None:
            row = batch.get(item_id)
        else:
            memo = _export_reads.get()
            if memo is None:
                row = get_json(_prefix(kind) + item_id)
            else:
                key = (gst, kind, item_id)
                if key not in memo:
                    memo[key] = get_json(_prefix(kind) + item_id)
                # Callers can modify nested values; don't let one line change another.
                row = copy.deepcopy(memo[key])
        if isinstance(row, dict):
            return row
    return None


def write(kind: str, item_id: str, row: dict[str, Any]) -> None:
    if not vendor_gst.get() or not put_json(_prefix(kind) + item_id, "vendor_catalogue", row):
        raise RuntimeError("Could not persist vendor catalogue change")
    memo = _export_reads.get()
    if memo is not None:
        memo.pop((vendor_gst.get(), kind, item_id), None)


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
