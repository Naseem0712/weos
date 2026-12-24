"""Public ventilator seller estimate using the native private cost engine.

Public wrapper deliberately exposes only selected geometry and selling amounts.
All native costs, rates, costs errors and markup are kept server-side.
"""
from math import isfinite
from WEOS.factory.ventilator_catalogue import DEFAULT_SERIES, DEFAULT_MINIMUM
from WEOS.factory.tenant_catalogue import vendor_gst

PUBLIC_GLASS = {"5mm_frosted_tuff": ("frosted", "5 mm frosted toughened"),
                "5mm_clear_toughened": ("clear", "5 mm clear toughened")}
PUBLIC_FINISH = {"matt_black", "white"}
PUBLIC_LAYOUTS = {"split", "fixed", "full_cutout"}


def options():
    return {"layouts": ["split", "fixed", "full_cutout"], "glass": list(PUBLIC_GLASS),
            "defaultGlass": "5mm_frosted_tuff", "finishes": ["matt_black", "white"],
            "defaultFinish": "matt_black", "series": DEFAULT_SERIES,
            "minimumBillingSqft": DEFAULT_MINIMUM,
            "priceScope": "Supply only; installation and GST excluded."}


def estimate(w, h, qty, layout="split", glass="5mm_frosted_tuff", finish="matt_black", *, include_svg=False):
    from WEOS.factory.ventilator_engine import compute_ventilator, ventilator_svg
    from WEOS.factory.woodenmax_rate_source import WOODENMAX_CATALOGUE_GST

    if not (isinstance(qty, int) and not isinstance(qty, bool) and 1 <= qty <= 20
            and all(isinstance(x, (int, float)) and not isinstance(x, bool) and isfinite(x) and 300 <= x <= 2400
                    and int(x) == x for x in (w, h))):
        raise ValueError("Choose supported whole-millimetre ventilator dimensions and quantity.")
    if layout not in PUBLIC_LAYOUTS or glass not in PUBLIC_GLASS or finish not in PUBLIC_FINISH:
        raise ValueError("Select an available ventilator layout, glazing and finish.")
    colour, label = PUBLIC_GLASS[glass]
    area = w * h / 92903.04
    response = {"product": "ventilator", "width_mm": w, "height_mm": h, "qty": qty,
                "layout": layout, "glass": glass, "finish": finish, "series": DEFAULT_SERIES,
                "area_sqft": round(area * qty, 4), "billable_sqft": round(max(area, 4) * qty, 4),
                "status": "HOLD", "reason": "Complete verified ventilator material and hardware rates are required before pricing."}
    cfg = {"widthMm": w, "heightMm": h, "qty": qty, "mode": "full_cutout" if layout=="full_cutout" else "split",
           "louversSide": "left", "louversFill": "glass",
           "remainFill": "glass" if layout=="fixed" else "top_hung", "colour": finish,
           "sectionSeries": DEFAULT_SERIES, "minimumBillingSqft": DEFAULT_MINIMUM,
           "glassId": glass, "glassColour": colour, "glassLabel": label, "glassThicknessMm": 5,
           "glassToughened": True, "handleName": "D-type", "saleUnit": "sqft",
           "supplyOnly": True, "_publicPricing": True}
    token = vendor_gst.set(WOODENMAX_CATALOGUE_GST)
    try:
        try:
            q = compute_ventilator(cfg)
        except (ValueError, FileNotFoundError):
            return response
        if include_svg:
            response["svg"] = ventilator_svg(cfg, quote=q)
        if (q.get("widthMm"), q.get("heightMm"), q.get("qty"), q.get("sectionSeries")) != (w,h,qty,DEFAULT_SERIES):
            return response
        try:
            sale = compute_ventilator({**cfg, "markupPercent": 100})
        except ValueError:
            missing = {row.get("key") for row in q.get("items", [])
                       if not isinstance(row.get("rate"), (int,float)) or row.get("rate",0) <= 0}
            if "handle" in missing:
                response["reason"] = "Exact D-type top-hung handle catalogue selection is not verified for this package."
            elif "exhaust" in missing:
                response["reason"] = "The selected exhaust opening hardware/fabrication package requires review."
            elif "glass" in missing:
                response["reason"] = "The exact selected glass tariff requires review."
            return response
        total = sale.get("sellingTotal")
        if not isinstance(total, (int,float)) or not isfinite(total) or total <= 0:
            return response
        response.pop("reason", None)
        response.update(status="indicative", currency="INR", unit_before_gst=round(total/qty, 2),
                        total_before_gst=total, scope="supply_only",
                        note="Indicative public selling estimate before GST. Supply only; installation and site verification excluded. Four square feet minimum billable per opening; physical geometry unchanged.")
        return response
    finally:
        vendor_gst.reset(token)
