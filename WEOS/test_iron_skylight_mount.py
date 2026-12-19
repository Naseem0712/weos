"""Frame support is separate from glass fixing and changes pricing only if entered."""
from io import BytesIO
import re
import unittest

from pypdf import PdfReader
from WEOS.test_iron_skylight_release import CFG
from WEOS.api.server import api_gate_quote, api_gate_drawing_pdf
from WEOS.factory.iron_skylight_view import roof_sketch, skylight_mount_quote_row


class SkylightWallMountTest(unittest.TestCase):
    def _cfg(self, **options):
        return {**CFG, 'skylight': {**CFG['skylight'], **options}}

    def test_mixed_support_preview_is_separate_from_glazing_and_has_clean_quote_svg(self):
        c = self._cfg(wallSupport={'left':'below','top':'side','right':'below'},wallMountCost=1200)
        r=api_gate_quote(c)
        q,svg=r['quote'],r['svg']
        original=api_gate_quote(CFG)['quote']
        k=q['skylight']
        self.assertEqual(k['wallSupport'],{'top':'side','right':'below','bottom':'none','left':'below'})
        self.assertEqual(k['msBrand'],'APL Apollo / Tata')
        self.assertEqual(k['wallBracketMm'],75)
        self.assertEqual(q['cost']['breakdown']['skylight_wall_mount'],2400)
        self.assertAlmostEqual(q['commercial']['costTotal']-original['commercial']['costTotal'],2400,places=2)
        self.assertEqual(k['panes'],original['skylight']['panes'])
        self.assertEqual(k['pressurePlate'],original['skylight']['pressurePlate'])
        self.assertEqual(set(re.findall('data-wall-support-side="(.*?)"',svg)),{'top','left','right'})
        self.assertEqual(set(re.findall('data-wall-section="(.*?)"',svg)),{'below','side'})
        self.assertEqual(svg.count('data-skylight-bracket='),1)
        self.assertEqual(svg.count('data-skylight-anchor='),1)
        self.assertIn('75 × 75 mm L-bracket',svg)
        self.assertIn('Frame nut &amp; bolt',svg)
        self.assertIn('Wall anchor head',svg)
        clean=roof_sketch(q,customer_quote=True)
        self.assertNotIn('provisional access glass:',clean)
        self.assertNotIn('Pane labels = glass sizes',clean)
        self.assertNotIn('data-glass-overhang-side=',clean)
        self.assertIn('75 × 75 mm L-bracket',clean)
        self.assertIn('allowance included',skylight_mount_quote_row(q)[1])

    def test_only_selected_details_and_optional_allowance(self):
        c={**self._cfg(wallSupport={'right':'side'}),'msBrand':'Tata Structura'}
        r=api_gate_quote(c)
        q=r['quote']
        self.assertEqual(q['skylight']['msBrand'],'Tata Structura')
        self.assertIn('data-wall-section="side"',r['svg'])
        self.assertNotIn('75 × 75 mm L-bracket',r['svg'])
        self.assertNotIn('skylight_wall_mount',q['cost']['breakdown'])
        self.assertIn('not priced',skylight_mount_quote_row(q)[1])
        self.assertNotIn('skylight_wall_mount', api_gate_quote(self._cfg(wallMountCost=123))['quote']['cost']['breakdown'])
        self.assertNotIn('data-wall-section=', api_gate_quote(CFG)['svg'])

    def test_standalone_pdf_contains_wall_sections_and_glass_schedule(self):
        p=api_gate_drawing_pdf(self._cfg(wallSupport={'left':'below','right':'side'}))
        reader=PdfReader(BytesIO(p.body))
        txt=' '.join(' '.join((page.extract_text() or '').split()) for page in reader.pages)
        for s in ('Wall below frame','Wall beside frame','Frame nut & bolt','Wall anchor head','Bracket concealed',
                  'APL Apollo / Tata','R1C1 ACCESS','Confirm wall, anchor type'):
            self.assertIn(s,txt)

    def test_design_weight_uses_entered_bracket_count_and_silicone_run(self):
        r=api_gate_quote(self._cfg(wallSupport={'left':'below','right':'side'},
                                  wallBracketQty=6,siliconeLengthRft=30,extraWeightKg=2.5))
        q=r['quote']
        w=q['skylight']['designWeight']
        self.assertEqual((w['siliconeKg'],w['bracketKg'],w['extraKg']),(.6,4.2,2.5))
        self.assertAlmostEqual(w['unitKg'],w['metalKg']+w['glassKg']+.6+4.2+2.5,places=4)
        self.assertIn('Estimated design weight:',r['svg'])
        c=self._cfg(fixing='adhesive',fixingExtraCost=0,wallSupport={'left':'below'})
        w=api_gate_quote(c)['quote']['skylight']['designWeight']
        self.assertEqual((w['siliconeLengthRft'],w['siliconeKg']),(20,.4))
        self.assertIsNone(w['bracketQty'])
        self.assertFalse(w['complete'])
        self.assertEqual(api_gate_quote(self._cfg(wallBracketQty=9))['quote']['skylight']['designWeight']['bracketKg'],0)

    def test_customer_quote_keeps_sale_units_and_omits_glass_cut_dimensions(self):
        from WEOS.factory.marqt_pdf import render_marqt_pdf
        from WEOS.factory.project_engine import calculate_line
        for unit,rate,total in [('sqft',750,150000),('opening',67500,135000)]:
            with self.subTest(unit=unit):
                cfg={**self._cfg(wallSupport={'left':'below'}),'msBrand':'Tata Structura','saleUnit':unit,'sellingRate':rate}
                line=calculate_line({'product':'gates_privacy','productType':'iron_fabrication','width':3048,
                                     'height':3048,'qty':2,'saleUnit':unit,'sellingRate':rate,'options':{'gate':cfg}})
                self.assertEqual(line['commercialTotal'],total)
                self.assertEqual(line['sellingRate'],rate)
                pdf=PdfReader(BytesIO(render_marqt_pdf({}, {'customer':'Synthetic test','lines':[line]})))
                tx=' '.join(' '.join((page.extract_text() or '').split()) for page in pdf.pages)
                for label in ('GLASS AREA:', 'Tata Structura', 'FRAME FIXING:', 'COATING INCLUDED:'):
                    self.assertIn(label,tx)
                for label in ('GLASS OVERHANG:', 'GLASS ENVELOPE:', 'R1C1 ACCESS:', 'Unpriced'):
                    self.assertNotIn(label,tx)
