"""Opening-specific wheel takeoff; prices are read from Hardware Library."""
from collections import defaultdict
from math import isfinite

from WEOS.factory.workshop_hardware_rates import workshop_rate

DOMAL_SERIES = frozenset({"27mm_domal", "27mm_high_end_domal"})
# Prefer the lightest adequate set, so the 2×2 set wins the 60–80 kg overlap.
SYSTEM_TIERS = ((40, "2×2", "system_wheel_40"), (80, "2×2", "system_wheel_80"),
                (120, "4×4", "system_wheel_120"), (180, "4×4", "system_wheel_180"))
SOURCE = "sliding.hardwarePack.autoWheel"
FOUR_WHEEL_REVIEW = "four 4×4 SS wheel assemblies quoted; verify mounting, load sharing and manufacturer system rating before fabrication."


def four_wheel_advisory(message):
    return str(message).endswith(FOUR_WHEEL_REVIEW)



def wheel_tier_label(model):
    if model == "2×2":
        return "2×2 nylon-coated SS wheel set"
    if model == "4×4":
        return "4×4 SS wheel set (uncoated)"
    return model



def is_glass_wheel(row):
    """Remove legacy glass wheel prices but not the separate mesh-wheel line."""
    source = str(row.get("source") or "")
    name = str(row.get("name") or "").lower()
    if source.endswith(".meshWheels") or "mesh" in name:
        return False
    return (source.endswith(".wheels") or str(row.get("kind") or "").lower() in {"wheel", "roller"}
            or "wheel" in name or "roller" in name)


def quote_wheels(*, domal, moving, loads):
    """Return quantity in purchase units, including trace and overload warnings."""
    groups = defaultdict(list)
    issues = []
    if not moving:
        return [], issues
    if domal:
        groups[(None, "Domal wheel", "domal_wheel", 2, "PC")] = list(moving)
    else:
        for index in moving:
            kg = loads.get(index)
            if kg is None or not isfinite(kg) or kg <= 0:
                issues.append(f"S{index + 1}: confirm glass and aluminium sash weight before choosing a wheel set.")
                continue
            tier = next((t for t in SYSTEM_TIERS if kg <= t[0]), None)
            if tier is None:
                # The largest workshop package is 180 kg for TWO assemblies.
                # Four assemblies use two actual priced packages; their
                # combined nominal arithmetic is NOT a certified system rating.
                cap, model, key = SYSTEM_TIERS[-1]
                if kg <= 2 * cap:
                    groups[(cap, f"{wheel_tier_label(model)} · four assemblies per shutter", key, 2, "SET")].append(index)
                    issues.append(f"S{index + 1}: sash {kg:.2f} kg — {FOUR_WHEEL_REVIEW}")
                else:
                    issues.append(f"S{index + 1}: sash {kg:.2f} kg exceeds the nominal four-assembly planning range; verify a rated heavy sliding system.")
                continue
            cap, model, key = tier
            groups[(cap, f"{wheel_tier_label(model)} · {cap} kg", key, 1, "SET")].append(index)
    lines = []
    for (capacity, name, key, per_leaf, unit), indices in groups.items():
        labels = ", ".join(f"S{i + 1}" + (f" {loads[i]:.2f} kg" if i in loads and not domal else "")
                           for i in indices)
        pcs_per_leaf = 2 if domal else 2 * per_leaf
        doubled = not domal and per_leaf == 2
        lines.append({"name": name, "id": f"hw_workshop_{key}", "qty": per_leaf * len(indices),
                      "qtyPerShutter": per_leaf, "unitRate": workshop_rate(key), "unit": unit,
                      "physicalPieces": pcs_per_leaf * len(indices), "weightCapacityKg": capacity,
                      "fourWheelMountingPending": doubled,
                      "source": SOURCE, "remarks": f"{pcs_per_leaf:g} pcs per shutter · {labels}" + (" · two sets; system capacity not verified" if doubled else ""),
                      "requiresSsRail": key in {"system_wheel_120", "system_wheel_180"}})
    return lines, issues


def sash_loads(cuts, panes_kg, leaves, count):
    """Use consumed sash pieces, not stock bars, outer tracks or mesh parts.

    The overlap stile allocation mirrors elevation (exterior track first).
    Unassigned profiles in the current BOM use a conservative upper bound.
    """
    if len(panes_kg) != count or any(kg <= 0 for kg in panes_kg):
        return {}, False
    loads = dict(enumerate(panes_kg))
    pairs = []
    if len(leaves) == count:
        for i in range(count - 1):
            if leaves[i]["trackDepth"] != leaves[i + 1]["trackDepth"]:
                pairs.extend([i, i + 1])
        pairs.sort(key=lambda i: -leaves[i]["trackDepth"])
    grouped = defaultdict(list)
    for cut in cuts:
        use = cut.get("use") or ""
        if (use.startswith("shutter_") or use in
            {"interlock_slim", "interlock_renf", "glass_reducer", "meeting"}):
            grouped[use].append(cut)
    if not any(x.startswith("shutter_") for x in grouped):
        return {}, False
    complete = all(float(c.get("weightKgPerM") or 0) > 0 for cuts in grouped.values() for c in cuts)
    exact_assignment = True
    for use, pieces in grouped.items():
        weights = [float(c.get("weightKgPerM") or 0) * c["lengthM"] for c in pieces]
        n = len(weights)
        if use in {"interlock_slim", "interlock_renf"} and len(pairs) == (
                len(grouped.get("interlock_renf", ())) + len(grouped.get("interlock_slim", ()))):
            offset = len(grouped.get("interlock_renf", ())) if use == "interlock_slim" else 0
            for i, weight in zip(pairs[offset:offset+n], weights):
                loads[i] += weight
        elif use in {"shutter_vertical", "shutter_handle"} and count == 3 and n == 2:
            for i, weight in zip((0, 2), weights):
                loads[i] += weight
        elif use == "meeting" and count == 4 and n <= 2:
            # The male/female member is attached to one (or both) centre stiles.
            exact_assignment = exact_assignment and n == 2
            for i in (1, 2):
                loads[i] += max(weights)
        elif n % count == 0 and len(set(weights)) == 1:
            for i in loads:
                loads[i] += sum(weights) / count
        else:
            exact_assignment = False
            # Up to two interlock/reducer stiles per sash; other unmatched
            # components are held entirely against each candidate shutter.
            upper = sum(sorted(weights, reverse=True)[:2]) if use.startswith("interlock") else sum(weights)
            for i in loads:
                loads[i] += upper
    return loads, complete and exact_assignment
