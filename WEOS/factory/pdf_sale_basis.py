"""Equivalent display units for customer PDFs. Never a pricing input."""
from math import isfinite
from collections.abc import Mapping

UNIT_LABELS = {"sqft": "sq ft", "sqm": "sq m", "opening": "unit", "kg": "kg",
               "rft": "running ft", "rmt": "running m"}
ALIASES = {"sft": "sqft", "sqmt": "sqm", "m²": "sqm", "unit": "opening",
           "pc": "opening", "nos": "opening", "each": "opening"}


def pdf_unit(value):
    key = str(value or "").strip().lower()
    return ALIASES.get(key, key)


def _positive(value):
    try:
        num = float(value)
    except (TypeError, ValueError, OverflowError):
        return 0
    return num if isfinite(num) and num > 0 else 0


def pdf_billable(line, unit, *, width, height, qty):
    """Use physical dimensions or a complete weight; don't extrapolate missing kg."""
    from WEOS.factory.line_kind import is_railing_cart_line
    opts = line.get("options") or {}
    sale = line.get("selling") or {}
    configured = line.get("commercial") or {}
    if not isinstance(configured, Mapping):
        configured = {}
    if unit == "opening":
        return qty
    if unit == "kg":
        # Use verified commercial weight for special products; only a
        # complete assembly weight for the ordinary window/partition quote.
        q = line.get("gate") or opts.get("gateQuote") or opts.get("showerQuote") or {}
        per = _positive(configured.get("unitWeightKg"))
        if not per and isinstance(q, Mapping):
            c = q.get("commercial") or {}
            if (_positive(q.get("widthMm")), _positive(q.get("heightMm"))) == (width,height):
                per = _positive(c.get("unitWeightKg"))
        if not per:
            from WEOS.factory.window_weight import unit_weight_for_line
            per = _positive(unit_weight_for_line(line).get("totalKg"))
        if not per and pdf_unit(sale.get("saleUnit")) == "kg":
            return _positive(sale.get("billableQty"))
        return per * qty
    # Railing is sold by linear run, other configured openings use their perimeter.
    if unit in ("rft", "rmt"):
        railing = is_railing_cart_line(line)
        rq = opts.get("railingQuote") or {}
        length = (_positive(rq.get("lengthMm")) or width) if railing else 2 * (width+height)
        return length * qty / (304.8 if unit == "rft" else 1000) if width > 0 and (railing or height > 0) else 0
    shower = opts.get("showerQuote") or line.get("shower") or {}
    if isinstance(shower, Mapping) and shower.get("showerDesigner"):
        sqft = _positive(shower.get("areaSqft")) * qty
        return sqft if unit == "sqft" else sqft / 10.7639 if unit == "sqm" else 0
    area = width * height * qty / 1e6 if width > 0 and height > 0 else 0
    return area * 10.7639 if unit == "sqft" else area if unit == "sqm" else 0
