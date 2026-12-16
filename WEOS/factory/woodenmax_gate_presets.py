"""Strict catalogue-backed costing for selectable WoodenMax fixed louver layouts."""
import math
from collections.abc import Mapping

COLLAPSIBLE = "woodenmax-collapsible-3-plus-1"
WOODENMAX_FIXED = {
    "woodenmax-fixed-vertical-louvers": "vertical",
    "woodenmax-fixed-horizontal-louvers": "horizontal",
}


def _rate(value, *, positive=False):
    if isinstance(value, bool) or value is None or value == "":
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) and (0 < result if positive else 0 <= result) else None


def prepare_fixed_preset(cfg, get_section, read, workspace, *, coating_enabled):
    preset = cfg.get("woodenmaxPreset")
    folding = preset == COLLAPSIBLE
    if folding and (cfg.get("bayType") != "folding_door" or cfg.get("foldLeft") != 3 or cfg.get("foldRight") != 1
                    or cfg.get("fillType") != "grill" or cfg.get("grillOrientation") != "vertical"
                    or cfg.get("grillStyle", "straight") != "straight"):
        raise ValueError("The WoodenMax collapsible draft requires 3+1 hinged leaves and a straight vertical grill.")
    if not folding and (preset not in WOODENMAX_FIXED or cfg.get("bayType") != "fixed_louvers"):
        raise ValueError("This WoodenMax layout is reference-only or unsupported by the Iron Works estimator.")
    if not folding and cfg.get("louverOrientation") != WOODENMAX_FIXED[preset]:
        raise ValueError("Use the matching vertical or horizontal WoodenMax layout.")
    if cfg.get("louverPattern") or cfg.get("customMembers") or cfg.get("midPillarEnabled"):
        raise ValueError("The supplied preset is a single framed row of uniform louvers. Use the standard editor for a custom layout.")
    out = {k: v for k, v in cfg.items() if k not in {
        "msRatePerKg", "msBarWeightKg", "msStockFt", "alRatePerBar", "alStockFt",
        "msSectionId", "alSectionId", "makingInstallRate", "powderRate",
        "hardware", "hardwarePackage", "hardwarePackageAmount",
    }}
    issues = (["Geometry draft only: the rated folding hardware, mounting and pre-fabrication site checks are not verified for this WoodenMax layout."] if folding else [])
    roles = (("75 × 75 × 3 mm MS frame", "frameSectionId"), ("12 mm MS round grill bar", "grillSectionId")) if folding else (
        ("Outer frame", "frameSectionId"), ("Louvers", "louverSectionId"), ("12 mm MS support rod", "supportSectionId"),
    )
    if not folding:
        out["supportSectionId"] = "ms_round_12"
    for label,key in roles:
        sid = out.get(key)
        if not isinstance(sid, str) or len(sid) > 160:
            raise ValueError(f"{label}: choose a real MS hollow section from your Data Basis.")
        card = get_section(sid)
        if not isinstance(card, Mapping) or card.get("sectionId") != sid or (
            str(card.get("material") or "").lower() not in {"mild_steel", "ms", "iron", "steel"}
        ):
            raise ValueError(f"{label}: choose the matching MS section from your Data Basis.")
        dims = tuple(_rate(card.get(k), positive=True) for k in ("widthMm", "heightMm", "thicknessMm"))
        if folding:
            if key == "frameSectionId" and (card.get("shape") != "hollow_sq" or dims != (75.0,75.0,3.0)):
                raise ValueError("Choose the actual 75 × 75 × 3 mm MS frame for this collapsible draft.")
            if key == "grillSectionId" and (card.get("shape") != "solid_round" or dims[0] != 12.0):
                raise ValueError("Choose the actual 12 mm solid MS round grill bar for this collapsible draft.")
        elif key == "supportSectionId":
            if card.get("shape") != "solid_round" or dims[0] != 12.0:
                raise ValueError("This layout requires a 12 mm solid MS support rod.")
        elif card.get("shape") not in {"hollow_sq", "hollow_rect"}:
            raise ValueError(f"{label}: choose an available MS rectangular or square hollow section.")
        vendor = read("structural", sid) if workspace else None
        if not isinstance(vendor, Mapping) or _rate(vendor.get("purchaseRate"), positive=True) is None:
            issues.append(f"{label}: set the purchase rate on this section in your workspace Data Basis.")
    if not workspace:
        issues.insert(0, "Sign in to your workspace to price this WoodenMax layout.")
    elif cfg.get("woodenmaxRatesConfirmed") is not True:
        issues.append("Verify the section and support-rod purchase rates in your workspace Data Basis and tick the confirmation.")
    fab = _rate(out.get("fabRatePerSft"), positive=True)
    if fab is None:
        issues.append("Enter your fabrication rate for this supply-only panel.")
    coat = _rate(out.get("coatingRate"))
    if coating_enabled and coat is None:
        issues.append("Enter your coating rate, or select an uncoated finish.")
    out.update(
        hardwareUsePackage=False, hardwarePackageAmount=0, fabRatePerSft=fab if fab is not None else -1,
        coatingRate=coat if coat is not None else 0, supportRodCount=0,
        quoteScope="Supply only; anchors and site installation excluded.",
        louverSpacingMode="fixed_gap", spacingMode="fixed_gap",
    )
    if folding:
        out.update(leafFrameSectionId=out["frameSectionId"], wallPostSectionId=out["frameSectionId"],
                   leftGateWidthMm=None, rightGateWidthMm=None, louverSectionId=None,
                   chokhatEnabled=False, directWallMount=False, wallPostCount=2,
                   quoteScope="Geometry draft only; no fabrication, mounting or sales approval.")
    return out, issues


def hide_unverified_preset_prices(quote, preset, issues):
    """Keep real geometry and weights; suppress any provisional/default amounts."""
    ready = not issues and quote["cost"]["factoryReady"] and quote["weight"]["complete"]
    quote["woodenmaxPreset"] = {"id": preset, "ready": ready}
    if not ready:
        if not quote["incomplete"]:
            quote["incomplete"] = ["Complete workspace purchase rates and weight of all selected sections."]
        quote["ok"] = False
        cost = quote["cost"]
        cost.update(factoryReady=False, incomplete=list(quote["incomplete"]))
        for key in ("iron", "aluminium", "coating", "hardware", "fabricationInstall", "total", "perSft", "breakdown"):
            cost[key] = None
        for key in ("selling", "sellingTotal", "sellingPerSft", "costPerSft"):
            quote[key] = None
        quote["rates"] = {}
        quote["coating"].update(amount=None, rate=None)
        for row in quote.get("hardware", []):
            row.update(unitRate=None, amount=None)
        for nest in quote["nests"].values():
            for key in ("costAmount", "purchaseAmount", "usedAmount", "purchaseRate", "purchase"):
                nest[key] = None
    return quote
