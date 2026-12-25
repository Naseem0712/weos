"""Customer-safe budget and CAD for the WoodenMax 16×45 telescopic calculator."""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
import math
import json
from functools import lru_cache
from pathlib import Path
import re
from typing import Literal
from xml.etree import ElementTree

from pydantic import BaseModel, ConfigDict, Field

from WEOS.factory.glass_partition_engine import (
    SQMM_PER_SQFT,
    compute_partition,
    partition_catalogue,
    partition_glass_library_item,
    partition_library_rate,
    partition_svg,
    nominal_partition_panel_width,
)

LAYOUTS = ("1+1", "1+2", "1+3", "1+4", "1+5", "2+2")
FINISHES = {"matt_black": "Matt Black", "brush_gold": "Brushed Gold", "rose_gold": "Glossy Rose Gold"}
CLEAR_GLASS = {
    "4mm_toughened": (4, "4 mm Clear Toughened"),
    "5mm_clear_toughened": (5, "5 mm Clear Toughened"),
    "6mm_toughened": (6, "6 mm Clear Toughened"),
    "8mm_toughened": (8, "8 mm Clear Toughened"),
    "10mm_toughened": (10, "10 mm Clear Toughened"),
}
API_VERSION = 2
PANEL_PREFERRED_MIN, PANEL_PREFERRED_MAX, PANEL_MAX = 762.0, 1066.8, 1219.2
ONE_PLUS_ONE_MAX = 1828.8
DEFAULT_GLASS = "fluted_8_clear"
DEFAULT_FINISH = "brush_gold"
FIT_PER_OPENING = {"hyderabad": Decimal("4000"), "telangana": Decimal("6000")}
PUBLIC_SERVICE_AREAS = (
    ("hyderabad", "Hyderabad · Supply + fitting"),
    ("telangana", "Rest of Telangana · Supply + fitting"),
    ("outside_telangana", "Outside Telangana · Delivery only"),
)
PRESET_LABELS = {
    "plain": "Clean full-panel glass",
    "double-divider": "Double divider · brown fluted middle band",
    "mixed-fluted": "Alternate clear and brown fluted panels",
    "fluted-cross-band": "Vertical fluted with horizontal fluted band",
    "georgian-transom": "Georgian bars · single horizontal rail",
    "low-contrast-band": "Clear glass with lower brown fluted band",
    "nr-privacy": "Clear toughened glass with NR privacy finish",
}
PRESET_GLASS = ("fluted_8_clear", "8mm_toughened")
DECORATIVE_PRESETS = {
    "capsule": "Frame-connected capsule",
    "alternating-capsule": "Frame-connected high / low capsule",
    "arch": "Arch with contrasting glass",
    "georgian-bars": "Georgian bar grid",
}
from WEOS.factory.partition_gallery_patterns import (
    ARCH_LAYOUTS, ASSEMBLY_ARCH_LAYOUTS, GEORGIAN_LAYOUTS, VENDOR_LAYOUT_PRESETS, vendor_design,
)
PLAIN_GALLERY_PRESETS = {k:v for k,v in GEORGIAN_LAYOUTS.items() if k in
                         {"geo-cross","geo-colonial-six","geo-colonial-eight","geo-nine"}}
PRESET_LABELS.update(PLAIN_GALLERY_PRESETS)
DECORATIVE_PRESETS.update({k:v for k,v in VENDOR_LAYOUT_PRESETS.items() if k not in PLAIN_GALLERY_PRESETS})
INSIDE_PRESETS = {"capsule", "alternating-capsule", "arch",
                  "arch-full-opening","arch-full-shallow","arch-full-tall","arch-alt-bottom-top","arch-alt-top-bottom","arch-top","arch-staggered"}

def gallery_category(key):
    if key in ARCH_LAYOUTS or key in ("capsule","alternating-capsule","arch"):
        return "arches"
    if key in GEORGIAN_LAYOUTS or key in ("georgian-bars","georgian-transom"):
        return "georgian"
    return "glass"

def gallery_thumbnail_url(key):
    return "https://weos.allukraft.com/api/public/woodenmax/telescopic-gallery/"+key

@lru_cache(maxsize=3)
def _gallery_assets(asset):
    return json.loads((Path(__file__).resolve().parents[1]/"website"/f"preset-card-{asset}.json").read_text())

def telescopic_gallery_thumbnail(key):
    if key not in PRESET_LABELS and key not in DECORATIVE_PRESETS:
        raise ValueError("Unknown gallery design.")
    asset="telescopic-arches" if key in ARCH_LAYOUTS else "telescopic-georgian" if key in GEORGIAN_LAYOUTS else "telescopic"
    return _validate_svg(_gallery_assets(asset)[key])

FABRIC_MODES = {
    "none": "No fabric glass",
    "inside": "Inside insert only",
    "alternate-panels": "Alternate panels",
    "alternate-zones": "Alternate glass zones",
    "one-panel": "One whole panel",
    "one-zone": "One specific glass zone",
    "all": "All glass",
}
PUBLIC_MARKUP_PERCENT = 60
DECORATIVE_RATE = Decimal("200")
FABRIC_GLASS_RATE = Decimal("1000")
# Indicative display only; these are not powder catalogue or supplier codes.
FINISH_INK = {"matt_black": "#32363b", "brush_gold": "#b69557", "rose_gold": "#b77e72"}
WIDTH_MIN, WIDTH_MAX, PUBLIC_STOCK_CAP = 450, 7000, 4572
HEIGHT_MIN, HEIGHT_DEFAULT, HEIGHT_MAX = 600, 2438.4, 3048
# Public quote only: use the existing 6/8 ft tiers, plus a 10 ft billing tier.
# This does not change workshop defaults or the profile / hardware basis.
GLASS_TALL_BILLING_MM = 3048
QTY_MAX = 20

SVG_NS = "{http://www.w3.org/2000/svg}"
SVG_TAGS = {"svg", "title", "defs", "marker", "path", "g", "rect", "circle", "line", "text", "polygon", "polyline", "ellipse", "tspan", "pattern", "linearGradient", "stop"}
LOCAL_PAINT = re.compile(r"url\(#[A-Za-z][A-Za-z0-9_-]*\)")


# Pure SVG patterns with no images, scripts, or external references. Public
# catalogue IDs and display names can change independently of the price rule.
FABRIC_MOTIFS = {
    "black-rain": (5,16,"#454447",'<path d="M1 0Q2 3 1 7T1 14M3.6 0Q2.9 4 3.6 9T3.6 16" stroke="#c0c0b9" fill="none" stroke-width=".24"/><path d="M2.6 0v16" stroke="#29292a" stroke-width=".14"/>'),
    "fine-thread": (4,14,"#b9b3a8",'<path d="M.8 0v14M2 0Q2.5 4 2 7T2 14M3.3 0v14" stroke="#29282a" stroke-width=".20" fill="none"/><path d="M1.4 0v14" stroke="#b99b63" stroke-width=".13" stroke-dasharray=".7 .9"/>'),
    "metalam-gold": (3.2, 3.2, "#80794b", '<path d="M0 .8h3.2M0 2.4h3.2M.8 0v3.2M2.4 0v3.2" fill="none" stroke="#d6c79c" stroke-width=".23"/>'),
    "metalam-bronze": (4,4,"#6d6148",'<path d="M0 1h4M0 3h4M1 0v4M3 0v4" fill="none" stroke="#b8a784" stroke-width=".27"/><path d="M0 0l4 4" stroke="#413e31" stroke-opacity=".6" stroke-width=".14"/>'),
    "bronze-desert": (2,2,"#9d835f",'<path d="M0 .5h2M0 1.5h2M.5 0v2M1.5 0v2" fill="none" stroke="#e4cfaa" stroke-width=".16"/>'),
    "soundwaves": (42,12,"#b69b5b",'<path d="M0 2Q10 2 21 5Q31 8 42 2V5Q31 11 21 7Q10 1 0 5Z" fill="#3b3936"/><path d="M0 8Q10 2 21 8T42 8M0 10Q10 4 21 10T42 10" stroke="#e0c890" fill="none" stroke-width=".3"/>'),
    "bronze-weave": (5, 5, "#aa8b60", '<path d="M0 1.1h5M0 3.6h5M1 0v5M3.5 0v5" fill="none" stroke="#e0c499" stroke-width=".45"/>'),
    "dark-thread": (7, 14, "#4c413b", '<path d="M1 0Q2 3 1 7T1 14M5 0Q4.2 4 5 7T5 14" fill="none" stroke="#d2c6b7" stroke-width=".55"/>'),
    "black-mesh": (8, 8, "#666565", '<path d="M0 1h8m-8 3h8m-8 3h8M1 0v8m3-8v8m3-8v8" fill="none" stroke="#bbb8b1" stroke-width=".47"/><rect width="4" height="4" fill="#373637" opacity=".5"/><rect x="4" y="4" width="4" height="4" fill="#373637" opacity=".5"/>'),
    "gold-wave": (26, 8, "#c4a16c", '<path d="M0 2C5 2 5 .4 13 .4S20 2 26 2L26 3.4C20 3.4 20 5 13 5S5 3.4 0 3.4Z" fill="#3a332c"/>'),
    "silver-mesh": (8, 7, "#aeada9", '<path d="M0 2h8M0 5h8M1 0v7M2.5 0v7M6 0v7" fill="none" stroke="#ecece4" stroke-width=".55"/>'),
}


@lru_cache(maxsize=1)
def _fabric_swatches():
    path = Path(__file__).resolve().parents[1] / "seed_data/telescopic_fabric_swatches.json"
    return {entry["id"]: entry for entry in json.loads(path.read_text())
            if re.fullmatch(r"[a-z0-9-]{1,40}", entry["id"]) and entry["motif"] in FABRIC_MOTIFS}


class TelescopicPricingUnavailable(RuntimeError):
    """Budget cannot be returned without complete approved WEOS pricing."""


class WoodenMaxTelescopicPreviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    width: float = Field(ge=WIDTH_MIN, le=WIDTH_MAX)
    height: float = Field(ge=HEIGHT_MIN, le=HEIGHT_MAX)
    configuration: Literal["auto", "1+1", "1+2", "1+3", "1+4", "1+5", "2+2"]
    glass: str = Field(default=DEFAULT_GLASS, max_length=36, pattern=r"^[a-z0-9_]+$")
    finish: Literal["matt_black", "brush_gold", "rose_gold"] = DEFAULT_FINISH
    qty: int = Field(default=1, ge=1, le=QTY_MAX)
    stackSide: Literal["left", "right"] = "right"
    serviceArea: Literal["hyderabad", "telangana", "outside_telangana", "outside_hyderabad"] = "hyderabad"
    designPreset: Literal["plain", "double-divider", "mixed-fluted", "capsule", "alternating-capsule", "arch", "georgian-bars", "fluted-cross-band", "georgian-transom", "low-contrast-band", "nr-privacy",
        "arch-full-opening","arch-full-shallow","arch-full-tall","arch-alt-bottom-top","arch-alt-top-bottom","arch-top","arch-staggered","arch-hourglass","arch-transom",
        "geo-cross","geo-colonial-six","geo-colonial-eight","geo-nine","geo-prairie","geo-offset","geo-ladder","geo-diagonal","geo-chevron","geo-asymmetric"] = "plain"
    accentGlass: str | None = Field(default=None, max_length=36, pattern=r"^[a-z0-9_]+$")
    fabricMode: Literal["none", "inside", "alternate-panels", "alternate-zones", "one-panel", "one-zone", "all"] = "none"
    fabricPattern: str | None = Field(default=None, max_length=40, pattern=r"^[a-z0-9-]+$")
    fabricPanel: int | None = Field(default=None, ge=1, le=6)
    fabricZone: str | None = Field(default=None, max_length=8, pattern=r"^1[AB]*$")


def _glass_basis():
    options = {key: {"id": key, "thicknessMm": mm, "label": label} for key, (mm, label) in CLEAR_GLASS.items()}
    for mm, colors in partition_catalogue()["flutedRates"].items():
        # Stable, controlled client identifiers, not arbitrary library paths.
        if mm not in ("6", "8"):
            continue
        for color in ("clear", "grey", "black", "brown"):
            if color in colors:
                key = f"fluted_{mm}_{color}"
                options[key] = {"id": key, "thicknessMm": int(mm), "label": f"{mm} mm {color.title()} Fluted"}
    for mm, shades in partition_catalogue()["cloudRates"].items():
        for shade in shades:
            key = f"cloud_{mm}_{shade}"
            options[key] = {"id":key,"thicknessMm":int(mm),"label":f"{mm} mm {shade.replace('_',' ').title()} Cloud Glass"}
    from WEOS.factory.glass_catalogue import list_glass
    from WEOS.factory.glass_compatibility import glass_issue, measured_glass
    # Append exact active single catalogue shades; retain the existing
    # partition-specific fluted IDs/pricing and only supported thicknesses.
    for item in list_glass():
        key = item.get("id")
        kind, mm, _ = measured_glass(item)
        if (isinstance(key,str) and re.fullmatch(r"[a-z0-9_]{1,36}",key)
                and not key.startswith("fluted_") and key not in options and kind=="single"
                and not glass_issue("telescopic",item) and item.get("toughened")
                and mm in partition_catalogue()["thicknessMm"]
                and item.get("colour") in ("clear","black","grey","brown","frosted","blue","green","bronze","white")):
            options[key]={"id":key,"thicknessMm":mm,"label":f"{mm:g} mm {item['colour']} toughened"}
    return options


def _positive_glass_rate(spec):
    key = spec["id"]
    if key.startswith("cloud_"):
        from WEOS.factory.glass_partition_engine import cloud_glass_catalogue_item
        rate = cloud_glass_catalogue_item(key,spec["thicknessMm"])["rate"]
    elif not key.startswith("fluted_"):
        item = partition_glass_library_item(key, spec["thicknessMm"])
        if not item.get("toughened"):
            return False
        rate = partition_library_rate(item)
    else:
        _, thick, color = key.split("_")
        rate = partition_catalogue()["flutedRates"][thick].get(color)
    return rate is not None and math.isfinite(rate) and rate > 0


def _preset_available(preset, glass_ids):
    if preset == "plain" or preset in PLAIN_GALLERY_PRESETS:
        return list(glass_ids)
    if preset == "fluted-cross-band":
        return ["fluted_8_clear"] if "fluted_8_clear" in glass_ids else []
    if preset == "georgian-transom":
        return list(glass_ids)
    if preset == "nr-privacy":
        return ["8mm_toughened"] if "8mm_toughened" in glass_ids else []
    if "fluted_8_brown" not in glass_ids or (preset == "mixed-fluted" and "8mm_toughened" not in glass_ids):
        return []
    return [key for key in PRESET_GLASS if key in glass_ids]


def _fabric_modes(preset):
    return [key for key in FABRIC_MODES if key != "inside" or preset in INSIDE_PRESETS]


def _native_8mm_selection(accent):
    if accent.startswith("cloud_"):
        return _native_assembly_glass_selection(accent)
    if accent == "8mm_toughened":
        return {"type": "plain", "thickness": 8, "colour": "clear"}
    return {"type": "fluted", "thickness": 8, "colour": accent.rsplit("_", 1)[1]}


def _native_assembly_glass_selection(glass_id):
    spec=_glass_basis()[glass_id]
    thickness=spec["thicknessMm"]
    if glass_id.startswith("cloud_"):
        return {"type":"cloud","thickness":thickness,"colour":glass_id.split("_",2)[2]}
    if glass_id.startswith("fluted_"):
        return {"type":"fluted","thickness":thickness,"colour":glass_id.rsplit("_",1)[1]}
    return {"type":"catalogue","thickness":thickness,"glassId":glass_id}


def _native_design(preset, kit, body, basis, accent):
    """Only server-authored inputs cross into the custom fabrication engine."""
    n = kit["fixed"] + kit["sliding"]
    if preset in ASSEMBLY_ARCH_LAYOUTS:
        return vendor_design(preset,n,_native_assembly_glass_selection(accent) if accent else None,
                             width=body.width,height=body.height)
    if preset in VENDOR_LAYOUT_PRESETS:
        return vendor_design(preset,n,_native_8mm_selection(accent) if accent else None,width=body.width,height=body.height)
    brown = {"type": "fluted", "thickness": 8, "colour": "brown"}
    clear = {"type": "plain", "thickness": 8, "colour": "clear"}
    panels = {}
    if preset in DECORATIVE_PRESETS:
        accent_spec = _native_8mm_selection(accent)
    if preset == "alternating-capsule":
        step = float(basis["cutStepMm"])
        pw = math.floor((_nominal_panel_width(body.width, kit, basis) + 1e-8) / step) * step
        # Conservative common panel height: fixed and sliding can have different floor gaps.
        ph = body.height - basis["topTrackMm"] - basis["hardwareAllowanceMm"] - max(
            basis["fixedBottomGapMm"], basis["slidingBottomGapMm"])
    for i in range(1, n + 1):
        if preset in INSIDE_PRESETS:
            insert = {"zone": "1", "mode": "arch" if preset == "arch" else "capsule",
                      "start": 56, "end": 61, "pieces": 2}
            if preset != "arch":
                insert["frameTie"] = "horizontal"
            if preset == "alternating-capsule":
                insert.update(widthMm=pw * 0.54, heightMm=ph * 0.44,
                              xMm=pw / 2, yMm=ph * (0.65 if i % 2 else 0.35))
            panels[f"P{i}"] = {"dividers": [insert], "glass": {"1": {"type": "inherit"}, "1A": accent_spec}}
        elif preset == "georgian-bars":
            divisions = [{"zone": "1", "axis": "vertical", "start": 50, "end": 50}]
            for side in ("1A", "1B"):
                divisions.extend([{"zone": side, "axis": "horizontal", "start": 33, "end": 33},
                                  {"zone": side + "B", "axis": "horizontal", "start": 50, "end": 50}])
            panels[f"P{i}"] = {"dividers": divisions, "glass": {"1": {"type": "inherit"},
                                      **{z: accent_spec for z in ("1AA", "1ABB", "1BBA")}}}
        elif preset == "fluted-cross-band":
            # A slim band near the lower quarter, divided into its own pane.
            panels[f"P{i}"] = {
                "dividers": [
                    {"zone": "1", "axis": "horizontal", "start": 72, "end": 72},
                    {"zone": "1B", "axis": "horizontal", "start": 32.14, "end": 32.14},
                ],
                "glass": {"1BA": {"type": "fluted", "thickness": 8, "colour": "clear", "fluteDirection": "horizontal"}},
            }
        elif preset == "georgian-transom":
            panels[f"P{i}"] = {"dividers": [{"zone": "1", "axis": "horizontal", "start": 58, "end": 58}]}
        elif preset == "nr-privacy":
            panels[f"P{i}"] = {"glass": {"1": {**clear, "finish": "nr"}}}
        elif preset == "low-contrast-band":
            panels[f"P{i}"] = {
                "dividers": [{"zone": "1", "axis": "horizontal", "start": 69, "end": 69},
                             {"zone": "1B", "axis": "horizontal", "start": 38.71, "end": 38.71}],
                "glass": {"1BA": brown},
            }
        elif preset == "double-divider":
            # 35% from the top; split the lower zone again at ~65% overall.
            panels[f"P{i}"] = {
                "dividers": [
                    {"zone": "1", "axis": "horizontal", "start": 35, "end": 35},
                    {"zone": "1B", "axis": "horizontal", "start": 46.15, "end": 46.15},
                ],
                "glass": {"1BA": brown},
            }
        elif preset == "mixed-fluted":
            panels[f"P{i}"] = {"glass": {"1": clear if i % 2 else brown}}
        else:
            # Inherited zone goes through the native clipped fluted-glass hatch.
            panels[f"P{i}"] = {"glass": {"1": {"type": "inherit"}}}
    return {"panels": panels}


class WoodenMaxTelescopicDesignBody(BaseModel):
    """Vendor gallery inputs: geometry only, never catalogues or money."""
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    width: float = Field(gt=0, le=30000)
    height: float = Field(gt=0, le=12000)
    configuration: Literal["1+1", "1+2", "1+3", "1+4", "1+5", "2+2"]
    preset: str = Field(max_length=32)


def telescopic_design_template(body: WoodenMaxTelescopicDesignBody, *, geometry=None):
    from WEOS.factory.partition_gallery_patterns import VENDOR_LAYOUT_PRESETS, vendor_design
    if body.preset not in PRESET_LABELS and body.preset not in DECORATIVE_PRESETS and body.preset not in VENDOR_LAYOUT_PRESETS:
        raise ValueError("Unknown design.")
    basis = partition_catalogue()
    sizing_keys=("overlapMm","movementGapMm","cutStepMm","topTrackMm","hardwareAllowanceMm","slidingBottomGapMm","fixedBottomGapMm")
    sizing={k:float((geometry or {}).get(k,basis[k])) for k in sizing_keys}
    basis={**basis,**sizing}
    kit = basis["kits"][body.configuration]
    # Reuse the exact WoodenMax divider and pane rules, not a public quote.
    design = (vendor_design(body.preset, kit["fixed"]+kit["sliding"],width=body.width,height=body.height) if body.preset in VENDOR_LAYOUT_PRESETS
              else _native_design(body.preset, kit, body, basis, "fluted_8_brown"))
    dividers = {"zone", "axis", "start", "end", "mode", "pieces", "frameTie",
                "widthMm", "heightMm", "xMm", "yMm", "archAnchor"}
    glazing = {"type", "thickness", "colour", "finish", "fluteDirection", "glassId"}
    return {"galleryPreset":body.preset,"galleryConfiguration":body.configuration,
            "galleryWidthMm":body.width,"galleryHeightMm":body.height,"gallerySizing":sizing,
            **({"assemblyPaths": design["assemblyPaths"]} if design.get("assemblyPaths") else {}), "panels": {
        panel: {
            "dividers": [{k: v for k, v in row.items() if k in dividers}
                         for row in rules.get("dividers", [])],
            "glass": {zone: {k: v for k, v in spec.items() if k in glazing}
                      for zone, spec in rules.get("glass", {}).items()},
        }
        for panel, rules in design["panels"].items()
    }}


def _finish_svg(svg, finish):
    # Update only generated structural fills and the inner divider linework;
    # never tint glazing, dimensions, the white background or quote metadata.
    if finish == "rose_gold":
        from WEOS.factory.powder_finishes import gloss_rose_gold

        return gloss_rose_gold(svg)
    ink = FINISH_INK[finish]
    def tint(match):
        tag = match[0]
        if any(a in tag for a in ('data-profile-coat=', 'data-track="cover"', 'data-track="top"', 'data-collar-angle=')):
            return re.sub(r'\bfill="(?!none\b)[^"]*"', f'fill="{ink}"', tag, count=1)
        if tag.startswith("<path ") and 'stroke="#ececef"' in tag:
            return tag.replace('stroke="#ececef"', f'stroke="{ink}"', 1)
        return tag
    return re.sub(r"<(?:rect|path)\b[^>]*>", tint, svg)


def _fabric_panes(quote, mode, selected_panel, selected_zone):
    panes = quote["glassCuts"]
    if mode == "none":
        return []
    if mode == "inside":
        return [p for p in panes if p["zone"] == "1A"]
    if mode == "alternate-panels":
        return [p for p in panes if int(p["panel"][1:]) % 2]
    if mode == "alternate-zones":
        return list(panes[::2])
    if mode == "one-panel":
        return [p for p in panes if p["panel"] == f"P{selected_panel}"]
    if mode == "one-zone":
        match = [p for p in panes if p["panel"] == f"P{selected_panel}" and p["zone"] == selected_zone]
        if not match and selected_zone == "1B":
            # Older saved capsule picks named the unsplit outside as 1B.
            return [p for p in panes if p["panel"] == f"P{selected_panel}" and p["zone"] in ("1BA", "1BB")]
        return match
    return list(panes)


def _fabric_choices(quote, preset):
    choices = []
    seen = set()
    for p in quote["glassCuts"]:
        panel, zone = int(p["panel"][1:]), p["zone"]
        if (panel, zone) in seen:
            continue
        seen.add((panel, zone))
        name = ({"1A": "Inside", "1B": "Outside", "1BA":"Outside above", "1BB":"Outside below"}.get(zone) if preset in INSIDE_PRESETS else None)
        choices.append({"panel": panel, "zone": zone, "label": f"Panel {panel} · {name or ('Zone ' + zone)}"})
    return choices


def _fabric_svg(svg, panes, fabric=None):
    fill = "#c8a482"
    if fabric:
        w, h, base, ink = FABRIC_MOTIFS[fabric["motif"]]
        # Local paint travels inside the same drawing used for the quote PDF.
        definition = (f'<pattern id="wmFabricTile" patternUnits="userSpaceOnUse" width="{w}" height="{h}">'
                      f'<rect width="{w}" height="{h}" fill="{base}"/>{ink}</pattern>')
        if "</defs>" in svg:
            svg = svg.replace("</defs>", definition + "</defs>", 1)
        else:
            svg = re.sub(r"(<svg\b[^>]*>)", lambda m: m[1] + "<defs>" + definition + "</defs>", svg, count=1)
        fill = "url(#wmFabricTile)"
    zones = {f"{p['panel'][1:]}-{p['zone']}" for p in panes}
    def mark(m):
        tag = m[0]
        zone = re.search(r'data-glass-zone="([^"]+)"', tag)
        if not zone or zone[1] not in zones:
            return tag
        tag = re.sub(r'\bfill="[^"]*"', f'fill="{fill}"', tag, count=1)
        return tag[:-2] + ' data-fabric-glass="1"' + (f' data-fabric-pattern="{fabric["id"]}"' if fabric else '') + '/>' if tag.endswith('/>') else tag
    return re.sub(r"<path\b[^>]*>", mark, svg)


def _stock_opening_limit(basis):
    return min(PUBLIC_STOCK_CAP, max(float(ft) for ft in basis["trackStockFt"]) * 304.8)


def _nominal_panel_width(width, kit, basis):
    return nominal_partition_panel_width(width,kit,float(basis["overlapMm"]),float(basis["movementGapMm"]))


def _select_layout(width, requested, basis):
    candidates = LAYOUTS[:-1] if requested == "auto" else (requested,)
    for key in candidates:
        kit = basis["kits"].get(key)
        if not kit or (key == "1+1" and width > ONE_PLUS_ONE_MAX + 1e-6):
            continue
        panel_width = _nominal_panel_width(width, kit, basis)
        # 2.5 ft is a planning target, not a minimum: small openings and
        # deliberately chosen multi-panel designs can still be priced.
        ceiling = PANEL_MAX if key == "1+5" else PANEL_PREFERRED_MAX
        if panel_width <= ceiling:
            return key
    raise ValueError("This layout does not fit the opening width; select Auto layout or request a measured quote.")


def _ready_package(preset, allowed, accents=()):
    """Fixed public gallery recipe; never retain inputs from another design."""
    glass = "fluted_8_clear" if preset == "fluted-cross-band" else "8mm_toughened"
    if glass not in allowed:
        return None  # no substitution when the package's selected glass is unavailable
    accent = "fluted_8_brown" if accents else None
    if accent and accent not in accents:
        return None
    return {"configuration":"auto","glass":glass,"accentGlass":accent,"fabricMode":"none",
            "fabricPattern":None,"fabricPanel":None,"fabricZone":None}


def telescopic_public_options():
    basis = partition_catalogue()
    glass = []
    for spec in _glass_basis().values():
        try:
            if _positive_glass_rate(spec):
                glass.append(spec)
        except (ValueError, FileNotFoundError):
            continue
    if not glass:
        raise TelescopicPricingUnavailable()
    ids = [g["id"] for g in glass]
    ids8 = [g["id"] for g in glass if g["thicknessMm"] == 8 and (g["id"] == "8mm_toughened" or g["id"].startswith(("fluted_","cloud_")))]
    return {
        "apiVersion": API_VERSION,
        "profile": "16 × 45 mm",
        "hardwareSummary": "Top-roller sliding kit · fixed-panel top and floor connectors",
        "layoutSizing": {"autoConfiguration": "auto", "maxStockOpeningWidthMm": _stock_opening_limit(basis),
                         "maxOpeningWidthMm": WIDTH_MAX,
                         "preferredPanelWidthMinMm": PANEL_PREFERRED_MIN,
                         "preferredPanelWidthMaxMm": PANEL_PREFERRED_MAX, "maxPanelWidthMm": PANEL_MAX,
                         "onePlusOneMaxOpeningWidthMm": ONE_PLUS_ONE_MAX},
        "configurations": [
            {"id": key, "label": ("2 fixed + 2 sliding · centre opening" if key == "2+2" else f"{key} · 1 fixed + {basis['kits'][key]['sliding']} sliding"), "fixedPanels": basis["kits"][key]["fixed"], "slidingPanels": basis["kits"][key]["sliding"]}
            for key in LAYOUTS if key in basis["kits"]
        ],
        "glasses": glass,
        "finishes": [{"id": k, "label": label} for k, label in FINISHES.items() if k in basis["finishes"]],
        "serviceAreas": [{"id": key, "label": label} for key, label in PUBLIC_SERVICE_AREAS],
        "designPresets": [
            {"id": key, "label": label, "category":gallery_category(key), "thumbnailUrl":gallery_thumbnail_url(key), "allowedGlasses": usable, "allowedFabricModes": _fabric_modes(key), "readyPackage":_ready_package(key,usable)}
            for key, label in PRESET_LABELS.items() if (usable := _preset_available(key, ids))
        ] + [
            {"id": key, "label": label, "category":gallery_category(key), "thumbnailUrl":gallery_thumbnail_url(key), "allowedGlasses": ids if key in ASSEMBLY_ARCH_LAYOUTS else ids8, "allowedAccentGlasses": ids if key in ASSEMBLY_ARCH_LAYOUTS else ids8,
             **({"accentGlassThicknessMatch":True} if key in ASSEMBLY_ARCH_LAYOUTS else {}),
             "allowedFabricModes": _fabric_modes(key), "decorativeRatePerSqft": float(DECORATIVE_RATE),
             "readyPackage":_ready_package(key,ids if key in ASSEMBLY_ARCH_LAYOUTS else ids8,ids if key in ASSEMBLY_ARCH_LAYOUTS else ids8)}
            for key, label in DECORATIVE_PRESETS.items() if len(ids8) >= 2
        ],
        "fabricModes": [{"id": key, "label": label} for key, label in FABRIC_MODES.items()],
        "fabricGlassRatePerSqft": float(FABRIC_GLASS_RATE),
        "fabricPatterns": [{"id": p["id"], "label": p["label"],
                            **({"thumbnailUrl":"https://weos.allukraft.com/static/fabric-swatches/"+p["id"]+".webp",
                                "appearanceNote":"Sample-inspired visual; confirm physical glass."}
                               if p["id"] in ("metalam-gold","metalam-bronze","bronze-desert-fgw14","black-gold-soundwaves-fgw15","black-rain-fgw09","metalam-black","vertical-black-thread-sample") else {})}
                           for p in _fabric_swatches().values()],
        "defaults": {"configuration": "auto", "glass": DEFAULT_GLASS if DEFAULT_GLASS in ids else ids[0],
                     "finish": DEFAULT_FINISH, "qty": 1, "stackSide": "right", "serviceArea": "hyderabad",
                     "designPreset": "plain", "fabricMode": "none", "heightMm": HEIGHT_DEFAULT},
        "limits": {"widthMinMm": WIDTH_MIN, "widthMaxMm": WIDTH_MAX, "heightMinMm": HEIGHT_MIN, "heightMaxMm": HEIGHT_MAX, "qtyMax": QTY_MAX},
    }


def _validate_svg(svg: str):
    """Fail closed rather than serving richer future/vendor drawings publicly."""
    if len(svg.encode("utf-8")) > 500_000 or "<!" in svg or "<?" in svg:
        raise TelescopicPricingUnavailable()
    try:
        root = ElementTree.fromstring(svg)
    except ElementTree.ParseError as exc:
        raise TelescopicPricingUnavailable() from exc
    if root.tag != SVG_NS + "svg":
        raise TelescopicPricingUnavailable()
    for node in root.iter():
        if not node.tag.startswith(SVG_NS) or node.tag[len(SVG_NS):] not in SVG_TAGS:
            raise TelescopicPricingUnavailable()
        for name, value in node.attrib.items():
            if name.startswith("{") or name.lower().startswith("on") or name.lower() in {"style", "href", "src"}:
                raise TelescopicPricingUnavailable()
            if "url(" in value.lower() and not LOCAL_PAINT.fullmatch(value):
                raise TelescopicPricingUnavailable()
    return svg


def telescopic_public_preview(body: WoodenMaxTelescopicPreviewBody):
    basis = partition_catalogue()
    configuration = _select_layout(body.width, body.configuration, basis)
    long_span = body.width > _stock_opening_limit(basis)
    if body.finish not in basis["finishes"]:
        raise ValueError("Unsupported finish")
    glass = _glass_basis().get(body.glass)
    if not glass:
        raise ValueError("Unsupported glass")
    try:
        glass_priced = _positive_glass_rate(glass)
    except (ValueError, FileNotFoundError) as exc:
        raise TelescopicPricingUnavailable() from exc
    if not glass_priced:
        raise TelescopicPricingUnavailable()

    decorative = body.designPreset in DECORATIVE_PRESETS
    kit = basis["kits"][configuration]
    panel_count = kit["fixed"] + kit["sliding"]
    fabric_swatch = _fabric_swatches().get(body.fabricPattern) if body.fabricPattern else None
    if body.fabricPattern and (body.fabricMode == "none" or not fabric_swatch):
        raise ValueError("Choose an available fabric sample and coverage")
    if body.fabricMode not in _fabric_modes(body.designPreset):
        raise ValueError("Inside-only fabric requires a capsule or arch insert")
    if body.fabricMode in ("one-panel", "one-zone"):
        if body.fabricPanel is None or body.fabricPanel > panel_count:
            raise ValueError("Select a panel in this configuration")
    elif body.fabricPanel is not None:
        raise ValueError("Choose a single pane or panel before selecting a panel number")
    if (body.fabricMode == "one-zone") != (body.fabricZone is not None):
        raise ValueError("A glass zone ID is required only with one-zone fabric")
    accent = None
    if decorative:
        if body.designPreset in ASSEMBLY_ARCH_LAYOUTS:
            candidates=[g["id"] for g in _glass_basis().values() if
                        g["thicknessMm"]==glass["thicknessMm"] and g["id"]!=body.glass]
            preferred=f"fluted_{glass['thicknessMm']:g}_clear"
            accent_id=body.accentGlass or (preferred if preferred in candidates else next(iter(candidates),None))
            accent=_glass_basis().get(accent_id)
            if not accent or accent["thicknessMm"]!=glass["thicknessMm"] or accent_id==body.glass:
                raise ValueError("Choose two different compatible glass options of the same thickness for this opening arch.")
        else:
            accent_id = body.accentGlass or ("fluted_8_brown" if body.glass != "fluted_8_brown" else "fluted_8_clear")
            accent = _glass_basis().get(accent_id)
            if glass["thicknessMm"] != 8 or not accent or accent["thicknessMm"] != 8 or accent_id == body.glass or (accent_id != "8mm_toughened" and not accent_id.startswith(("fluted_8_","cloud_8_"))):
                raise ValueError("Choose two different 8 mm glass options for this design")
        try:
            if not _positive_glass_rate(accent):
                raise TelescopicPricingUnavailable()
        except (ValueError, FileNotFoundError) as exc:
            raise TelescopicPricingUnavailable() from exc
    elif body.accentGlass is not None:
        raise ValueError("This design does not take an accent glass selection")
    elif body.designPreset == "fluted-cross-band":
        if body.glass != "fluted_8_clear":
            raise ValueError("The cross-fluted band requires 8 mm clear fluted glass")
    elif body.designPreset == "nr-privacy":
        if body.glass != "8mm_toughened":
            raise ValueError("The NR preset requires 8 mm clear toughened glass")
    elif body.designPreset not in ("plain", "georgian-transom") and body.designPreset not in PLAIN_GALLERY_PRESETS:
        if body.glass not in PRESET_GLASS:
            raise ValueError("This design requires compatible clear 8 mm glass")
        options = _glass_basis()
        required = ["fluted_8_brown"]
        if body.designPreset == "mixed-fluted":
            required.append("8mm_toughened")
        try:
            if not all(key in options and _positive_glass_rate(options[key]) for key in required):
                raise TelescopicPricingUnavailable()
        except (ValueError, FileNotFoundError) as exc:
            raise TelescopicPricingUnavailable() from exc

    fitting_per_set = FIT_PER_OPENING.get(body.serviceArea, Decimal("0"))
    fitting_amount = fitting_per_set * body.qty
    supply_only = fitting_per_set == 0
    cfg = {
        "partitionConfig": configuration,
        "widthMm": body.width,
        "heightMm": body.height,
        "qty": body.qty,
        "glassId": body.glass,
        "glassThicknessMm": glass["thicknessMm"],
        "colour": body.finish,
        "doorSide": "left" if body.stackSide == "right" else "right",  # Engine door side is opposite the stacking bank.
        "partitionSupplyOnly": True,  # Public fitting is a separate final selling add-on.
        "partitionDesign": _native_design(body.designPreset, kit, body, basis, accent["id"] if accent else None),
        "saleUnit": "opening",
        "partitionSetup": {
            "markupPercent": PUBLIC_MARKUP_PERCENT,
            "glassHeightStockMm": sorted(set(basis["glassHeightStockMm"]) | {GLASS_TALL_BILLING_MM}),
        },
    }
    quote = compute_partition(cfg, geometry_only=long_span)
    if long_span:
        # Budget the smallest pair of existing stock lengths that covers each lane.
        # This is a pricing allowance, not a specification for joining or installing rails.
        if set(quote["missingRates"]) != {"track_stock_unverified"}:
            raise TelescopicPricingUnavailable()
        stocks = [Decimal(str(ft)) for ft in basis["trackStockFt"]]
        opening_ft = Decimal(str(body.width)) / Decimal("304.8")
        candidates = [a+b for a in stocks for b in stocks if a+b >= opening_ft]
        if not candidates:
            raise TelescopicPricingUnavailable()
        track_cost = min(candidates) * quote["trackCount"] * Decimal(str(basis["trackRatePerFt"]))
        supply = (
            (Decimal(str(quote["unitCost"])) + track_cost) * (1 + Decimal(PUBLIC_MARKUP_PERCENT) / 100)
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) * body.qty
    else:
        if not quote["costComplete"]:
            raise TelescopicPricingUnavailable()
        supply = Decimal(str(quote["sellingTotal"]))
    if not supply.is_finite() or supply <= 0:
        raise TelescopicPricingUnavailable()
    panel_width = quote["panelWidthMm"]
    ceiling = PANEL_MAX if configuration == "1+5" else PANEL_PREFERRED_MAX
    if panel_width > ceiling:
        raise ValueError("This layout exceeds the supported panel width; request a measured quote.")
    def rounded(n):
        return n.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    def money(n):
        return float(rounded(n))

    fabric = _fabric_panes(quote, body.fabricMode, body.fabricPanel, body.fabricZone)
    fabric_choices = _fabric_choices(quote, body.designPreset)
    if (body.fabricMode == "one-zone" and body.fabricZone == "1B" and body.fabricPanel
            and any(p["zone"] in ("1BA", "1BB") for p in fabric)
            and body.designPreset in ("capsule", "alternating-capsule")):
        fabric_choices.append({"panel":body.fabricPanel,"zone":"1B",
                               "label":f"Panel {body.fabricPanel} · Both outside panes"})
    if body.fabricMode != "none" and not fabric:
        raise ValueError("No glass area matches the fabric selection")
    sqm_per_sqft = Decimal("304.8") ** 2
    opening_area = Decimal(str(body.width)) * Decimal(str(body.height)) * body.qty / sqm_per_sqft
    fabric_area = sum((Decimal(str(p["cutAreaMm2"])) * p["qty"] for p in fabric), Decimal(0)) * body.qty / sqm_per_sqft
    decorative_amount = rounded(opening_area * DECORATIVE_RATE) if decorative or body.designPreset == "georgian-transom" else Decimal(0)
    fabric_amount = rounded(fabric_area * FABRIC_GLASS_RATE)
    supply += decorative_amount + fabric_amount
    total = supply + fitting_amount

    try:
        weights = quote["windowUnitWeight"]
        if long_span:
            installed_kg = sum((Decimal(str(weights[k])) for k in ("aluminiumKg","glassKg","hardwareKg")), Decimal(0))
            installed_kg += opening_ft * quote["trackCount"] * Decimal(str(basis["trackKgPerFt"]))
        else:
            installed_kg = Decimal(str(weights["totalKg"]))
    except (KeyError, TypeError, ValueError, ArithmeticError):
        installed_kg = None
    if installed_kg is not None and (not installed_kg.is_finite() or installed_kg <= 0):
        installed_kg = None
    known_weight = installed_kg if fabric else None
    if fabric:
        installed_kg = None

    glass_label = glass["label"]
    if body.designPreset == "double-divider":
        glass_label += " + 8 mm brown fluted middle bands"
    elif body.designPreset == "fluted-cross-band":
        glass_label = "8 mm clear vertical fluted glass + horizontal fluted band"
    elif body.designPreset == "low-contrast-band":
        glass_label += " + 8 mm brown fluted lower bands"
    elif body.designPreset == "nr-privacy":
        glass_label += " + NR privacy job work"
    elif body.designPreset == "georgian-transom":
        glass_label += " · single Georgian bar per panel"
    elif body.designPreset == "mixed-fluted":
        glass_label = "8 mm clear toughened + 8 mm brown fluted (alternating)"
    quote_note = ("Budget includes a track material allowance. Final track specification and support need site verification before fabrication; "
                  "any special track or support work is priced separately."
                  if long_span else None)
    svg = partition_svg(quote)
    if fabric:
        svg = _fabric_svg(svg, fabric, fabric_swatch)
    if long_span:
        svg = svg.replace("· Fixing depth ", "· Indicative depth ")
    # No internal BOM, cost, margin metadata, or editable vendor setup fields.
    return {
        "apiVersion": API_VERSION,
        "status": "budget",
        "svg": _validate_svg(_finish_svg(svg, body.finish)),
        "requiredTrackSpanMm": body.width,
        "profile": "16 × 45 mm",
        "hardwareSummary": "Top-roller sliding kit · fixed-panel top and floor connectors",
        "trackVerified": not long_span,
        "installationVerified": not long_span and not supply_only,
        "quoteNote": quote_note,
        "widthMm": body.width,
        "heightMm": body.height,
        "quantity": body.qty,
        "configuration": configuration,
        "layoutDecision": {"requested": body.configuration, "resolved": configuration,
                           "panelCount": len(quote["panels"]), "panelWidthMm": panel_width,
                           "wideFallback": panel_width > PANEL_PREFERRED_MAX},
        "glass": body.glass,
        "glassLabel": glass_label,
        "glazingValidation": {"status":"HOLD", "withinSeriesLimit":True, "thicknessMm":glass["thicknessMm"], "makeup":"single", "glassWeightKgPerUnit":(quote.get("windowUnitWeight") or {}).get("glassKg"), "gasketCompatibility":"owner_confirmed_for_compatible_glass", "checks":["Verify individual moving panel weight and top roller kit rated capacity before fabrication."]},
        "designPreset": body.designPreset,
        "designThumbnailUrl": gallery_thumbnail_url(body.designPreset),
        "accentGlass": accent["id"] if accent else None,
        "accentGlassLabel": accent["label"] if accent else None,
        "fabricMode": body.fabricMode,
        **({"fabricPattern": fabric_swatch["id"], "fabricPatternLabel": fabric_swatch["label"]} if fabric_swatch else {}),
        "fabricPanel": body.fabricPanel,
        "fabricZone": body.fabricZone,
        "fabricZones": fabric_choices,
        "decorativeAmount": money(decorative_amount),
        "fabricGlassAreaSqft": round(float(fabric_area), 5),
        "fabricGlassAmount": money(fabric_amount),
        "finish": body.finish,
        "stackSide": body.stackSide,
        "areaSqft": quote["areaSqft"],
        "totalAreaSqft": round(body.width * body.height * body.qty / SQMM_PER_SQFT, 5),
        "unitWeightKg": None if installed_kg is None else money(installed_kg),
        "totalWeightKg": None if installed_kg is None else money(installed_kg * body.qty),
        "knownUnitWeightKg": None if known_weight is None else money(known_weight),
        "knownTotalWeightKg": None if known_weight is None else money(known_weight * body.qty),
        "trackCount": quote["trackCount"],
        "fixingDepthMm": quote["fixingDepthMm"],
        "fixingNote": quote["fixingNote"],
        "priceBeforeGst": {"unitPrice": money(total / body.qty), "lineTotal": money(total), "currency": "INR"},
        "fittingPerSet": money(fitting_per_set),
        "fittingAmount": money(fitting_amount),
        "supplyAmount": money(supply),
        "serviceNote": ("Delivery only; delivery cost is confirmed separately. Includes setup guide, video and call guidance. No on-site fitting."
                        if supply_only else "Quoted fitting is included as a separate line."),
        "serviceArea": body.serviceArea,
        "serviceScope": "supply_only" if supply_only else "supply_and_installation",
    }
