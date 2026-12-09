"""Workspace defaults for new window drafts; committed lines carry their own rates."""
from collections.abc import Mapping
from math import isfinite

from WEOS.db.durable_store import get_json, put_json

RATE_FIELDS = ("labourPerSft", "installationPerSft")


def valid_window_service_rates(raw):
    if not isinstance(raw, Mapping):
        return None
    parsed = {}
    for field in RATE_FIELDS:
        value = raw.get(field)
        if value is None or value == "" or isinstance(value, bool):
            return None
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
        if not isfinite(number) or number < 0:
            return None
        parsed[field] = number
    return parsed


def line_window_service_rates(line):
    opts = line.get("options")
    supplied = line.get("windowServiceRates")
    if supplied is None and isinstance(opts, Mapping):
        supplied = opts.get("windowServiceRates")
    return valid_window_service_rates(supplied)


def window_service_rates_for_cost(line, costing):
    override = line_window_service_rates(line)
    if override is not None:
        return tuple(override[k] for k in RATE_FIELDS)
    from WEOS.factory.commercial_defaults import installation_per_sft, labour_per_sft

    installation = costing.get("installationPerSft")
    if installation in (None, ""):
        installation = costing.get("installPerSft")
    return labour_per_sft(costing.get("labourPerSft")), installation_per_sft(installation)


def read_workspace_window_service_rates(gst):
    return valid_window_service_rates(get_json(f"workspace-window-service-rates:{gst}"))


def save_workspace_window_service_rates(gst, raw):
    rates = valid_window_service_rates(raw)
    if rates is None:
        raise ValueError("Enter both rates as non-negative ₹/sq ft amounts.")
    if not put_json(f"workspace-window-service-rates:{gst}", "workspace_window_service_rates", rates):
        raise RuntimeError("Rates could not be saved. Try again before adding quote lines.")
    return rates
