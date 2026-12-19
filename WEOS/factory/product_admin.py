"""Product Library admin — CRUD for catalogue + materials + formula rules (JSON only)."""

from __future__ import annotations

import copy
import json
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any, Mapping

from WEOS.factory.tenant_catalogue import vendor_gst, write

from WEOS.factory.formula import MATERIAL_UNITS, validate_formula
from WEOS.factory.product_brand import product_brand_for_read, product_brand_for_write, vendor_brand_scope
from WEOS.factory.product_loader import RULE_FILES, list_products, load_product, product_dir
from WEOS.paths import products_dir

PRODUCTS_DIR = products_dir()



def save_product_bundle(product_id: str, directory: Path) -> None:
    meta = _read_json(directory / "product.json")
    files = {p.relative_to(directory).as_posix(): p.read_text(encoding="utf-8-sig")
             for p in directory.rglob("*.json") if p.is_file()}
    write("products", product_id, {
        "id": product_id, "displayName": meta.get("displayName") or product_id, "files": files,
    })

_META_KEYS = {
    "id", "displayName", "productType", "category", "units", "version", "status",
    "description", "tagline", "warranty", "heroImage", "gallery", "sectionDrawings",
    "specifications", "materials", "formulas", "pdfLayout", "brand", "engineeringRules",
    "glassRules", "hardwareRules", "weightRules", "pricingRules",
    "catalogue", "sectionSeries", "linkedProductId", "setup",
}


def _normalize_setup_field(raw: Any) -> dict[str, Any]:
    """Clean + enrich a series setup blob (safe on None/partial input)."""
    if not raw:
        return {}
    try:
        from WEOS.factory.product_setup import normalize_setup

        return normalize_setup(raw)
    except Exception:  # pragma: no cover - never block a save on setup issues
        return dict(raw) if isinstance(raw, Mapping) else {}


def _slug(value: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9_-]+", "_", value.strip().lower()).strip("_")
    return s or "product"


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def get_admin_product(product_id: str) -> dict[str, Any]:
    """Full editable product document for admin UI."""
    doc = load_product(product_id, strict=False)
    pdir = Path(doc.get("_product_dir") or product_dir(product_id))
    meta_path = pdir / "product.json"
    meta = _read_json(meta_path) if meta_path.is_file() else {"id": product_id}

    materials = meta.get("materials") or doc.get("materials") or []
    # Seed materials from hardware rules when empty
    if not materials and isinstance(doc.get("hardware"), list):
        materials = [
            {
                "id": _slug(str(h.get("part", f"hw_{i}"))),
                "name": h.get("part"),
                "category": h.get("category") or "hardware",
                "unit": str(h.get("unit", "PC")).upper().replace("PCS", "PC").replace("M", "RM") if h.get("unit") != "pcs" else "PC",
                "quantityFormula": h.get("quantityFormula", "1"),
                "lengthFormula": h.get("lengthFormula", "0"),
                "unitRate": h.get("unitRate", 0),
                "remarks": h.get("remarks", ""),
                "optionKey": h.get("optionKey"),
                "variants": h.get("variants"),
            }
            for i, h in enumerate(doc.get("hardware") or [])
        ]

    fabrication = None
    if meta.get("minimulRules"):
        from WEOS.factory.minimul import fabrication_inputs
        from WEOS.factory.section_catalogue import get_series
        fabrication = fabrication_inputs(meta, get_series(meta["sectionSeries"])["sections"])
    return {
        "fabricationInputs": fabrication,
        "id": meta.get("id", product_id),
        "displayName": meta.get("displayName", product_id),
        "productType": meta.get("productType"),
        "category": meta.get("category", "Windows"),
        "units": meta.get("units", "mm"),
        "version": meta.get("version", 1),
        "status": meta.get("status", "active"),
        "description": meta.get("description", ""),
        "tagline": meta.get("tagline", ""),
        "warranty": meta.get("warranty", ""),
        "heroImage": meta.get("heroImage"),
        "gallery": meta.get("gallery") or [],
        "sectionDrawings": meta.get("sectionDrawings") or [],
        "specifications": meta.get("specifications") or {},
        "materials": materials,
        "formulas": meta.get("formulas") or {},
        "pdfLayout": meta.get("pdfLayout") or {},
        "brand": product_brand_for_read(product_id, meta.get("brand")),
        "catalogue": meta.get("catalogue") or {},
        "sectionSeries": meta.get("sectionSeries"),
        "linkedProductId": meta.get("linkedProductId"),
        "setup": meta.get("setup") or {},
        "materialUnits": list(MATERIAL_UNITS),
        "rules": {
            "geometry": doc.get("geometry"),
            "glass": doc.get("glass"),
            "hardware": doc.get("hardware"),
            "brush": doc.get("brush"),
            "trackRail": doc.get("trackRail"),
            "cutList": doc.get("cutList"),
            "weight": doc.get("weight"),
            "quotation": doc.get("quotation"),
            "dimensioning": doc.get("dimensioning"),
            "bomExtras": doc.get("bomExtras"),
            "pricing": doc.get("pricing"),
        },
        "manufacturingReady": not (doc.get("_stub") or meta.get("status") == "stub"),
        "_path": str(pdir),
    }


def create_product(payload: Mapping[str, Any]) -> dict[str, Any]:
    pid = _slug(str(payload.get("id") or payload.get("displayName") or "new_product"))
    if (PRODUCTS_DIR / pid).exists() or pid in dict(list_products()):
        raise FileExistsError(f"Product '{pid}' already exists")
    if vendor_gst.get():
        with tempfile.TemporaryDirectory() as scratch:
            target = Path(scratch) / pid
            _create_product_files(pid, target, payload)
            save_product_bundle(pid, target)
    else:
        _create_product_files(pid, PRODUCTS_DIR / pid, payload)
        _mirror_to_db(pid)
    return get_admin_product(pid)


def _create_product_files(pid: str, target: Path, payload: Mapping[str, Any]) -> None:
    if target.exists():
        raise FileExistsError(f"Product '{pid}' already exists")
    target.mkdir(parents=True)
    (target / "rules").mkdir(exist_ok=True)

    from WEOS.factory.line_kind import (
        CATEGORY_FOR_TYPE,
        normalize_product_type,
    )

    ptype = normalize_product_type(payload.get("productType")) or "windows"
    category = payload.get("category") or CATEGORY_FOR_TYPE.get(ptype) or "Windows"

    meta = {
        "id": pid,
        "displayName": payload.get("displayName") or pid,
        "productType": ptype,
        "category": category,
        "units": payload.get("units") or "mm",
        "version": int(payload.get("version") or 1),
        "status": payload.get("status") or "stub",
        "description": payload.get("description") or "",
        "tagline": payload.get("tagline") or "",
        "warranty": payload.get("warranty") or "",
        "heroImage": payload.get("heroImage") or "/static/products/placeholder.svg",
        "gallery": list(payload.get("gallery") or []),
        "sectionDrawings": list(payload.get("sectionDrawings") or []),
        "specifications": dict(payload.get("specifications") or {}),
        "materials": list(payload.get("materials") or []),
        "formulas": dict(payload.get("formulas") or {}),
        "pdfLayout": dict(payload.get("pdfLayout") or {"customer": "woodenmax_customer", "factory": "woodenmax_factory"}),
        "brand": product_brand_for_write(payload.get("brand")),
        "catalogue": dict(payload.get("catalogue") or {}),
        "setup": _normalize_setup_field(payload.get("setup")),
    }
    _write_json(target / "product.json", meta)

    # Minimal stub quotation so catalogue quotes work
    if payload.get("status", "stub") == "stub" or not (target / "rules" / "quotation.json").is_file():
        _write_json(
            target / "rules" / "quotation.json",
            {
                "currency": "INR",
                "labourPerOpening": 0,
                "markupPercent": 15,
                "gstPercent": 18,
                "stub": True,
                "manualRatePerOpening": float(payload.get("manualRatePerOpening") or 0),
                "rates": {},
            },
        )


def _mirror_to_db(product_id: str) -> None:
    """Best-effort write-through of a product folder to the durable DB store."""
    try:
        from WEOS.db.product_store import snapshot_product

        snapshot_product(product_id)
    except Exception:  # pragma: no cover - persistence is best-effort
        pass


def update_product(product_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
    pdir = product_dir(product_id)
    if vendor_gst.get():
        with tempfile.TemporaryDirectory() as scratch:
            target = Path(scratch) / "product"
            shutil.copytree(pdir, target)
            _update_product_files(product_id, target, payload)
            save_product_bundle(product_id, target)
    else:
        _update_product_files(product_id, pdir, payload)
        _mirror_to_db(product_id)
    return get_admin_product(product_id)


def _update_product_files(product_id: str, pdir: Path, payload: Mapping[str, Any]) -> None:
    meta_path = pdir / "product.json"
    meta = _read_json(meta_path) if meta_path.is_file() else {"id": product_id}

    from WEOS.factory.line_kind import (
        CATEGORY_FOR_TYPE,
        SETUP_FORM_TYPES,
        category_for_product_type,
        normalize_product_type,
    )

    for key in (
        "displayName", "productType", "category", "units", "version", "status",
        "description", "tagline", "warranty", "heroImage", "gallery", "sectionDrawings",
        "specifications", "materials", "formulas", "pdfLayout", "brand",
        "catalogue", "sectionSeries", "linkedProductId", "setup",
    ):
        if key in payload:
            meta[key] = copy.deepcopy(payload[key])

    if vendor_brand_scope():
        # Copying a shared product into a vendor workspace must not retain the
        # shared brand. An omitted brand on an existing vendor item stays saved.
        previous = product_brand_for_read(product_id, meta.get("brand"))
        meta["brand"] = product_brand_for_write(payload["brand"]) if "brand" in payload else previous

    if "fabricationInputs" in payload:
        from WEOS.factory.minimul import checked_fabrication_inputs
        from WEOS.factory.section_catalogue import get_series
        if not meta.get("minimulRules") or not meta.get("sectionSeries"):
            raise ValueError("This product does not define editable fabrication inputs.")
        meta["minimulRules"] = checked_fabrication_inputs(
            meta["minimulRules"], payload["fabricationInputs"], get_series(meta["sectionSeries"])["sections"]
        )

    # Require a canonical product type on save (Product Library lock).
    ptype = normalize_product_type(payload.get("productType") or meta.get("productType"))
    if not ptype and "setup" in payload:
        stype = str((payload.get("setup") or {}).get("type") or "").lower()
        if stype in SETUP_FORM_TYPES:
            from WEOS.factory.product_setup import TYPE_TO_PRODUCT_TYPE

            mapped = TYPE_TO_PRODUCT_TYPE.get(stype, stype)
            ptype = normalize_product_type(mapped) or (
                "casements" if stype == "casement" else
                "telescopic" if stype == "telescopic" else
                "style" if stype == "style" else
                "sliding"
            )
    if not ptype:
        raise ValueError(
            "productType is required — select railing, staircase railing, windows, "
            "door, casements, pergolas, synchron, telescopic, fold, sliding, style, or shower partition"
        )
    meta["productType"] = ptype
    if not (payload.get("category") or meta.get("category")):
        meta["category"] = category_for_product_type(ptype) or CATEGORY_FOR_TYPE.get(ptype) or "Windows"
    elif payload.get("category"):
        meta["category"] = payload.get("category")

    # Series setup → normalise, then let it drive default section sizes for window worlds.
    if "setup" in payload:
        setup = _normalize_setup_field(payload.get("setup"))
        meta["setup"] = setup
        if setup and ptype not in ("railing", "staircase_railing", "pergolas", "shower_partition", "bathroom_ventilator"):
            try:
                sizes = (setup.get("derived") or {}).get("sectionSizes") or {}
                if sizes:
                    cat = meta.get("catalogue")
                    if not isinstance(cat, dict):
                        cat = {}
                    cat["sectionSizes"] = sizes  # setup is source of truth
                    meta["catalogue"] = cat
            except Exception:  # pragma: no cover
                pass

    # Railing worlds must never keep window series / catalogue / setup metadata.
    if ptype in ("shower_partition", "bathroom_ventilator"):
        if "setup" in payload and isinstance(payload.get("setup"), Mapping):
            meta["setup"] = dict(payload.get("setup") or {})
        meta["sectionSeries"] = None
    if ptype in ("railing", "staircase_railing", "pergolas"):
        meta["setup"] = {}
        meta["catalogue"] = {}
        meta["sectionSeries"] = None
        specs = dict(meta.get("specifications") or {})
        for k in (
            "profileSeries", "sectionSizeMm", "standardLength", "wallThicknessMm",
            "track", "sash", "interlock", "trackOptions", "glassTypes",
        ):
            specs.pop(k, None)
        meta["specifications"] = specs

    # Validate material formulas
    issues: list[str] = []
    for i, mat in enumerate(meta.get("materials") or []):
        for field in ("quantityFormula", "lengthFormula", "weightFormula"):
            if mat.get(field) in (None, ""):
                continue
            check = validate_formula(mat[field])
            if not check["ok"]:
                issues.append(f"materials[{i}].{field}: {check['error']}")
    if issues:
        raise ValueError("; ".join(issues))

    meta["version"] = int(meta.get("version") or 1) + (1 if payload.get("bumpVersion", True) else 0)
    _write_json(meta_path, meta)

    # Optional rules patch
    rules = payload.get("rules")
    if isinstance(rules, Mapping):
        rules_dir = pdir / "rules"
        rules_dir.mkdir(exist_ok=True)
        reverse = {v: k for k, v in RULE_FILES.items()}
        for section, data in rules.items():
            if data is None:
                continue
            stem = reverse.get(section, section)
            # map camel section names to file stems
            file_stem = {
                "geometry": "geometry", "glass": "glass", "hardware": "hardware",
                "brush": "brush", "trackRail": "track_rail", "cutList": "cutlist",
                "weight": "weight", "quotation": "quotation", "dimensioning": "dimensioning",
                "bomExtras": "bom_extras", "pricing": "pricing",
            }.get(section, stem)
            _write_json(rules_dir / f"{file_stem}.json", data)

    # Sync hardware.json from materials when requested or when materials present and syncHardware
    if payload.get("syncHardware", True) and meta.get("materials"):
        from WEOS.factory.materials_engine import materials_to_hardware_rules

        hw = materials_to_hardware_rules(meta["materials"])
        if hw:
            _write_json(pdir / "rules" / "hardware.json", hw)



def product_usage(product_id: str) -> dict[str, Any]:
    """How many live quote lines still reference this product/series id."""
    pid = str(product_id or "").strip()
    hits: list[dict[str, Any]] = []
    if not pid:
        return {"productId": pid, "referenced": False, "count": 0, "projects": []}
    try:
        from WEOS.factory.project_store import list_projects, load_project

        for row in list_projects(include_archived=True, company_gst=vendor_gst.get()):
            project_id = str(row.get("projectId") or "")
            if not project_id:
                continue
            try:
                doc = load_project(project_id)
            except Exception:
                continue
            for ln in doc.get("lines") or []:
                if not isinstance(ln, Mapping):
                    continue
                refs = {
                    str(ln.get("product") or "").strip(),
                    str(ln.get("productId") or "").strip(),
                    str(ln.get("sectionSeries") or "").strip(),
                    str((ln.get("setup") or {}).get("seriesId") or "").strip()
                    if isinstance(ln.get("setup"), Mapping)
                    else "",
                }
                if pid in refs:
                    hits.append(
                        {
                            "projectId": project_id,
                            "quotationId": doc.get("quotationId"),
                            "customer": doc.get("customer"),
                            "companyGst": doc.get("companyGst"),
                        }
                    )
                    break
    except Exception:
        pass
    return {
        "productId": pid,
        "referenced": bool(hits),
        "count": len(hits),
        "projects": hits[:20],
    }


def delete_product(product_id: str, *, hard: bool = False) -> dict[str, Any]:
    """Remove a product/series from the library.

    Soft-delete (default) archives the product so historical quotes keep resolving.
    Hard delete is allowed only when no live quote lines reference the id.
    """
    if vendor_gst.get():
        if hard:
            raise ValueError("Archive the product to preserve historical quotes.")
        update_product(product_id, {"status": "archived", "bumpVersion": False, "syncHardware": False})
        return {"deleted": product_id, "hard": False, "status": "archived", "usage": product_usage(product_id)}
    pdir = product_dir(product_id)
    meta_path = pdir / "product.json"
    if not meta_path.is_file() and not pdir.is_dir():
        raise FileNotFoundError(f"Product not found: {product_id}")
    usage = product_usage(product_id)
    if hard:
        if product_id == "29mm_sliding":
            raise ValueError("Core product 29mm_sliding cannot be hard-deleted")
        if usage.get("referenced"):
            raise ValueError(
                f"Cannot hard-delete {product_id}: used on {usage.get('count')} quote(s). "
                "Archive/hide it instead so historical quotes stay intact."
            )
        import shutil

        if pdir.is_dir():
            shutil.rmtree(pdir)
        try:
            from WEOS.db.product_store import delete_product as _db_delete

            _db_delete(product_id)
        except Exception:  # pragma: no cover
            pass
        return {"deleted": product_id, "hard": True, "status": "deleted", "usage": usage}
    meta = _read_json(meta_path) if meta_path.is_file() else {"id": product_id}
    meta["status"] = "archived"
    meta["id"] = meta.get("id") or product_id
    _write_json(meta_path, meta)
    _mirror_to_db(product_id)
    return {"deleted": product_id, "hard": False, "status": "archived", "usage": usage}
