"""Vendor-only native 16x45 designs, distinct from public retail price presets.

All entries are editable divider and glazing recipes consumed by the existing
partition geometry, material and stock engines. No price/supplier overrides.
"""
import math

ASSEMBLY_ARCH_LAYOUTS = {
    "arch-full-opening": "Full opening · continuous grand arch",
    "arch-full-shallow": "Full opening · shallow segmental arch",
    "arch-full-tall": "Full opening · tall cathedral arch",
}

ARCH_LAYOUTS = {
    **ASSEMBLY_ARCH_LAYOUTS,
    "arch-alt-bottom-top": "Alternating capsule · bottom / top",
    "arch-alt-top-bottom": "Alternating capsule · top / bottom",
    "arch-top": "Inverted capsule · top connected",
    "arch-staggered": "Staggered tall and short arches",
    "arch-hourglass": "Hourglass · opposed arches",
    "arch-transom": "Arched insert with Georgian rail",
}
GEORGIAN_LAYOUTS = {
    "geo-cross": "Georgian cross · 4 panes",
    "geo-colonial-six": "Colonial grid · 6 panes",
    "geo-colonial-eight": "Colonial grid · 8 panes",
    "geo-nine": "Fine Georgian grid · 9 panes",
    "geo-prairie": "Prairie border · large central glass",
    "geo-offset": "Art Deco offset blocks",
    "geo-ladder": "Horizontal ladder · alternating bands",
    "geo-diagonal": "Alternating diagonal glass",
    "geo-chevron": "Chevron · mirrored diagonal pair",
    "geo-asymmetric": "Asymmetric stepped grid",
}
VENDOR_LAYOUT_PRESETS = {**ARCH_LAYOUTS, **GEORGIAN_LAYOUTS}

ACCENT = {"type": "fluted", "thickness": 8, "colour": "brown"}

def _arch(zone="1", edge="bottom", width=56, height=61):
    return dict(zone=zone, mode="arch", start=width, end=height, pieces=2, archAnchor=edge)

def _split(zone, axis, pos, end=None):
    return dict(zone=zone, axis=axis, start=pos, end=pos if end is None else end)

def _divide_chain(zone, axis, positions):
    """Split at ordered fractions of the full original span; return leaf IDs."""
    members, leaves, last = [], [], 0.0
    for pos in positions:
        members.append(_split(zone, axis, round((pos-last)/(100-last)*100, 4)))
        leaves.append(zone+"A"); zone += "B"; last = pos
    return members, leaves+[zone]

def _grid(columns, rows):
    members, cols = _divide_chain("1", "vertical", columns)
    leaves = []
    for z in cols:
        parts, panes = _divide_chain(z, "horizontal", rows)
        members.extend(parts); leaves.extend(panes)
    return members, leaves

def _assembly_arch(preset, count, width, height, accent_spec):
    if width is None or height is None:
        raise ValueError("Enter the opening dimensions for a continuous arch.")
    # One continuous guide across the closed elevation, NOT an arch repeated
    # in each independent sash. Feet are nearly at the outer panels' centres.
    edge = 0.52 / count
    if preset == "arch-full-tall":
        edge = 0.67 / count
    spring = {"arch-full-opening": .55, "arch-full-shallow": .70, "arch-full-tall": .42}[preset]
    apex = .91
    relative = [[edge,0.0]]
    for i in range(61):
        a = math.pi-i*math.pi/60
        relative.append([.5+(.5-edge)*math.cos(a),spring+(apex-spring)*math.sin(a)])
    relative.append([1-edge,0.0])
    # Outer textured glass and inner main glass are independently editable.
    return {"assemblyPaths":[{"mode":"path","points":[[x*width,y*height] for x,y in relative],
                             "relativePoints":relative,"insideFirst":True,
                             "pieces":1,"cadKind":"mirrorArch"}],
            "panels":{f"P{i}":{"dividers":[],"glass":{"1":{"type":"inherit"},
                              "1B":dict(accent_spec or ACCENT)}} for i in range(1,count+1)}}


def vendor_design(preset, count, accent_spec=None, *, width=None, height=None):
    if preset not in VENDOR_LAYOUT_PRESETS:
        raise ValueError("Unknown vendor design.")
    if preset in ASSEMBLY_ARCH_LAYOUTS:
        return _assembly_arch(preset, count, width, height, accent_spec)
    panels = {}
    for i in range(1, count+1):
        odd = i % 2 == 1
        glass = {"1": {"type": "inherit"}}
        accent = []
        if preset in ("arch-alt-bottom-top", "arch-alt-top-bottom", "arch-top", "arch-staggered"):
            bottom = ((odd if preset!="arch-alt-top-bottom" else not odd) and preset!="arch-top")
            # Alternation is by actual panel index, including the fixed panel.
            edge = "bottom" if bottom else "top"
            width, height = (62, 70) if odd else (45, 45)
            if preset!="arch-staggered": width,height=56,61
            dividers = [_arch(edge=edge,width=width,height=height)]
            accent = ["1A"]
        elif preset == "arch-hourglass":
            dividers=[_split("1","horizontal",50),_arch("1A","top",55,82),_arch("1B","bottom",55,82)]
            accent=["1AA","1BA"]
        elif preset == "arch-transom":
            dividers=[_arch(edge="bottom",width=60,height=78),_split("1A","horizontal",65)]
            accent=["1AB"]
        elif preset in ("geo-cross","geo-colonial-six","geo-colonial-eight","geo-nine","geo-prairie"):
            columns,rows={
                "geo-cross":([50],[50]),"geo-colonial-six":([50],[33.33,66.67]),
                "geo-colonial-eight":([50],[25,50,75]),"geo-nine":([33.33,66.67],[33.33,66.67]),
                "geo-prairie":([20,80],[18,82]),
            }[preset]
            dividers, leaves=_grid(columns,rows)
            if preset=="geo-prairie":accent=[leaves[0],leaves[2],leaves[6],leaves[8]]
        elif preset=="geo-offset":
            dividers=[_split("1","vertical",30 if odd else 70)]
            narrow,big=("1A","1B") if odd else ("1B","1A")
            dividers += [_split(big,"horizontal",35 if odd else 65),_split(narrow,"horizontal",72 if odd else 28)]
            accent=[big+("A" if odd else "B")]
        elif preset=="geo-ladder":
            dividers,leaves=_divide_chain("1","horizontal",[20,43,57,80])
            accent=[leaves[2]] if odd else [leaves[0],leaves[-1]]
        elif preset=="geo-diagonal":
            dividers=[_split("1","horizontal",30 if odd else 70,70 if odd else 30)]
            accent=["1B" if odd else "1A"]
        elif preset=="geo-chevron":
            dividers=[_split("1","vertical",50),_split("1A","horizontal",28,64),_split("1B","horizontal",64,28)]
            accent=["1AB","1BB"] if odd else ["1AA","1BA"]
        elif preset=="geo-asymmetric":
            dividers=[_split("1","vertical",38 if odd else 62)]
            a,b=("1A","1B") if odd else ("1B","1A")
            ar,_=_divide_chain(a,"horizontal",[25,75])
            br,_=_divide_chain(b,"horizontal",[42,62])
            dividers+=ar+br
            accent=[a+"BA",b+"BA"]
        glass.update({key:dict(accent_spec or ACCENT) for key in accent})
        panels[f"P{i}"]={"dividers":dividers,"glass":glass}
    return {"panels":panels}
