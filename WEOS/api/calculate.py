"""API calculate service — single-line JSON response (WEOS)."""

from __future__ import annotations

import base64
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from WEOS.factory.image_engine import svg_to_png_data_url
from WEOS.factory.pdf_engine import build_quote_pdf_bytes, export_pdf
from WEOS.factory.pipeline import generate_job
from WEOS.factory.product_loader import list_products, load_product
from WEOS.factory.svg_export import render_svg_string
from WEOS.paths import PACKAGE_ROOT, output_dir

WEOS_ROOT = PACKAGE_ROOT
OUTPUT_DIR = output_dir()


def _brush_summary(brush_items: list) -> dict[str, Any]:
    total_m = 0.0
    pieces = []
    for b in brush_items:
        d = b.as_dict() if hasattr(b, "as_dict") else b
        if str(d.get("description", "")).endswith("TOTAL"):
            total_m = float(d.get("length_mm", 0)) / 1000.0
        else:
            pieces.append(
                {
                    "name": d.get("description"),
                    "qty": d.get("quantity"),
                    "lengthMm": d.get("length_mm"),
                    "unit": d.get("unit"),
                }
            )
    return {"totalMeters": round(total_m, 3), "pieces": pieces}


def build_api_response(
    *,
    product: str = "29mm_sliding",
    width: float,
    height: float,
    glass: str | None = "5mm_clear",
    colour: str | None = "white",
    handle: str | None = "standard",
    include_quote: bool = True,
    include_pdf: bool = True,
    include_svg: bool = True,
    include_png: bool = True,
    include_json: bool = True,
    include_bom: bool = True,
    include_dxf: bool = False,
    persist: bool = True,
) -> dict[str, Any]:
    """Single opening calculate — DXF defaults OFF."""
    job = generate_job(
        width,
        height,
        product,
        glass=glass,
        colour=colour,
        handle=handle,
    )

    colour_id = (colour or "white").lower().replace(" ", "_")
    svg = render_svg_string(job.drawing, colour=colour_id) if include_svg or include_png or include_pdf else ""

    png_data_url = None
    if include_png and svg:
        png_data_url = svg_to_png_data_url(svg, scale=0.5)

    quote = job.quotation.as_dict() if job.quotation else None
    weight = job.weight.as_dict() if job.weight else None

    glass_spec = _resolve_glass_spec(product, glass)

    price_block = None
    if include_quote and quote:
        price_block = {
            "currency": quote["currency"],
            "subtotal": quote["subtotal"],
            "markupPercent": quote["markup_percent"],
            "markupAmount": quote.get("markup_amount", 0),
            "afterMarkup": quote.get("after_markup", quote["subtotal"]),
            "gstPercent": quote.get("gst_percent", 0),
            "gstAmount": quote.get("gst_amount", 0),
            "total": quote["total"],
        }

    job_id = f"{job.profile_id}_{int(width)}x{int(height)}_{uuid.uuid4().hex[:8]}"
    downloads: dict[str, str | None] = {"pdf": None, "image": None, "json": None, "svg": None, "dxf": None}

    if persist:
        out = OUTPUT_DIR / job_id
        out.mkdir(parents=True, exist_ok=True)
        if include_svg and svg:
            svg_path = out / "preview.svg"
            svg_path.write_text(svg, encoding="utf-8")
            downloads["svg"] = str(svg_path.as_posix())
        if include_png and png_data_url:
            from WEOS.factory.image_engine import export_png_from_svg

            png_path = export_png_from_svg(svg, out / "preview.png")
            downloads["image"] = str(png_path.as_posix()) if png_path else ("data-url" if png_data_url else None)
        if include_json:
            from WEOS.factory.json_export import export_json

            jp = export_json(job, out / "manufacturing.json")
            downloads["json"] = str(jp.as_posix())
        if include_dxf:
            from WEOS.factory.dxf_export import export_dxf

            downloads["dxf"] = str(export_dxf(job.drawing, out / "factory.dxf").as_posix())

    response: dict[str, Any] = {
        "jobId": job_id,
        "createdAt": datetime.now(timezone.utc).isoformat(),
        "product": {"id": job.profile_id, "displayName": job.display_name},
        "width": job.width,
        "height": job.height,
        "options": {
            "glass": glass,
            "colour": colour_id,
            "handle": (handle or "standard").lower().replace(" ", "_"),
        },
        "preview": {"svg": svg if include_svg else None, "png": png_data_url if include_png else None},
        "price": price_block,
        "weight": {
            "aluminiumKg": round(weight["aluminium_kg"], 3) if weight else None,
            "glassKg": round(weight["glass_kg"], 3) if weight else None,
            "hardwareKg": round(weight["hardware_kg"], 3) if weight else None,
            "totalKg": round(weight["total_kg"], 3) if weight else None,
        }
        if weight
        else None,
        "glassSpec": glass_spec,
        "glass": [
            {
                "name": g.name,
                "qty": g.quantity,
                "width": round(g.width_mm, 1),
                "height": round(g.height_mm, 1),
                "thicknessMm": g.thickness_mm,
                "areaM2": round(g.area_m2, 4),
                "weightKg": round(g.weight_kg, 3),
                "spec": glass_spec.get("specLine") if glass_spec else None,
                "colour": glass_spec.get("colour") if glass_spec else None,
                "toughened": glass_spec.get("toughened") if glass_spec else None,
                "makeup": glass_spec.get("makeup") if glass_spec else None,
            }
            for g in job.glass
        ],
        "hardware": [
            {
                "name": h.description,
                "qty": h.quantity,
                "unit": h.unit,
                "lengthMm": h.length_mm,
                "unitRate": h.unit_rate,
                "remarks": h.remarks,
            }
            for h in job.hardware
        ],
        "brush": _brush_summary(job.brush),
        "trackRail": [
            {"name": t.description, "qty": t.quantity, "lengthMm": t.length_mm, "unit": t.unit}
            for t in job.track_rail
        ],
        "cutList": [c.as_dict() for c in job.cut_list] if include_bom else None,
        "bom": [b.as_dict() for b in job.bom] if include_bom else None,
        "quotation": quote if include_quote else None,
        "downloads": downloads,
        "flags": {
            "includeQuote": include_quote,
            "includePdf": include_pdf,
            "includeSvg": include_svg,
            "includePng": include_png,
            "includeJson": include_json,
            "includeBom": include_bom,
            "includeDxf": include_dxf,
        },
    }

    if include_pdf and persist:
        out = OUTPUT_DIR / job_id
        pdf_path = export_pdf(response, out / "quotation.pdf", kind="customer")
        downloads["pdf"] = str(pdf_path.as_posix())
        response["downloads"] = downloads
        response["pdfBase64"] = base64.b64encode(build_quote_pdf_bytes(response)).decode("ascii")
    elif include_pdf:
        response["pdfBase64"] = base64.b64encode(build_quote_pdf_bytes(response)).decode("ascii")

    return response


def _resolve_glass_spec(product_id: str, glass_id: str | None) -> dict[str, Any] | None:
    """Resolve a printable glass spec from the selected id — exact match only.

    Never collapse laminated/DGU to a round 8/10/12/15mm single pane.
    """
    if not glass_id:
        return None
    from WEOS.factory.quote_item_snapshot import build_glass_snapshot

    snap = build_glass_snapshot({"glass": glass_id, "product": product_id})
    if snap and snap.get("display_label"):
        out = dict(snap)
        out["selectedOptionId"] = str(glass_id).lower().replace(" ", "_")
        out["specLine"] = snap.get("display_label")
        out["id"] = snap.get("glass_id") or glass_id
        return out
    return None


def products_catalog() -> list[dict[str, Any]]:
    from WEOS.factory.tenant_catalogue import batch_product_reads

    with batch_product_reads():
        return _build_products_catalog()


def _build_products_catalog() -> list[dict[str, Any]]:
    items = []
    for pid, name in list_products():
        try:
            p = load_product(pid, strict=False)
            status = str(p.get("status") or "active").lower()
            # Hidden = superseded dummy/stub series (kept on disk, not selectable)
            if status in ("hidden", "archived", "deleted"):
                continue
            pricing = p.get("pricing") or {}
            section_sizes = None
            setup = p.get("setup") if isinstance(p.get("setup"), dict) else None
            if setup:
                try:
                    from WEOS.factory.product_setup import derive_section_sizes, normalize_setup

                    norm = normalize_setup(setup) if setup.get("type") or setup.get("casement") else setup
                    section_sizes = derive_section_sizes(norm) or None
                except Exception:
                    section_sizes = None
            cat = dict(p.get("catalogue") or {})
            if section_sizes and not cat.get("sectionSizes"):
                cat["sectionSizes"] = section_sizes
            track_options = []
            setup_type = None
            if setup:
                try:
                    from WEOS.factory.product_setup import defined_track_options, normalize_setup

                    norm = normalize_setup(setup)
                    setup_type = str(norm.get("type") or "") or None
                    track_options = [
                        {"id": o["id"], "label": o.get("label") or f"{o['id']} track", "trackCount": o.get("trackCount")}
                        for o in defined_track_options(norm)
                    ]
                except Exception:
                    track_options = []
            if not track_options:
                # Catalogue track list (Excel series without full setup yet)
                raw_opts = cat.get("trackOptions") or []
                if isinstance(raw_opts, (list, tuple)):
                    for t in raw_opts:
                        try:
                            tid = "2.5" if abs(float(t) - 2.5) < 0.01 else str(int(float(t)))
                        except (TypeError, ValueError):
                            continue
                        track_options.append({"id": tid, "label": f"{tid} track", "trackCount": float(tid) if tid != "2.5" else 2.5})
            # Keep catalogue.trackOptions in sync with Series Setup so UI fallback
            # (when trackOptions field is missing/stale) still offers 2/3/4 correctly.
            if track_options:
                cat["trackOptions"] = [
                    float(o["trackCount"]) if o.get("trackCount") is not None else float(o["id"])
                    for o in track_options
                    if o.get("id") is not None
                ]
            glass_options = (p.get("glass") or {}).get("options") or []
            if pid == "minimul":
                from WEOS.factory.glass_catalogue import list_glass
                from WEOS.factory.minimul import _valid_glass
                glass_options = [{**g, "label": g.get("display_label") or g.get("name") or g["id"]}
                                 for g in list_glass() if _valid_glass(g, cat)]
            items.append(
                {
                    "id": pid,
                    "displayName": name,
                    "status": p.get("status", "active"),
                    "category": p.get("category", "Windows"),
                    "tagline": p.get("tagline"),
                    "description": p.get("description"),
                    "heroImage": p.get("heroImage"),
                    "gallery": p.get("gallery") or [],
                    "specifications": p.get("specifications") or {},
                    "warranty": p.get("warranty"),
                    "colours": pricing.get("colours") or [],
                    "handles": pricing.get("handles") or [],
                    "hardwareOptions": pricing.get("hardwareOptions") or [],
                    "glassOptions": glass_options,
                    "defaults": pricing.get("defaultOptions") or {},
                    "catalogue": cat,
                    "sectionSeries": p.get("sectionSeries"),
                    "linkedProductId": p.get("linkedProductId"),
                    "sectionSizes": section_sizes,
                    "productType": p.get("productType"),
                    "setupType": setup_type,
                    "trackOptions": track_options,
                    "manufacturingReady": not (p.get("_stub") or p.get("status") == "stub"),
                    "ratesEditable": bool(p.get("ratesEditable", True)),
                }
            )
        except Exception as exc:
            items.append({"id": pid, "displayName": name, "error": str(exc)})
    return items


def get_product_detail(product_id: str) -> dict[str, Any]:
    """Full catalogue + engineering rules summary for Product Details UI."""
    from WEOS.factory.product_brand import product_brand_for_read

    p = load_product(product_id, strict=False)
    pricing = p.get("pricing") or {}
    geom = p.get("geometry") or {}
    glass = p.get("glass") or {}
    specs = dict(p.get("specifications") or {})
    # Merge live geometry into specs display (rules JSON is source of truth)
    if geom:
        specs.setdefault("trackWidthMm", geom.get("trackWidth"))
        specs.setdefault("frameWidthMm", geom.get("frameWidth"))
        specs.setdefault("interlockWidthMm", geom.get("interlockWidth"))
        specs.setdefault("overlapMm", geom.get("overlap"))
        specs.setdefault("glassClipMm", geom.get("glassClip"))
        specs.setdefault("trackCount", geom.get("trackCount"))
        specs.setdefault("shutterCount", geom.get("shutterCount"))
    if glass:
        specs.setdefault("glassThicknessMm", glass.get("thicknessMm"))
        specs.setdefault("glassDensityKgPerM3", glass.get("densityKgPerM3"))
    return {
        "id": p.get("id", product_id),
        "displayName": p.get("displayName"),
        "category": p.get("category", "Windows"),
        "status": p.get("status", "active"),
        "tagline": p.get("tagline"),
        "description": p.get("description"),
        "warranty": p.get("warranty"),
        "heroImage": p.get("heroImage"),
        "gallery": p.get("gallery") or [],
        "sectionDrawings": p.get("sectionDrawings") or [],
        "specifications": specs,
        "colours": pricing.get("colours") or [],
        "handles": pricing.get("handles") or [],
        "hardwareOptions": pricing.get("hardwareOptions") or [],
        "glassOptions": glass.get("options") or [],
        "defaults": pricing.get("defaultOptions") or {},
        "quotation": p.get("quotation") or {},
        "manufacturingReady": not (p.get("_stub") or p.get("status") == "stub"),
        "rulesPath": p.get("_path"),
        "geometry": geom,
        "provenance": p.get("_provenance") or {},
        "materials": p.get("materials") or [],
        "formulas": p.get("formulas") or {},
        "pdfLayout": p.get("pdfLayout") or {},
        "brand": product_brand_for_read(product_id, p.get("brand")),
        "catalogue": p.get("catalogue") or {},
        "sectionSeries": p.get("sectionSeries"),
    }
