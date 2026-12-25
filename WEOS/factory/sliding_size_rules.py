"""Owner-confirmed size envelope. No unverified stock/splice or load approval."""
from math import isfinite
from WEOS.factory.glass_compatibility import series_key

FT_MM = 304.8
# API resource guard, NOT a physical width constraint on standard sliding series.
ONLINE_WIDTH_MM = 100000
RULES = {
    "25mm_prestige": {"maximumHeightMm":round(9*FT_MM,1)},
    "27mm_domal": {"maximumHeightMm":round(9*FT_MM,1)},
    "29mm_premium": {"maximumHeightMm":round(9*FT_MM,1)},
    "35mm_gulf": {"maximumHeightMm":round(12*FT_MM,1)},
    "minimul": {"maximumHeightMm":round(12*FT_MM,1), "maximumWidthByShuttersMm":{"2":round(12*FT_MM,1),"4":round(24*FT_MM,1)},
                "nominalMaximumShutterWidthMm":round(6*FT_MM,1)},
}
PUBLIC_SERIES={"s25":"25mm_prestige","domal27":"27mm_domal","s29":"29mm_premium",
               "gulf35":"35mm_gulf","minimal":"minimul"}


def size_issue(series, width, height, shutters=2):
    rule=RULES.get(series_key(series))
    if not rule:
        return None
    try:
        w,h=float(width),float(height)
    except (ValueError,TypeError):
        return "Enter positive finite opening dimensions in millimetres."
    if not isfinite(w) or not isfinite(h) or min(w,h)<=0:
        return "Enter positive finite opening dimensions in millimetres."
    if h > rule["maximumHeightMm"]+1e-6:
        return f"{series_key(series)} maximum opening height is {rule['maximumHeightMm']/FT_MM:g} ft ({rule['maximumHeightMm']:g} mm)."
    if "maximumWidthByShuttersMm" in rule:
        try:
            n=float(shutters)
            key=str(int(n)) if n.is_integer() else ""
        except (ValueError,TypeError,OverflowError):
            key=""
        limit=rule["maximumWidthByShuttersMm"].get(key)
        if limit is None:
            return "MINIMUL supports exactly two or four glass shutters."
        if w > limit+1e-6:
            return f"MINIMUL {key}-shutter maximum opening width is {limit/FT_MM:g} ft ({limit:g} mm); maximum nominal width 6 ft per shutter."
    return None


def public_size_limits(product):
    series=PUBLIC_SERIES.get(product)
    if not series:
        return None
    rule=RULES[series]
    return {"width_mm":[800 if product=="minimal" else 300,max(rule.get("maximumWidthByShuttersMm",{}).values(), default=ONLINE_WIDTH_MM)],
            "height_mm":[800 if product=="minimal" else 300,rule["maximumHeightMm"]],"quantity_max":20}


def dimension_cost_hold(issue):
    from WEOS.factory.glass_compatibility import incompatible_cost
    return dict(incompatible_cost(issue),reason="unsupported_dimensions")


def stock_join_advisory(message):
    return str(message).startswith("Long opening: confirm continuous stock or approved track/profile join")
