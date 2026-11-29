"""Customer PDF identity, resolved profiles and measured page layout regression."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from urllib.parse import unquote

import fitz as pymupdf

os.environ["WEOS_DATA_DIR"] = tempfile.mkdtemp(prefix="weos_customer_layout_")
for key in ("DATABASE_URL", "WEOS_DATABASE_URL", "POSTGRES_URL"):
    os.environ.pop(key, None)

from WEOS.api.server import _pdf_filename, _pdf_response
from WEOS.factory.customer_pdf_specs import selected_profile_rows, window_category
from WEOS.factory.marqt_pdf import render_marqt_pdf
from WEOS.factory.project_engine import calculate_project
from WEOS.factory.project_store import empty_project, save_project


def check_pages(pdf: bytes) -> str:
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        for page in doc:
            words = page.get_text("words")
            assert words, f"Blank page {page.number + 1}"
            assert all(19 <= word[0] < word[2] <= page.rect.width - 19 for word in words), page.number + 1
            assert all(18 <= word[1] < word[3] <= page.rect.height - 16 for word in words), page.number + 1
        return "\n".join(page.get_text() for page in doc)


def main():
    assert _pdf_filename("AK-26/00043/A1", "SAMEER JI", "PRJ-1", "customer") == "SAMEER JI - AK-26-00043-A1.pdf"
    long_filename = _pdf_filename("AK-26/TEST/A1", "Élodie " * 100, "PRJ-1", "customer")
    assert len(long_filename.encode("utf-8")) <= 244
    assert long_filename.endswith(" - AK-26-TEST-A1.pdf")
    base = {"width": 1800, "height": 2100, "qty": 2, "glassShutters": 2,
            "glass": "8mm_toughened", "sellingRate": 1250.1234, "saleUnit": "sqft"}
    fixed = {"product": "50mm_casement_prestige", "system": "casement",
             "casementPanels": [{"role": "fix"}, {"role": "fix"}],
             "fixedPanelProfileId": "50mm_casement_prestige__door_slim"}
    location = "FF Staircase Window Casement Type · Guest Landing " * 8
    lines = [
        {**base, "lineId": "w1", "product": "29mm_sliding", "sectionSeries": "29mm_premium",
         "system": "sliding", "trackCount": 2},
        {**base, "lineId": "w2", "product": "40mm_prestige", "sectionSeries": "40mm_prestige",
         "system": "sliding", "trackCount": 3, "mesh": True, "meshShutters": 1},
        {**base, **fixed, "lineId": "w3", "qty": 16, "locationName": location.strip()},
        {**base, **fixed, "lineId": "w4", "casementPanels": [{"role": "fix"}, {"role": "openable"}],
         "description": "Start of installation note. " * 180 + "End of window note"},
    ]
    original = empty_project(name="Layout regression project", customer="Élodie ग्राहक")
    original.update({
        "quotationId": "AK-26/TEST/A1",
        "customerAddress": "Saved billing address",
        "description": "**Project description**\n" + "Long cover paragraph. " * 105,
        "terms": "**Payment terms**\n" + "Long terms paragraph. " * 110,
        "lines": lines,
    })
    saved = save_project(original)
    calculated = calculate_project(saved, optimize=False, include_preview=False)
    resolved = calculated["lines"]
    assert [window_category(item) for item in resolved] == [
        "Sliding Windows", "Sliding Windows", "Fixed Glazing", "Mixed Configurations",
    ]
    selected = selected_profile_rows(resolved[0], fixed=False)
    assert any("vertical tracks" in role and "Top and bottom tracks" in role and complete for role, _, complete in selected)
    assert any(role == "Slim interlock" and complete for role, _, complete in selected)
    assert any(role == "Reinforcement interlock" and complete for role, _, complete in selected)
    assert any("Mesh" in role for role, _, _ in selected_profile_rows(resolved[1], fixed=False))
    assert any(role == "Openable sash" for role, _, _ in selected_profile_rows(resolved[3], fixed=False))
    response = _pdf_response(saved["projectId"], "customer", overlay={
        "customer": "Other customer", "customerAddress": "Other customer address",
        "quotationId": "WRONG/REF", "persist": True,
    })
    assert unquote(response.headers["Content-Disposition"].split("UTF-8''")[1]) == (
        "Élodie ग्राहक - AK-26-TEST-A1.pdf"
    )
    assert int(response.headers["X-Quote-Profile-Warnings"]) > 0
    text = check_pages(response.body)
    for phrase in (
        "ÉLODIE", "Saved billing address", "AK-26/TEST/A1", "PLAN", "sq ft per unit",
        "sq ft total", "Rate / sq ft", "1,250.1234", "Sliding Windows", "Fixed Glazing",
        "Mixed Configurations", "W4 (continued)", "End of window note",
        "Scan to view, accept or reject quote", "Customer Signature / Date",
        "Sliding panel frame", "Center meeting profile", "Reinforced center profile",
        "Project description", "Payment terms", "Fixed Panel Profile",
    ):
        assert phrase in text, phrase
    for internal in ("PROFILE CHECK", "Dimensions unavailable", "Glass reducer", "Mullion connectors", "Gasket —"):
        assert internal not in text, internal
    assert "Other customer" not in text and "WRONG/REF" not in text
    assert " ".join(text.split()).count("FF Staircase Window Casement Type") == 8
    from WEOS.factory.project_store import load_project

    reopened = load_project(saved["projectId"])
    assert reopened["customer"] == original["customer"]
    assert reopened["quotationId"] == original["quotationId"]
    for key in ("beforeGst", "gstAmount", "grandTotal"):
        value = calculated["commercialBreakdown"][key]
        from WEOS.factory.customer_pdf_specs import indian_number_groups

        assert indian_number_groups(f"{value:,.2f}") in text, key
    compact_lines = [
        {**resolved[3], "description": "Exterior-grade powder coating.", "serialIndex": i,
         "casementPanels": [{"role": "fix"}, {"role": "openable"}],
         "pdfHardwareSelections": {"hardwareType": "Multipoint locking", "hardwareBrand": "CMECH / ETTE",
                                   "handleFinish": "Matt black"}}
        for i in range(2)
    ]
    compact = render_marqt_pdf({}, {"quotationId": "COMPACT/01", "lines": compact_lines})
    check_pages(compact)
    with pymupdf.open(stream=compact, filetype="pdf") as pdf:
        assert len(pdf) == 3, len(pdf)
        items = pdf[1].get_text()
        assert "W1" in items and "W2" in items
        assert "Multipoint locking" in items and "CMECH / ETTE" in items and "Matt black" in items
        assert "gaskets" in items
        spans = [span for block in pdf[1].get_text("dict")["blocks"]
                 for row in block.get("lines", []) for span in row["spans"]]
        for label in ("SIZE:", "AREA:", "Hardware:"):
            assert any(span["text"].strip() == label and span["flags"] & 16 for span in spans), label
        if os.environ.get("WEOS_SAMPLE_PDF"):
            Path(os.environ["WEOS_SAMPLE_PDF"]).with_name("weos-compact.pdf").write_bytes(compact)
    minimal = render_marqt_pdf({}, {"customer": "Sample", "lines": []})
    assert "Terms & Conditions" in check_pages(minimal)
    if os.environ.get("WEOS_SAMPLE_PDF"):
        Path(os.environ["WEOS_SAMPLE_PDF"]).write_bytes(response.body)
    print("OK customer PDF layout, identity, profiles, commercial values and pagination")


if __name__ == "__main__":
    main()
