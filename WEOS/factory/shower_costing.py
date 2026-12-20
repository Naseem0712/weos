"""Commercial rules for opted-in WEOS shower configurations."""
from __future__ import annotations

from collections.abc import Mapping
from math import isfinite

MM_PER_FT = 304.8
STOCK_WIDTHS_MM = tuple(MM_PER_FT * x for x in (1, 1.5, 2, 2.5, 3, 3.5, 4, 4.5, 5, 6))
HINGE_DEFAULT = 750
BUTTERFLY_HINGES = {"normal": ("Normal",120), "premium": ("Premium",180),
                    "hydraulic": ("Hydraulic soft-close",850),
                    "premium_hydraulic": ("Premium hydraulic soft-close",1250)}
MAGNETIC_LOCKS = {"black": ("Matt black",1550), "brushed_gold": ("Brushed gold",3500),
                  "rose_gold": ("Rose gold",3500)}
SLIM_CLOSER_RATE = 3500


def shower_hinge_height(cfg):
    val = _number(_lookup(cfg, "hingeHeightMm", default=100), "hinge height in mm", minimum=1)
    if val not in (100,125):
        raise ValueError("Choose a 100 or 125 mm Butterfly hinge")
    return int(val)
SLIDING_RATES = {
    "a1": {"ss_matt": 2200, "chrome_matt": 2200, "chrome_gloss": 2200, "gold": 3200, "rose_gold": 3200},
    "a2": {"ss_matt": 3200, "chrome_matt": 3200, "chrome_gloss": 3200, "gold": 4500, "rose_gold": 4500},
}
CONNECTOR_RATES = {"ss_matt": 80, "chrome_matt": 80, "black": 150, "gold": 150, "rose_gold": 200}
FINISH_LABELS = {
    "ss_matt": "SS matt", "chrome_matt": "Chrome matt", "chrome_gloss": "Chrome glossy",
    "black": "Black", "gold": "Gold", "rose_gold": "Glossy rose gold",
}
ROLE_ALIASES = {"fixed": "fix", "hinged": "openable", "hinge": "openable", "slide": "sliding"}

def _number(value, label, *, minimum=0):
    try:
        n = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"Enter {label}") from None
    if not isfinite(n) or n < minimum:
        raise ValueError(f"Invalid {label}")
    return n

def _lookup(data, *keys, default=None):
    for k in keys:
        if isinstance(data, Mapping) and data.get(k) not in (None, ""):
            return data[k]
    return default

def _key(value):
    return str(value or "").lower().strip().replace("-", "_").replace(" ", "_")

def _role(panel):
    k = _key(panel.get("role"))
    return ROLE_ALIASES.get(k, k)

def shower_hardware_finish(value):
    k = _key(value) or "ss_matt"
    k = {
        "ss": "ss_matt", "stainless": "ss_matt", "stainless_steel_matt": "ss_matt",
        "chrome": "chrome_matt", "matt_chrome": "chrome_matt", "chrome_matte": "chrome_matt",
        "chrome_glossy": "chrome_gloss", "glossy_chrome": "chrome_gloss",
        "matt_black": "black", "black_matt": "black", "brush_gold": "gold", "brushed_gold": "gold",
        "rose_gold_gloss": "rose_gold", "rose_gold_glossy": "rose_gold", "glossy_rose_gold": "rose_gold",
    }.get(k, k)
    if k not in FINISH_LABELS:
        raise ValueError("Choose a supported shower hardware finish")
    return k

def shower_glass_thickness(cfg, *, frameless):
    treatment = _key(_lookup(cfg, "glassTreatment", "glassFinish", "glassKind"))
    ready_nano = treatment in ("ready_nano", "ready_made_nano", "ready_nano_coated")
    choices = (10, 12) if frameless else (6, 8, 10)
    mm = _number(_lookup(cfg, "glassThicknessMm", "glassThk", default=10 if frameless or ready_nano else 8), "glass thickness")
    if mm not in choices:
        raise ValueError("Choose " + "/".join(map(str, choices)) + " mm shower glass")
    if ready_nano and mm != 10:
        raise ValueError("Ready-made imported nano-coated shower glass is 10 mm; choose applied nano coating for other thicknesses")
    return int(mm)

def shower_stock_glass(panel, widths_mm=None, *, height_mm=2438.4):
    raw_w = _lookup(panel, "glassWidthMm", "widthMm")
    raw_h = _lookup(panel, "glassHeightMm", "heightMm")
    w, h = _number(raw_w, "pane width", minimum=1), _number(raw_h, "pane height", minimum=1)
    stock_h = _number(height_mm, "stock glass height", minimum=1)
    if h > stock_h + 1e-7:
        raise ValueError("Pane height exceeds the configured shower glass stock height")
    widths_mm = widths_mm if widths_mm is not None else STOCK_WIDTHS_MM
    if isinstance(widths_mm, str):
        widths_mm = widths_mm.split(",")
    widths = sorted(set(_number(x, "stock glass width", minimum=1) for x in widths_mm))
    stock_w = next((x for x in widths if x + 1e-7 >= w), None)
    if stock_w is None:
        raise ValueError("Pane width exceeds the configured shower glass stock widths")
    return {
        "widthMm": w, "heightMm": h, "areaSqft": w*h/MM_PER_FT**2,
        "stockWidthMm": stock_w, "stockHeightMm": stock_h,
        "stockAreaSqft": stock_w*stock_h/MM_PER_FT**2,
    }

def _enabled(value):
    if isinstance(value, Mapping):
        value = value.get("enabled", True)
    return value not in (None, "", False, 0) and _key(value) not in ("off", "false", "no", "0")

def _hardware_row(key, name, qty, unit, rate, finish=None):
    n = None if rate in (None, "") else _number(rate, f"{name} rate")
    return {
        "key": key, "label": name, "qty": qty, "unit": unit,
        "rate": n, "amount": None if n is None else round(n*qty, 2),
        "needsRate": n is None, "hardware": True, **({"finish": finish} if finish else {}),
    }

def shower_hardware_rows(cfg, panels, *, frameless):
    """Rows for one physical shower set. Existing profile supply/track/handle stay in the engine."""
    rates = cfg.get("rates") or {}
    finish = shower_hardware_finish(cfg.get("hardwareFinish"))
    finish_label = FINISH_LABELS[finish]
    roles = [_role(p) for p in panels]
    opens, slides, fixed = roles.count("openable"), roles.count("sliding"), roles.count("fix")
    doors = opens + slides + int("folding" in roles)
    rows = []

    def add(key, name, qty, unit, rate, *, finished=False):
        if qty > 0:
            rows.append(_hardware_row(key, name, qty, unit, rate, finish if finished else None))

    if opens:
        hinge = _key(cfg.get("hingeType")) or ("wall_to_glass" if frameless else "butterfly")
        options = {"wall_to_glass": "Wall-to-glass SS hinge", "glass_to_glass": "Glass-to-glass SS hinge"} if frameless else {
            "butterfly": "Butterfly hinge", "flap": "Flap hinge"}
        if hinge not in options:
            raise ValueError("Choose a hinge type that matches the shower frame")
        n = _number(_lookup(cfg, "hingesPerDoor", "hingeCount", default=3), "hinges per door", minimum=1)
        if int(n) != n or n > 12:
            raise ValueError("Enter a whole hinge count from 1 to 12")
        hinge_label=options[hinge]
        base = HINGE_DEFAULT
        tier=_key(cfg.get("butterflyTier"))
        if hinge=="butterfly" and not frameless and tier:
            if tier not in BUTTERFLY_HINGES:
                raise ValueError("Choose a Butterfly hinge grade")
            grade,base=BUTTERFLY_HINGES[tier]
            hinge_label+=f" · {shower_hinge_height(cfg)} mm · {grade}"
        rate = _lookup(rates, "hingePerPc", default=_lookup(cfg, "hingeRate", default=base))
        add("hinge", f"{hinge_label} · {finish_label}", opens*int(n), "pc", rate, finished=True)

    if frameless and slides:
        kit = _key(cfg.get("slidingKit")) or "a1"
        if kit not in SLIDING_RATES:
            raise ValueError("Choose shower sliding hardware A1 or A2")
        kit_rate = _lookup(rates, "slidingKitPerSet")
        # Standard kit prices supplied for one fixed pane plus one sliding leaf.
        # A manually priced custom layout can explicitly specify how many kits it needs.
        runs=cfg.get("_showerRunKits")
        kit_sets = _number(_lookup(cfg, "slidingKitSets", default=len(runs) if runs else 1), "sliding kit sets", minimum=1)
        if kit_sets != int(kit_sets):
            raise ValueError("Enter a whole sliding kit count")
        if runs:
            if kit_sets<len(runs):
                raise ValueError("Allow at least one sliding kit per separate track.")
            standard=(kit_sets==len(runs) and all(run["trackCount"]==1 and not run["trackExtensionMm"] and
                      sorted(_role(p) for p in run["panels"])==["fix","sliding"] for run in runs))
        else:
            standard=slides == 1 and fixed >= 1 and kit_sets == 1
        if kit_rate is None and standard:
            kit_rate = SLIDING_RATES[kit].get(finish)
        label="sliding kit (includes channel)" if standard or not runs else "sliding kit incl. full configured channel · confirm vendor rate"
        add("slidingKit", f"{kit.upper()} {label} · {finish_label}", int(kit_sets), "set", kit_rate, finished=True)

    if frameless and fixed:
        add("fixedConnector", f"SS L connector · {finish_label}", fixed*4, "pc",
            _lookup(rates, "fixedConnectorPerPc", default=CONNECTOR_RATES.get(finish)), finished=True)

    for key, label, eligible in (
        ("lock", "Door lock", doors),
        ("doorCloser", "Door closer", opens),
        ("floorSpring", "Floor spring", opens),
    ):
        v = cfg.get(key)
        if not _enabled(v):
            continue
        override = v if isinstance(v, Mapping) else {}
        catalogue_rate=None
        if key=="doorCloser" and _key(cfg.get("closerModel"))=="slim_60":
            label="Slim door closer · 60 kg · Matt black"
            catalogue_rate=SLIM_CLOSER_RATE
        if key=="lock":
            model=_key(cfg.get("lockModel"))
            if model=="magnetic":
                shade=_key(cfg.get("lockFinish")) or "black"
                if shade not in MAGNETIC_LOCKS:
                    raise ValueError("Choose a supported magnetic lock finish")
                finish_name,catalogue_rate=MAGNETIC_LOCKS[shade]
                label=f"Magnetic key lock · {finish_name}"
            elif model=="smart":
                label="Smart lock"
            elif model and model!="custom":
                raise ValueError("Choose a shower lock type")
        rate = _lookup(override, "rate", "ratePerDoor", default=_lookup(
            rates, key+"PerDoor", key+"PerPc", default=_lookup(cfg,key+"Rate",default=catalogue_rate)))
        name = str(_lookup(override, "name", default=cfg.get(key+"Name") or label)).strip()[:100] or label
        add(key, name, eligible, "door", rate)

    custom = cfg.get("customHardware") or []
    if not isinstance(custom, (list, tuple)) or len(custom) > 50:
        raise ValueError("Invalid custom shower hardware rows")
    for i, item in enumerate(custom):
        if not isinstance(item, Mapping):
            raise ValueError("Invalid custom shower hardware row")
        if not _enabled(item.get("enabled", True)):
            continue
        name = str(_lookup(item, "name", "label", default="")).strip()
        if not name:
            continue
        basis = _key(_lookup(item, "basis", "unit", default="pc"))
        if basis not in ("door", "set", "pc"):
            raise ValueError("Choose per piece, per door or per set for custom hardware")
        per = _number(_lookup(item, "qty", "quantity", default=1), "hardware quantity")
        add(f"customShowerHardware_{i}", name[:120], per*(doors if basis == "door" else 1), basis, item.get("rate"))

    return rows

def shower_price_totals(cfg, rows, *, area_sqft, extras_total=0.0):
    """One set's BOM + labor; scale the result once by number of sets."""
    rates = cfg.get("rates") or {}
    area_sqft = _number(area_sqft, "shower selling area")
    qty = _number(_lookup(cfg, "qty", "quantity", default=1), "shower quantity", minimum=1)
    if qty != int(qty):
        raise ValueError("Enter a whole shower quantity")
    labor = _number(_lookup(rates, "labourPerSqft", "laborPerSqft", default=cfg.get("labourPerSqft") or 0), "supply labour")*area_sqft
    install_enabled = _enabled(_lookup(cfg, "includeInstallation", "installationEnabled", default=False)) or _key(cfg.get("saleType")) in ("supply_and_install", "supply_install", "supply_and_installation", "supply_installation")
    installation = 0
    if install_enabled:
        installation = _number(_lookup(rates, "installationPerSet", default=cfg.get("installationPerSet") or 0), "installation per set")
        installation += _number(_lookup(rates, "installationPerSqft", default=cfg.get("installationPerSqft") or 0), "installation per sq ft")*area_sqft
    unit = _key(_lookup(cfg, "saleUnit", default="sqft"))
    if unit in ("sft", "sq_ft", "sq.ft", "sq.ft."):
        unit = "sqft"
    if unit in ("each", "pc", "pcs", "nos", "set", "unit"):
        unit = "opening"
    if unit not in ("opening", "sqft"):
        raise ValueError("Choose a shower selling unit: per sq ft or per set")
    billable = qty*(area_sqft if unit == "sqft" else 1)
    missing = [it.get("key") for it in rows if it.get("needsRate") or it.get("amount") is None]
    known = round(sum(it.get("amount") or 0 for it in rows)+_number(extras_total, "shower extras")+labor+installation,2)
    manual = _lookup(cfg, "manualRatePerUnit", "sellingRate")
    rate = _number(manual, "shower selling rate") if manual not in (None,"") else None
    manual = rate if rate is not None and rate > 0 else None
    rate = manual if manual is not None else (known*qty/billable if billable and not missing else None)
    return {
        "qty": int(qty), "saleUnit": unit, "billableQty": round(billable, 4),
        "labourAmount": round(labor, 2), "installationAmount": round(installation, 2),
        "hardwareSubtotal": round(sum(it.get("amount") or 0 for it in rows if it.get("hardware")),2),
        "bomTotal": known, "costTotal": None if missing else round(known*qty,2),
        "missingRateKeys": missing, "costIncomplete": bool(missing),
        "manualRatePerUnit": manual, "sellingPerUnit": None if rate is None else round(rate,2),
        "sellingTotal": None if rate is None else round(rate*billable,2),
    }
