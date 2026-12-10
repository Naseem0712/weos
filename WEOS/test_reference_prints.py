"""Reference layouts reach quote and workshop exports without inventing costs."""
import unittest
from unittest.mock import patch

import fitz

from WEOS.factory.gate_engine import gate_customer_spec_rows
from WEOS.factory.materials_list import build_quote_materials_list
from WEOS.factory.pdf_engine import build_factory_pdf_bytes
from WEOS.factory.marqt_pdf import render_marqt_pdf
from WEOS.factory.workshop_export import render_workshop_export
from WEOS.test_pergola_engine import CAT, spec


def pdf_text(data):
    with fitz.open(stream=data, filetype="pdf") as doc:
        return " ".join(" ".join(page.get_text().split()) for page in doc)


class ReferencePrintTest(unittest.TestCase):
    def test_measured_bifold_leaf_dimensions_in_specs(self):
        q = {"bayType":"folding_door","widthMm":3657.6,"heightMm":2438.4,
             "leaves":[{"outerWidthMm":870.6,"outerHeightMm":2423.4} for _ in range(4)]}
        rows = dict(gate_customer_spec_rows(q))
        self.assertEqual(4, rows["PANELS"].count("871 × 2423 mm"))
        self.assertIn("P4:", rows["PANELS"])

    def test_pergola_centre_spans_and_allowances_in_outputs(self):
        line = dict(spec("open"), sellingRate=100, saleUnit="sqft", qty=2)
        line["options"]["pergola"].update(
            posts={"xCount":2,"zCount":3,"centerSpanWidthMm":2600,"centerSpanDepthMm":2000},
            floor={"enabled":True,"scope":"post_frame","spec":"Stone pavers","ratePerSqft":32},
            fixings={"enabled":True,"baseSpec":"Base plate","basesPerPost":1,"baseRate":100,
                     "anchorSpec":"Specified anchor","anchorsPerBase":4,"anchorRate":20})
        payload={"quotationId":"SYNTHETIC-REF","customer":"Test","lines":[line]}
        with patch("WEOS.factory.pergola_engine.list_structural_sections", return_value=list(CAT.values())):
            buyer = pdf_text(render_marqt_pdf({},payload))
            factory = pdf_text(build_factory_pdf_bytes(payload))
            workshop = render_workshop_export(build_quote_materials_list([line],customer="Test"))
        for phrase in ("POST CENTRES","2600 × 2000 mm","Overall post centres","FLOOR ALLOWANCE","FIXING ALLOWANCE"):
            self.assertIn(phrase,buyer)
        for phrase in ("Post centre spans: 2600 x 2000 mm","Floor allowance","Base plate","Specified anchor"):
            self.assertIn(phrase,factory)
        for phrase in ("Floor allowances (area only)","Stone pavers","Base plate","Specified anchor"):
            self.assertIn(phrase,workshop)
