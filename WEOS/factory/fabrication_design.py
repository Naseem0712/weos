"""Measured workshop designs, independent of commercial quotation dimensions."""
from __future__ import annotations

import math
from collections import defaultdict
from typing import Literal

from pydantic import BaseModel, Field, FiniteFloat

from WEOS.factory.fabrication import (
    _profile_identity, dimension, finalize_report, gate_profiles, pattern_positions, straight_cut,
)
from WEOS.factory.structural_catalogue import get_structural_section, resolve_kg_per_m

Positive = Field(gt=0, le=100000)


class Frame(BaseModel):
    profile: str = Field(min_length=1, max_length=160)
    joint: Literal["butt", "mitre"] = "butt"


class Slot(BaseModel):
    profile: str = Field(min_length=1, max_length=160)
    gap: FiniteFloat = Field(default=25, ge=0, le=1000)


class Compartment(BaseModel):
    height: FiniteFloat | None = Field(default=None, gt=0, le=100000)
    direction: Literal["vertical", "horizontal", "diagonal"] = "vertical"
    spacing: Literal["equal", "proportional", "fixed"] = "equal"
    slots: list[Slot] = Field(min_length=1, max_length=12)


class MeasuredProduct(BaseModel):
    name: str = Field(default="", max_length=100)
    width: FiniteFloat = Positive
    height: FiniteFloat = Positive
    qty: int = Field(default=1, ge=1, le=500)
    finish: str = Field(default="", max_length=80)
    colour: str = Field(default="", max_length=80)
    chokhat: Frame | None = None
    frame: Frame
    fitClearance: FiniteFloat = Field(default=0, ge=0, le=100)
    divider: str = Field(default="", max_length=160)
    panels: list[Compartment] = Field(min_length=1, max_length=12)


class MeasuredDesign(BaseModel):
    products: list[MeasuredProduct] = Field(min_length=1, max_length=40)
    supplierStock: dict[str, list[FiniteFloat]] = Field(default_factory=dict, max_length=100)
    kerf: FiniteFloat = Field(default=3, ge=0, le=30)
    trim: FiniteFloat = Field(default=0, ge=0, le=100)


class WorkshopOffcut(BaseModel):
    stockId: str = Field(pattern=r"^[A-Za-z0-9._-]{1,80}$")
    profile: str = Field(min_length=1, max_length=160)
    length: FiniteFloat = Field(gt=914.4, le=100000)
    finish: str = Field(default="", max_length=80)
    colour: str = Field(default="", max_length=80)


def _cut(tag, role, profile, length, qty, *, joint="butt", compartment=None, short=None):
    angle = 45 if joint == "mitre" else 90
    return {
        "member": tag, "role": role, "profile": profile, "lengthMm": dimension(length, positive=True),
        "shortPointMm": short, "qty": qty, "startAngle": angle, "endAngle": angle,
        "joint": joint, "compartment": compartment,
        "kgPerM": resolve_kg_per_m(profile).get("weightKgPerM"),
    }


def _frame_cuts(tag, profile, width, height, face, qty, joint):
    for side in ("left", "right", "top", "bottom"):
        vertical = side in {"left", "right"}
        length = height if vertical else width
        if joint == "butt" and not vertical:
            length -= 2 * face
        short = (straight_cut((0, 0), (length, 0), face=face, angles=(45, 45))["shortPointMm"]
                 if joint == "mitre" else length)
        yield _cut(f"{tag} {side}", tag, profile, length, qty, joint=joint, short=short)


def _panel_heights(panels, inner_height, divider_face):
    available = inner_height - (len(panels) - 1) * divider_face
    fixed = math.fsum(panel.height or 0 for panel in panels)
    automatic = sum(panel.height is None for panel in panels)
    if available <= 0 or automatic > 1:
        raise ValueError("Leave at most one compartment height on Auto and allow room for the dividers.")
    remaining = available - fixed
    if (automatic and remaining <= 0) or (not automatic and abs(remaining) > 1e-6):
        raise ValueError("Compartment heights plus divider faces must fit the inner frame exactly.")
    return [panel.height if panel.height is not None else remaining for panel in panels]


def diagonal_cut(width, height, start, end):
    """Intersect a 45-degree profile strip with the four clear-frame edges.

    Stations on each end are measured along the member axis from the longest
    blank's start. A change of boundary within the strip is a two-face notch.
    """
    root = math.sqrt(2)
    def edge(normal, start_side):
        total = normal * root
        if start_side:
            return min(width, total), max(0, total - width)
        return max(0, total - height), min(height, total)

    def end_points(start_side):
        corner = (width if start_side else height) / root
        offsets = [start, corner, end] if start + 1e-8 < corner < end - 1e-8 else [start, end]
        return [(offset, *edge(offset, start_side)) for offset in offsets]

    first = end_points(True)
    last = end_points(False)
    def axis(point):
        return (point[2] - point[1]) / root
    origin = min(map(axis, first))
    blank = max(map(axis, last)) - origin
    outline = [[p[1], p[2]] for p in first + list(reversed(last))]
    a0, a1 = first[0], last[0]
    b0, b1 = first[-1], last[-1]
    face_lengths = [axis(a1) - axis(a0), axis(b1) - axis(b0)]
    return {
        "outline": outline, "lengthMm": blank, "shortPointMm": max(0, min(face_lengths)),
        "startAngle": 45, "endAngle": 45,
        "joint": "45° bevel / corner notch" if len(first) + len(last) > 4 else "45° bevel",
        "sawPasses": 2 + (len(first) == 3) + (len(last) == 3),
        "endStationsMm": [[(p[0] - start, axis(p) - origin) for p in side] for side in (first, last)],
    }


def _panel_pattern(panel, resolve, x, y, width, height, name):
    horizontal = panel.direction == "horizontal"
    diagonal = panel.direction == "diagonal"
    profiles = [resolve(slot.profile) for slot in panel.slots]
    faces = [face for _, face in profiles]
    gaps = [slot.gap for slot in panel.slots]
    span = (width + height) / math.sqrt(2) if diagonal else height if horizontal else width
    positions = pattern_positions(span, faces, gaps, mode=panel.spacing)
    if len(positions) > 500:
        raise ValueError("Split this compartment to keep each panel at 500 members or fewer.")
    if len(positions) == 1 and panel.spacing != "fixed":
        positions[0]["start"] = (span - faces[0]) / 2
    rows = []
    for i, position in enumerate(positions, 1):
        a = position["start"]
        b = a + position["width"]
        profile, _ = profiles[(i - 1) % len(profiles)]
        diagonal_geometry = None
        if diagonal:
            diagonal_geometry = diagonal_cut(width, height, a, b)
            outline = [[x + px, y + py] for px, py in diagonal_geometry["outline"]]
            xs, ys = zip(*outline)
            bounds = [min(xs), min(ys), max(xs), max(ys)]
            length = diagonal_geometry["lengthMm"]
        elif horizontal:
            bounds, length = [x, y + a, x + width, y + b], width
        else:
            bounds, length = [x + a, y, x + b, y + height], height
        rows.append({
            "member": f"{name}/{i}", "compartment": name, "profile": profile["sectionId"],
            "direction": panel.direction, "bounds": bounds, "axisOrigin": ((x + y) / math.sqrt(2) if diagonal else y if horizontal else x),
            "localStart": a, "localEnd": b, "faceMm": position["width"],
            "gapMm": position["gap"], "outline": outline if diagonal else None, "lengthMm": length,
            "diagonalCut": diagonal_geometry,
            "profileData": profile,
        })
    return rows


def measured_report(doc, design, *, warehouse=()):
    report = {"quotation": doc.get("quotationId"), "project": doc.get("name"), "designs": [],
              "stock": [], "warnings": [], "approved": False, "measured": True}
    groups = defaultdict(list)
    profiles = {}
    def resolve(section_id):
        if section_id not in profiles:
            section = get_structural_section(section_id)
            if not section or section.get("sectionId") != section_id:
                raise ValueError(f"Select a valid profile ({section_id}).")
            snap = gate_profiles({section_id: section})[section_id]
            if section_id in design.supplierStock:
                lengths = design.supplierStock[section_id]
                if not lengths or len(lengths) > 12:
                    raise ValueError(f"Enter between one and twelve supplier lengths for {section_id}.")
                snap["stockLengthsMm"] = sorted({dimension(n, positive=True) for n in lengths})
            face = dimension(section.get("faceWidthMm") or section.get("widthMm"), positive=True)
            profiles[section_id] = snap, face
        return profiles[section_id]

    for index, product in enumerate(design.products, 1):
        tag = f"P{index}"
        name = product.name.strip() or tag
        try:
            x = y = 0
            width, height = product.width, product.height
            frames, cuts = [], []
            if product.chokhat:
                profile, face = resolve(product.chokhat.profile)
                frames.append({"id": "Chokhat", "frame": [0, 0, width, height], "faceMm": face, "code": profile.get("code") or profile["sectionId"]})
                cuts.extend(_frame_cuts(f"{tag} Chokhat", profile, width, height, face, product.qty, product.chokhat.joint))
                x = y = face + product.fitClearance
                width -= 2 * x
                height -= 2 * y
            profile, face = resolve(product.frame.profile)
            inner_w, inner_h = width - 2 * face, height - 2 * face
            dimension(inner_w, positive=True)
            dimension(inner_h, positive=True)
            frames.append({"id": "Frame", "frame": [x, y, width, height], "faceMm": face, "code": profile.get("code") or profile["sectionId"]})
            cuts.extend(_frame_cuts(f"{tag} Frame", profile, width, height, face, product.qty, product.frame.joint))
            if len(product.panels) > 1 and not product.divider:
                raise ValueError("Select the horizontal divider profile.")
            divider, divider_face = resolve(product.divider) if len(product.panels) > 1 else (None, 0)
            heights = _panel_heights(product.panels, inner_h, divider_face)
            clear_x, cursor = x + face, y + face
            compartments = []
            for i, (panel, panel_height) in enumerate(zip(product.panels, heights), 1):
                panel_id = f"Panel {i}"
                members = _panel_pattern(panel, resolve, clear_x, cursor, inner_w, panel_height, panel_id)
                for member in members:
                    cut = _cut(f"{tag}/{member['member']}", "Louver", member.pop("profileData"),
                               member["lengthMm"], product.qty, compartment=panel_id)
                    if member["diagonalCut"]:
                        geometry = member.pop("diagonalCut")
                        cut.update({key: geometry[key] for key in (
                            "shortPointMm", "joint", "startAngle", "endAngle", "sawPasses", "endStationsMm",
                        )})
                    cuts.append(cut)
                compartments.append({"id": panel_id, "frame": [clear_x, cursor, inner_w, panel_height],
                                     "clearMm": [inner_w, panel_height], "faceMm": 0, "members": members})
                cursor += panel_height
                if i < len(product.panels):
                    frames.append({"id": f"Divider {i}", "frame": [clear_x, cursor, inner_w, divider_face],
                                   "faceMm": 0, "code": divider.get("code") or divider["sectionId"]})
                    cuts.append(_cut(f"{tag} Divider {i}", "Divider", divider, inner_w, product.qty))
                    cursor += divider_face
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name}: {exc}") from exc
        for row in cuts:
            row["finish"], row["colour"] = product.finish, product.colour
            groups[(_profile_identity(row["profile"], product.finish, product.colour), design.kerf, design.trim)].append(row)
        report["designs"].append({"id": tag, "name": name, "productId": name, "widthMm": product.width,
                                  "heightMm": product.height, "qty": product.qty, "frames": frames,
                                  "compartments": compartments, "cuts": cuts})
    return finalize_report(report, groups, warehouse)
