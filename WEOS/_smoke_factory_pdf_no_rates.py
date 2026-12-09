"""Production-sheet rendering exposes technical data, never quote or purchase rates."""
from io import BytesIO
from unittest.mock import patch

from pypdf import PdfReader

from WEOS.factory.pdf_engine import build_factory_pdf_bytes
from WEOS.factory.project_engine import calculate_project


def extract(pdf):
    pages = PdfReader(BytesIO(pdf)).pages
    return "\n".join(p.extract_text() or "" for p in pages)


def main():
    base = dict(product="35mm_gulf", system="sliding", width=1500, height=1200, qty=2,
                trackCount=3, glassShutters=2, glass="8mm_toughened", colour="black_texture",
                frameMaterial="aluminium", locationName="North elevation", sellingRate=77713.91)
    result = calculate_project({"name":"Factory test","quotationId":"FACTORY-TEST-1","lines":[base]})
    result["price"]["total"] = 98005531.03
    result["lines"][0]["designCost"]["hardware"][0].update(rate=11884001.17, amount=11884002.18)
    result["lines"][0]["designCost"]["hardware"][0]["remarks"] = "Use outer face · Rate: 11884009.93"
    result["lines"].append(dict(product="railing", displayName="Railing test", width=970,
        height=1100, qty=1, options={"railingQuote":{"bomDetails":[
            {"name":"Fastener","qty":3,"unit":"PC","sizeMm":"8","rate":11884003.19,"amount":11884004.21}
        ]}}))
    result["lines"].append(dict(displayName="Cancelled dummy",cancelled=True,qty=9))
    pdf = build_factory_pdf_bytes(result)
    text = extract(pdf)
    for needle in ("Factory Production Sheet", "FACTORY-TEST-1", "North elevation",
                   "Opening 1500 x 1200 mm", "PLAN", "Qty 2", "black texture", "AkzoNobel",
                   "Frame material: aluminium", "Track jambs (left / right)", "Head (top track)",
                   "2 pcs x 1200 mm", "8mm Clear Toughened", "Pane 1:",
                   "Track connectors", "Use outer face", "Fastener", "Verify against the actual profile",
                   "Hardware: not recorded", "Recorded subtotal:"):
        assert needle in text, needle
    for commercial in ("98005531", "11884001", "11884002", "11884003", "11884004",
                       "11884009", "77713", "Cancelled dummy", "Scan to view quote"):
        assert commercial not in text, commercial
    with patch("WEOS.factory.pdf_engine._factory_reportlab", side_effect=RuntimeError("synthetic renderer failure")):
        text = extract(build_factory_pdf_bytes(result))
        assert "Factory sheet unavailable" in text and "FACTORY-TEST-1" in text
        assert "Total:" not in text and "98005531" not in text
    print("Factory elevation, technical schedules and price-free fallback verified.")


if __name__ == "__main__":
    main()
