"""Geometry-only metadata for interactive hinge previews; no hardware limits implied."""
from math import isfinite


def pivot_preview(rows, *, x_scale, y_scale, baseline):
    """Rows contain (element ID, left, right, top, bottom, hinge side) in SVG units."""
    data = []
    if min(x_scale, y_scale) <= 0:
        return ""
    for key, a, b, top, bottom, side in rows:
        side = {"left": "L", "right": "R", "top": "T"}.get(side, side)
        if side not in ("L", "R", "T") or not all(isfinite(v) for v in (a, b, top, bottom)):
            continue
        if b <= a or bottom <= top:
            continue
        data.append(f"{key} {a:.5f} {b:.5f} {top:.5f} {bottom:.5f} {side}")
    if not data:
        return ""
    return (f' data-pivot-layout="{"|".join(data)}"'
            f' data-pivot-scale="{x_scale:.8f} {y_scale:.8f}" data-pivot-plan-y="{baseline:.5f}"')


def named_section_pair(label):
    """Read two explicitly named section dimensions, not a series designation."""
    import re

    m = re.match(r"^\s*(\d+(?:\.\d+)?)\s*[×xX]\s*(\d+(?:\.\d+)?)(?=\s|[×xX]|$)", str(label or ""))
    return tuple(float(x) for x in m.groups()) if m else (0, 0)
