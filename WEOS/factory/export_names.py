"""Consistent, Windows-safe names for quote and workshop files."""
import re
import unicodedata
from urllib.parse import quote


def _clean(value):
    value = unicodedata.normalize("NFC", str(value or ""))
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]+', "-", value)
    value = re.sub(r"\s+", " ", value).strip(" .-")
    return "" if value == "—" else value


def _trim(value, limit):
    return value.encode("utf-8")[:limit].decode("utf-8", "ignore").rstrip(" .-")


def export_stem(kind, *, customer=None, number=None, fallback=None):
    # Fit Windows filename limits even for a long UTF-8 customer name.
    party = _trim(_clean(customer) or _clean(fallback) or "Customer", 135)
    if kind == "order":
        return f"{party} - Order"
    if kind == "cutlist":
        return f"Cutlist - {party}"
    if kind == "factory":
        return f"{party} - Factory"
    ref = _trim(_clean(number) or _clean(fallback) or "Quote", 99)
    return f"{party} - {ref}"


def export_disposition(disposition, name):
    fallback = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    ext = "." + name.rsplit(".", 1)[-1]
    fallback = re.sub(r"[^A-Za-z0-9._ -]+", "-", fallback.removesuffix(ext)).strip(" .-")
    return f'{disposition}; filename="{fallback or "CutList"}{ext}"; filename*=UTF-8\'\'{quote(name, safe="")}'
