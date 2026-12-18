"""Customer-print profile and summary views of the calculated quotation."""

from __future__ import annotations

import re
from typing import Any, Mapping

from WEOS.factory.line_kind import line_world, totals_group_for_line
from WEOS.factory.quote_item_snapshot import get_item_snapshot
from WEOS.factory.window_specs import casement_panel_roles, clean_profile_print_name, sliding_fixed_indices


def is_window(line: Mapping[str, Any]) -> bool:
    world = line_world(line)
    if world != "other":
        return world == "window"
    layout, options = line.get("layout") or {}, line.get("options") or {}
    return bool(layout.get("system") or options.get("system") or line.get("system")
                or totals_group_for_line(line) == "Windows")


def window_category(line: Mapping[str, Any]) -> str:
    from WEOS.factory.quote_commercial import commercial_system_bucket

    if not is_window(line):
        return totals_group_for_line(line)
    layout = line.get("layout") or {}
    opts = line.get("options") or {}
    system = str(layout.get("system") or opts.get("system") or line.get("system") or "").lower()
    count = int(layout.get("glassCount") or opts.get("glassShutters") or line.get("glassShutters") or 0)
    if system in ("fixed", "fix", "fixed_glazing"):
        return "Fixed Glazing"
    bucket = commercial_system_bucket(line)
    if system in ("casement", "openable", "opening", "grid") or (not system and bucket == "casement"):
        roles = casement_panel_roles(line, count)
    elif system in ("sliding", "telescopic", "synchron") or (not system and bucket == "sliding"):
        fixed = set(sliding_fixed_indices(line, count))
        roles = ["fix" if i in fixed else "sliding" for i in range(count)]
    else:
        return totals_group_for_line(line)
    panels = [p for p in layout.get("panels", []) if isinstance(p, Mapping)]
    partitions = layout.get("partitions") or line.get("partitions") or opts.get("partitions")
    has_fixed = "fix" in roles or any(p.get("role") == "fix" for p in panels) or bool(partitions)
    operable = {role for role in roles if role != "fix"}
    if has_fixed and not operable:
        return "Fixed Glazing"
    if has_fixed or ("sliding" in operable and len(operable) > 1):
        return "Mixed Configurations"
    if system in ("sliding", "telescopic", "synchron") or operable == {"sliding"} or (not system and bucket == "sliding"):
        return "Sliding Windows"
    return "Casement / Openable Windows"


def _profile_role(row: Mapping[str, Any], fixed: bool) -> str:
    use = str(row.get("use") or row.get("role") or "").lower().replace(" ", "_")
    side = str(row.get("sides") or row.get("side") or "").lower().replace("_", " ")
    if use in ("track", "outer_track"):
        side = side.removeprefix("track ")
        return {
            "all sides": "Top, bottom and vertical tracks",
            "all": "Top, bottom and vertical tracks",
            "horizontal": "Top and bottom tracks",
            "top": "Top track",
            "bottom": "Bottom track",
            "left": "Left vertical track",
            "right": "Right vertical track",
            "vertical": "Left and right vertical tracks",
            "verticals": "Left and right vertical tracks",
        }.get(side, "Track" if not side or side == "track" else f"{side.capitalize()} track")
    if use == "mullion" and "transom" in side:
        return "Transom"
    if use.startswith("shutter") or use == "glass_shutter":
        if "vert" in side or "handle" in side:
            return "Handle-side vertical shutter"
        if "hor" in side or "top" in side or "bottom" in side:
            return {"shutter_top": "Shutter top", "shutter_bottom": "Shutter bottom"}.get(use, "Shutter top and bottom")
    if use in ("door", "sash", "fixed_panel", "fixed_glazing", "shutter", "glass_shutter"):
        return "Fixed Panel Profile" if fixed or use in ("fixed_panel", "fixed_glazing") else "Openable sash"
    if use in ("glass_clip", "glazing_bead"):
        return "Glazing bead"
    if use == "meeting":
        return "Meeting section"
    if use.startswith("interlock"):
        name = str(row.get("name") or "").lower()
        if use == "interlock_renf" or any(part in name for part in ("reinforc", "renf", "reinf")):
            return "Reinforcement interlock"
        if use == "interlock_slim" or "slim" in name:
            return "Slim interlock"
    if use.startswith("mesh_shutter"):
        return "Mesh shutter profile"
    return str(row.get("roleLabel") or use.replace("_", " ") or "Profile").capitalize()


_FACTORY_PROFILE_USES = frozenset({
    "mesh_adapter", "glass_reducer", "glass_clip", "glazing_bead",
    "interlock_mesh_slim", "track_rail",
})
_FACTORY_PROFILE_NAME = re.compile(
    r"\b(?:glass[ _-]+reducer|mesh[ _-]+(?:adapter|adaptor|adepetr)|glazing[ _-]+bead)\b",
    re.IGNORECASE,
)


def selected_profile_rows(
    line: Mapping[str, Any], *, fixed: bool, customer_only: bool = False,
) -> list[tuple[str, str, bool]]:
    from WEOS.factory.section_catalogue import get_series

    snapshot = get_item_snapshot(line).get("profile_snapshot") or {}
    chosen = list(snapshot.get("selectedProfiles") or (line.get("designCost") or {}).get("profiles") or [])
    opts = line.get("options") or {}
    fixed_id = snapshot.get("fixedPanelProfileId") or line.get("fixedPanelProfileId") or opts.get("fixedPanelProfileId")
    if fixed_id:
        chosen.append({"sectionId": fixed_id, "seriesId": snapshot.get("sectionSeries") or line.get("sectionSeries"),
                       "use": "fixed_panel"})
    saved_cards = snapshot.get("sections") or []
    line_cards = line.get("sectionDetails") or []
    catalogue = {}
    grouped = {}
    outer_track = None
    outer_track_size = (-1.0, -1.0, -1.0)
    for row in chosen:
        if not isinstance(row, Mapping):
            continue
        sid = str(row.get("sectionId") or row.get("profileId") or "")
        series = str(row.get("seriesId") or "")
        if series and series not in catalogue:
            try:
                catalogue[series] = get_series(series).get("sections") or []
            except FileNotFoundError:
                catalogue[series] = []
        card = next((card for card in (*saved_cards, *line_cards, *catalogue.get(series, []))
                     if sid and sid == str(card.get("sectionId") or card.get("id") or "")), {})
        name = clean_profile_print_name(row.get("catalogueName") or row.get("name") or card.get("name"))
        use = str(row.get("use") or row.get("role") or card.get("use") or "").strip().lower().replace(" ", "_")
        if customer_only and (use in _FACTORY_PROFILE_USES or (
            use in ("", "other", "section", "profile") and _FACTORY_PROFILE_NAME.search(name)
        )):
            continue
        width = row.get("wMm") or row.get("widthMm") or card.get("wMm") or card.get("widthMm")
        depth = row.get("hMm") or row.get("depthMm") or card.get("hMm") or card.get("sectionDepthMm")
        wall = row.get("wallMm") or row.get("wallThicknessMm") or card.get("wallMm") or card.get("wallThicknessMm")
        is_outer_track = use in ("track", "outer_track") or use.startswith("track_") and use != "track_rail"
        role = "Outer track" if customer_only and is_outer_track else _profile_role({**row, "use": use}, fixed)
        if customer_only and role == "Mesh shutter profile":
            role = {
                "mesh_shutter_vertical": "Mesh shutter side frame",
                "mesh_shutter_horizontal": "Mesh shutter top and bottom",
            }.get(use, role)
        display_name = "" if role == "Fixed Panel Profile" else name
        if customer_only:
            # Keep the chosen item geometry, not catalogue fabrication annotations.
            display_name = re.sub(r"\s*\(\s*(?:no\s+need\s+clip|no\s+clip)\s*\)", "", display_name, flags=re.I)
            if "shutter" in role.casefold():
                display_name = ""
        if role in ("Outer track", "Slim interlock", "Reinforcement interlock", "Meeting section") or name.casefold() == role.casefold():
            display_name = ""
        bits = [display_name] if display_name else []
        if width and depth:
            bits.append(f"{width} × {depth} mm")
        elif width:
            bits.append(f"width {width} mm")
        elif depth:
            bits.append(f"depth {depth} mm")
        if wall:
            bits.append(f"wall {wall} mm")
        complete = bool(width and depth and wall)
        if customer_only and is_outer_track:
            def dim(value):
                try:
                    return float(value or 0)
                except (TypeError, ValueError):
                    return 0.0
            w, d = dim(width), dim(depth)
            size = (max(w, d), min(w, d), dim(wall))
            if size > outer_track_size:
                outer_track_size = size
                outer_track = (role, " · ".join(bits) or "Dimensions unavailable", complete)
            continue
        mesh_role = customer_only and use.startswith("mesh_shutter")
        roles, text, _ = grouped.setdefault((series, sid or name, width, depth, wall, display_name, mesh_role),
                                            ([], " · ".join(bits), complete))
        if role not in roles:
            roles.append(role)
    return ([outer_track] if outer_track else []) + [(" / ".join(roles), text or "Dimensions unavailable", complete)
            for roles, text, complete in grouped.values()]


def profile_warnings(line: Mapping[str, Any], selected: list[tuple[str, str, bool]]) -> list[str]:
    if not is_window(line):
        return []
    if not selected:
        return ["Selected profile details unavailable"]
    return [f"{role}: missing width, depth or wall thickness" for role, _, complete in selected if not complete]


def count_profile_warnings(lines: list[Mapping[str, Any]]) -> int:
    return sum(
        bool(profile_warnings(line, selected_profile_rows(line, fixed=window_category(line) == "Fixed Glazing")))
        for line in lines if is_window(line)
    )


def indian_number_groups(text: str) -> str:
    """Format PDF numeric strings already rounded to their display precision."""
    def group(match: re.Match) -> str:
        digits = match.group().replace(",", "")
        head, tail = digits[:-3], digits[-3:]
        pairs = [head[max(index - 2, 0):index] for index in range(len(head), 0, -2)]
        return ",".join([*reversed(pairs), tail])

    return re.sub(r"(?<![\d,])\d{1,3}(?:,\d{3})+(?![\d,])", group, text)


def _customer_profile_rows(profiles: list[tuple[str, str, bool]]) -> list[tuple[str, str]]:
    rows = []
    for role, text, _ in profiles:
        if role.casefold() == "glass reducer" or not re.search(r"\d.*? mm", text):
            continue
        if "shutter" in role.casefold() and "mesh" not in role.casefold():
            if " / " in role:
                role = "Sliding panel frame"
            elif "vertical" in role.casefold():
                role = "Sliding panel side frame"
            else:
                role = "Sliding panel horizontal frame"
            text = text.split(" · ", 1)[-1] if " · " in text and not text[0].isdigit() else text
        elif "mesh shutter" in role.casefold() and " / " in role:
            role = "Mesh shutter frame"
        elif role == "Reinforcement interlock":
            role = "Reinforced interlock"
        rows.append((role, text))
    return rows


def _hardware_summary(line: Mapping[str, Any], *, fixed: bool) -> str:
    options = line.get("options") or {}
    saved = line.get("pdfHardwareSelections") or {}
    specs = line.get("specifications") or {}

    def selected(*keys: str) -> str:
        for source in (saved, options, line, specs):
            for key in keys:
                value = source.get(key)
                if isinstance(value, str) and value.strip():
                    return " ".join(value.split())
        return ""

    details = []
    if not fixed:
        for label, keys in (
            ("Type", ("hardwareType", "handleName")),
            ("Finish", ("hardwareColour", "hardwareColor", "handleFinish", "handleColour")),
            ("Brand", ("hardwareBrand", "handleBrand")),
        ):
            value = selected(*keys)
            if value:
                details.append(f"{label}: {value}")

    cost = line.get("designCost") or {}
    parts = [row for row in [*(cost.get("hardware") or []), *(line.get("hardware") or [])]
             if isinstance(row, Mapping)]
    names = " ".join(f"{row.get('name') or ''} {row.get('catalogueName') or ''}" for row in parts).casefold()
    seals = []
    if "epdm" in names or cost.get("epdmCost"):
        seals.append("EPDM gaskets")
    elif "gasket" in names:
        seals.append("gaskets")
    if "brush" in names or cost.get("brushCost") or (line.get("brush") or {}).get("totalMeters"):
        seals.append("brush seals")
    summary = " · ".join(details)
    if seals:
        sealing = "Fitted with " + " and ".join(seals) + " for a neat seal."
        return f"{summary}. {sealing}" if summary else sealing
    return summary


def _window_note_conflicts(note: str, specs: list[tuple[str, str]]) -> bool:
    """Detect only unambiguous legacy spec contradictions; keep custom notes."""
    fields = dict(specs)
    thick = re.match(r"\s*(\d+(?:\.\d+)?)\s*mm\b", fields.get("GLASS", ""), re.I)
    note_glass = re.findall(r"\b(\d+(?:\.\d+)?)\s*mm\s+(?:(?:clear|toughened|frosted|laminated)\s+)?glass\b", note, re.I)
    if thick and note_glass and all(float(v) != float(thick.group(1)) for v in note_glass):
        return True
    tracks = re.match(r"\s*(\d+(?:\.\d+)?)\b", fields.get("TRACK COUNT", ""))
    note_tracks = re.findall(r"\b(\d+(?:\.\d+)?)[\s-]*tracks?\s+sliding\b", note, re.I)
    return bool(tracks and note_tracks and all(float(v) != float(tracks.group(1)) for v in note_tracks))


def pdf_spec_rows(line: Mapping[str, Any], base: list[tuple[str, str]]) -> list[tuple[str, str]]:
    if not is_window(line):
        return base
    fixed = window_category(line) == "Fixed Glazing"
    profiles = selected_profile_rows(line, fixed=fixed, customer_only=True)
    if profiles:
        base = [(a, b) for a, b in base if a not in ("TRACK", "SASH", "FRAME")]
        layout = line.get("layout") or {}
        count = layout.get("trackCount") or (line.get("options") or {}).get("trackCount") or line.get("trackCount")
        if count and any("track" in role.lower() for role, _, _ in profiles):
            base.insert(2, ("TRACK COUNT", f"{float(count):g}" if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", str(count)) else str(count)))
        base[2:2] = _customer_profile_rows(profiles)
    else:
        # Older quotations without a resolved BOM can still carry explicit saved print data.
        snapshot = get_item_snapshot(line).get("profile_snapshot") or {}
        saved = line.get("pdfSavedSectionSpecs") or {}
        base = [(a, b) for a, b in base if a not in ("TRACK", "SASH", "FRAME")]
        for label, key in (("TRACK", "trackPrint"), ("FRAME", "framePrint"), ("SASH", "sashPrint")):
            if saved.get(key):
                base.insert(2, (label, saved[key]))
        if fixed and snapshot.get("fixedPanelPrint"):
            base.insert(2, ("Fixed Panel Profile", snapshot["fixedPanelPrint"]))
    # Some older fixed quotes stored the selected panel under the saved sash label.
    saved = line.get("pdfSavedSectionSpecs") or {}
    if fixed and not any(label in ("Fixed Panel Profile", "SASH") for label, _ in base) and saved.get("sashPrint"):
        base.insert(2, ("SASH", saved["sashPrint"]))
    base = [(label, value) for label, value in base if label not in {
        "HANDLE", "HARDWARE", "LOCKING SYSTEM", "HINGES", "LIMITATION ARM",
        "SIDE-SWING STAY", "TOP-HUNG STAY", "TOP PIVOT", "FLOOR SPRING", "DOOR CLOSER",
        "EPDM", "BRUSH", "GASKET",
    }]
    hardware = _hardware_summary(line, fixed=fixed)
    if hardware:
        position = next((i for i, (label, _) in enumerate(base) if label == "NOTE"), len(base))
        base.insert(position, ("Hardware" if not fixed else "Sealing", hardware))
    if fixed:
        fixed_rows = []
        for label, value in base:
            if label == "SASH":
                dimensions = re.search(r"\d[\d.]*\s*[×x]\s*\d[\d.]*\s*mm.*", value)
                if dimensions:
                    fixed_rows.append(("Fixed Panel Profile", dimensions.group()))
            elif label not in ("HANDLE", "DOOR", "SHUTTER", "TYPE") and not any(
                hardware in label.upper() for hardware in ("HINGE", "STAY", "LOCK", "SPRING", "LIMITATION")
            ):
                fixed_rows.append((label, value))
        base = fixed_rows
        base.insert(2, ("TYPE", "Fixed Glazing"))
    checked = []
    for label, value in base:
        if label == "NOTE" and _window_note_conflicts(value, base):
            # The old default brochure sentence was reused for unrelated glass/track options.
            legacy = re.fullmatch(r"\s*\d+\s*track sliding windows?,\s*\d+\s*mm glass with exterior grade .+?"
                                  r"powder co\w+,\s*tracks\s+[\dX×. ]+\s*mm,\s*shutter\s+[\dX×. ]+\s*mm,"
                                  r"\s*slim interlock\.?\s*", value, re.I | re.S)
            if legacy:
                continue
            checked.append(("NOTE — VERIFY", "Does not match the selected specs above. " + value))
        else:
            checked.append((label, value))
    return checked


def summary_rows(lines: list[Mapping[str, Any]]) -> list[tuple[str, str]]:
    from WEOS.factory.line_addons import is_line_cancelled
    from WEOS.factory.quote_commercial import _area_sqft, _product_amount, _qty
    from WEOS.factory.pdf_fonts import money_text

    buckets = {}
    for line in lines:
        if is_line_cancelled(line):
            continue
        label = window_category(line)
        qty, area, amount = buckets.get(label, (0, 0.0, 0.0))
        buckets[label] = (qty + _qty(line), area + _area_sqft(line), amount + _product_amount(line))
    return [(label, f"{qty} Nos · {round(area, 4):g} sft · {money_text(amount)}")
            for label, (qty, area, amount) in buckets.items()]
