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
from WEOS.factory.ventilator_presets import PRESETS, SERIES, FAN_PLACEMENTS
PUBLIC_LAYOUTS = set(PRESETS)


def _glass_specifications(series):
    from WEOS.factory.woodenmax_window_preview import casement_glass_rows
    rows=casement_glass_rows(series)
    return [{"id":"5mm_frosted_tuff","label":"5 mm frosted toughened","overallMm":5}]+[r for r in rows if r["id"]!="5mm_frosted_tuff"]

def options():
    by_series={s:_glass_specifications(s) for s in SERIES}
    return {"layouts": list(PRESETS), "seriesOptions": list(SERIES), "glass": [g["id"] for g in by_series[DEFAULT_SERIES]],
            "glassBySeries":{s:[g["id"] for g in v] for s,v in by_series.items()},"glassSpecificationsBySeries":by_series,
            "maximumGlassThicknessBySeries":{SERIES[0]:24,SERIES[1]:30},
            "defaultGlass": "5mm_frosted_tuff", "finishes": ["matt_black", "white"],
            "defaultFinish": "matt_black", "series": DEFAULT_SERIES,
            "fanPlacements":list(FAN_PLACEMENTS),"defaultFanPlacement":"below_louvers",
            "minimumBillingSqft": DEFAULT_MINIMUM,
            "editableFields": {"vent_series":"Select a published casement series", "divider_width_mm":"Nominal left module width for two-bay presets", "top_height_mm":"Nominal top row height for top-hung/fan/bottom-fixed", "fan_diameter_mm":"Whole-mm opening diameter for fan layouts; verify actual hole and hardware", "orientation":"left or right for side-by-side presets", "exhaust":"Boolean, optional only for side_louver", "fan_placement":"Separate bay below/above/left/right of louvers (default below), or existing fixed glass cutout", "fan_bay_mm":"Optional clear fan bay dimension along the selected split axis; hardware fit still requires verification"},
            "priceScope": "Supply only; installation and GST excluded."}


def estimate(w, h, qty, layout="split", glass="5mm_frosted_tuff", finish="matt_black", *, include_svg=False, series=DEFAULT_SERIES, fan_diameter_mm=None, divider_width_mm=None, top_height_mm=None, orientation=None, exhaust=False, fan_placement=None, fan_bay_mm=None):
    from WEOS.factory.ventilator_engine import compute_ventilator, ventilator_svg
    from WEOS.factory.woodenmax_rate_source import WOODENMAX_CATALOGUE_GST

    if not (isinstance(qty, int) and not isinstance(qty, bool) and 1 <= qty <= 20
            and all(isinstance(x, (int, float)) and not isinstance(x, bool) and isfinite(x) and 300 <= x <= 2400
                    and int(x) == x for x in (w, h))):
        raise ValueError("Choose supported whole-millimetre ventilator dimensions and quantity.")
    if layout not in PUBLIC_LAYOUTS or finish not in PUBLIC_FINISH or series not in SERIES:
        raise ValueError("Select an available ventilator layout, glazing and finish.")
    fan_layout = layout in {"full_cutout","top_hung_fan_bottom_fixed"} or (layout=="side_louver" and exhaust)
    side_layout = layout in {"split","fixed","side_louver","top_hung_fan_bottom_fixed"}
    if not isinstance(exhaust,bool) or (exhaust and layout!="side_louver"):
        raise ValueError("Additional exhaust is only selectable on the side-louver preset.")
    side_fan=layout=="side_louver" and exhaust
    if fan_placement is not None and (not side_fan or fan_placement not in FAN_PLACEMENTS):
        raise ValueError("Fan placement is selectable only for the side-louver exhaust preset.")
    if fan_bay_mm is not None and (not side_fan or fan_placement=="glass_cutout" or isinstance(fan_bay_mm,bool) or not isinstance(fan_bay_mm,(int,float)) or not isfinite(fan_bay_mm) or fan_bay_mm<=0 or fan_bay_mm>=max(w,h)):
        raise ValueError("Enter an applicable positive clear separate fan bay dimension.")
    if orientation is not None and (not side_layout or orientation not in {"left","right"}):
        raise ValueError("Choose a compatible left/right orientation.")
    for name, value, cap, applicable in (
        ("fan diameter",fan_diameter_mm,min(w,h),fan_layout),
        ("left divider width",divider_width_mm,w,side_layout),
        ("top height",top_height_mm,h,layout=="top_hung_fan_bottom_fixed")):
        if value is not None and (not applicable or isinstance(value,bool) or not isinstance(value,(int,float)) or not isfinite(value) or int(value)!=value or not 0<value<cap):
            raise ValueError(f"Invalid or incompatible {name}.")
    spec=next((g for g in _glass_specifications(series) if g["id"]==glass),None)
    if spec is None:
        from WEOS.api.public_mcp import PublicSelectionError
        raise PublicSelectionError("unsupported_glass","Selected glass is outside this series' exact catalogue or exceeds its maximum overall thickness.")
    colour,label=("frosted",spec["label"])
    tough=True
    if glass!="5mm_frosted_tuff":
        from WEOS.factory.glass_catalogue import get_glass
        scope=vendor_gst.set(WOODENMAX_CATALOGUE_GST)
        try:
            record=get_glass(glass)
            colour=str(record.get("colour") or "clear");tough=bool(record.get("toughened"))
        finally:vendor_gst.reset(scope)
    area = w * h / 92903.04
    response = {"product": "ventilator", "width_mm": w, "height_mm": h, "qty": qty,
                "layout": layout, "glass": glass, "finish": finish, "series": series,
                "area_sqft": round(area * qty, 4), "billable_sqft": round(max(area, 4) * qty, 4),
                "status": "HOLD", "reason": "Complete verified ventilator material and hardware rates are required before pricing.", "hold_code":"catalogue_components_missing"}
    cfg = {"widthMm": w, "heightMm": h, "qty": qty, "mode": "full_cutout" if layout=="full_cutout" else "split",
           "louversSide": "left", "louversFill": "glass",
           "remainFill": "glass" if layout=="fixed" else "top_hung", "colour": finish,
           "sectionSeries": series, "minimumBillingSqft": DEFAULT_MINIMUM,
           "layoutPreset": layout, "fanDiameterMm": fan_diameter_mm if fan_diameter_mm is not None else 200,
           "exhaust": exhaust, "louversSide": orientation or "left",
           "leftWidthMm": divider_width_mm, "topHeightMm": top_height_mm,
           **({"fanPlacement":fan_placement or "below_louvers","fanBayMm":fan_bay_mm} if side_fan else {}),
           "glassId": glass, "glassColour": colour, "glassLabel": label, "glassThicknessMm": spec["overallMm"],
           "glassToughened": tough, "handleName": "D-type", "saleUnit": "sqft",
           "supplyOnly": True, "_publicPricing": True}
    token = vendor_gst.set(WOODENMAX_CATALOGUE_GST)
    try:
        try:
            q = compute_ventilator(cfg)
        except (ValueError, FileNotFoundError) as exc:
            response["reason"] = ("The selected fan opening does not fit the available clear bay. Enlarge the bay or select direct glass cutout."
                                  if "Fan opening" in str(exc) else "Selected dimensions or specification cannot be sized with the verified casement preset.")
            response["hold_code"]="unsupported_dimensions"
            return response
        if include_svg:
            response["svg"] = ventilator_svg(cfg, quote=q)
        response["geometry_status"] = q["geometryStatus"]
        response["selected_dimensions"] = {}
        if side_layout:
            response["selected_dimensions"].update(left_divider_nominal_mm=divider_width_mm if divider_width_mm is not None else w/2,
                                                   orientation=orientation or "left")
        if layout=="top_hung_fan_bottom_fixed":
            response["selected_dimensions"]["top_nominal_height_mm"]=top_height_mm if top_height_mm is not None else h/2
        if fan_layout:
            response["selected_dimensions"]["fan_diameter_mm"]=q["presetPlan"]["fanDiameterMm"]
        if layout=="side_louver": response["selected_dimensions"]["exhaust"]=exhaust
        if side_fan:
            response["selected_dimensions"]["fan_placement"]=q["presetPlan"]["fanPlacement"]
            if fan_bay_mm is not None: response["selected_dimensions"]["fan_bay_mm"]=fan_bay_mm
            response["fan_bay_clear_mm"]=q["presetPlan"].get("fanBayMm")
        response["clear_bays"]=[{"role": p["role"],"width_mm":round(p["widthMm"],2),"height_mm":round(p["heightMm"],2)} for p in q["panels"]]
        if q["geometryStatus"] == "HOLD":
            response["fabrication_note"] = "Selected fan/louver fabrication requires verification before manufacturing or glass toughening."
        if (q.get("widthMm"), q.get("heightMm"), q.get("qty"), q.get("sectionSeries")) != (w,h,qty,series):
            return response
        try:
            sale = compute_ventilator({**cfg, "markupPercent": 100})
        except ValueError:
            missing = {row.get("key") for row in q.get("items", [])
                       if not isinstance(row.get("rate"), (int,float)) or row.get("rate",0) <= 0}
            if q.get("missingClip"):
                response["reason"]="The matching DGU glazing bead/clip has no verified catalogue component or rate."
                response["hold_code"]="catalogue_components_missing"
            elif "handle" in missing:
                response["reason"] = "Exact D-type top-hung handle catalogue selection is not verified for this package."
            elif "louvers" in missing:
                response["reason"] = "Selected louver blade and retention package has no verified matching rate."
                response["hold_code"]="louver_package_missing"
            elif "exhaust" in missing or "fan_mount" in missing:
                response["reason"] = "The selected exhaust opening and dedicated fan bay mounting/infill package require review."
                response["hold_code"]="fan_package_missing"
            elif "glass" in missing:
                response["reason"] = "The exact selected glass tariff requires review."
                response["hold_code"]="glass_tariff_missing"
            return response
        total = sale.get("sellingTotal")
        if not isinstance(total, (int,float)) or not isfinite(total) or total <= 0:
            return response
        response.pop("reason", None)
        response.pop("hold_code",None)
        response.update(status="indicative", currency="INR", unit_before_gst=round(total/qty, 2),
                        total_before_gst=total, scope="supply_only",
                        note="Indicative public selling estimate before GST. Supply only; installation and site verification excluded. Four square feet minimum billable per opening; physical geometry unchanged.")
        return response
    finally:
        vendor_gst.reset(token)
