"""One packing charge and one transport charge per quote."""
from collections.abc import Mapping
from math import isfinite

KINDS = ("packing", "transport")


def _nonnegative(value, ceiling, default=0):
    try:
        value = float(value)
    except (ValueError, TypeError, OverflowError):
        return default
    return value if isfinite(value) and 0 <= value <= ceiling else default


def normalize_quote_charges(value):
    value = value if isinstance(value, Mapping) else {}
    output = {}
    for kind in KINDS:
        charge = value.get(kind)
        if not isinstance(charge, Mapping):
            continue
        by_rate = charge.get("mode") == "rate"
        qty = round(_nonnegative(charge.get("qty"), 10_000_000), 4) if by_rate else 1
        rate = round(_nonnegative(charge.get("rate"), 1_000_000_000), 2)
        if qty > 0 and rate > 0:
            output[kind] = {"mode": "rate" if by_rate else "flat", "qty": qty, "rate": rate,
                            "amount": round(qty * rate, 2)}
    return output


def quote_charges_amount(value):
    return round(sum(charge["amount"] for charge in normalize_quote_charges(value).values()), 2)
