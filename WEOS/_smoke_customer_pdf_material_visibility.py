"""Customer PDF does not publish fabrication component names or mesh cost."""

from __future__ import annotations

import os
import tempfile

import fitz

os.environ["WEOS_DATA_DIR"] = tempfile.mkdtemp(prefix="weos_customer_material_visibility_")
for key in ("DATABASE_URL", "WEOS_DATABASE_URL", "POSTGRES_URL"):
    os.environ.pop(key, None)

from WEOS.factory.customer_pdf_specs import pdf_spec_rows
from WEOS.factory.marqt_pdf import _spec_rows, render_marqt_pdf
from WEOS.factory.materials_list import build_quote_materials_list, materials_list_html
from WEOS.factory.project_engine import calculate_line

BASE = {
    "product": "35mm_gulf", "system": "sliding", "width": 1500, "height": 1500,
    "trackCount": 3, "glassShutters": 2, "mesh": True, "meshShutters": 1,
    "meshRate": 65, "glass": "8mm_toughened", "sellingRate": 1200, "qty": 1,
}
CASEMENT = {
    "product": "40mm_casement_standard", "system": "casement", "width": 1500, "height": 1600,
    "glass": "8mm_toughened", "sellingRate": 1200, "qty": 1,
    "casementLayout": {"bands": [{"heightMm": 1600, "panels": [
        {"widthMm": 750, "role": "fix"}, {"widthMm": 750, "role": "openable"},
    ]}]},
}


def _customer_pdf_text(line):
    with fitz.open(stream=render_marqt_pdf({}, {"customer": "QA Fixture", "lines": [line]}), filetype="pdf") as doc:
        return " ".join(" ".join(page.get_text().split()) for page in doc)


def main():
    sliding = calculate_line(BASE, include_preview=False)
    printed = _customer_pdf_text(sliding)
    for visible in (
        "Left and right vertical tracks", "Sliding panel side frame", "Mesh shutter side frame",
        "Center meeting profile", "Reinforced center profile", "8 mm Toughened",
        "Standard mesh (in-track)", "Rate / sq ft", "1,200",
    ):
        assert visible in printed, visible
    for internal in ("mesh adepetr", "Glass reducer", "Hnadle side", "sft × ₹65"):
        assert internal not in printed, internal

    factory = materials_list_html(build_quote_materials_list([BASE]))
    for internal in ("mesh adepetr", "Glass reducer"):
        assert internal in factory, internal
    assert "₹65" in dict(_spec_rows(sliding, audience="factory"))["MESH"]

    casement = calculate_line(CASEMENT, include_preview=False)
    printed = _customer_pdf_text(casement)
    for term in ("Openable sash", "Outer frame", "Mullion"):
        assert term in printed, term
    assert "no Need Clip" not in printed and "Glazing bead" not in printed

    rolling = calculate_line({**BASE, "meshType": "rolling", "meshShutters": 0}, include_preview=False)
    specs = dict(pdf_spec_rows(rolling, _spec_rows(rolling)))
    assert specs["MESH"] == "yes · Rolling mesh · 1500 × 1500 mm"
    # The charged add-on still contributes to the customer's quote amount.
    assert rolling["selling"]["sellingAmount"] == 30_637.02
    assert "30,637.02" in _customer_pdf_text(rolling)
    assert "₹65" in dict(_spec_rows(rolling, audience="factory"))["MESH"]
    print("Customer/factory profile visibility and mesh costs verified.")


if __name__ == "__main__":
    main()
