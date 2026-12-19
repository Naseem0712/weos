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
        self.assertIn('data-glass-overhang-side=',clean)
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
        self.assertIn('Total product weight (est.):',r['svg'])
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

    def test_directed_slope_sections_and_quote_overhangs_without_repricing(self):
        c=self._cfg(roofSlope={'width':{'highSide':'right','fallMm':152},
                               'depth':{'highSide':'top','fallMm':76}},
                    designName='Workshop Rooftop',wallSupport={'top':'below'})
        r=api_gate_quote(c)
        q=r['quote']
        orig=api_gate_quote(self._cfg(wallSupport={'top':'below'}))['quote']
        k=q['skylight']
        self.assertEqual(k['slopeSections'],[
            {'axis':'width','ref':'S1','highSide':'right','lowSide':'left','runMm':3048.0,
             'fallMm':152.0,'slopedLengthMm':3051.787673,'percent':4.9869,'angleDeg':2.8549},
            {'axis':'depth','ref':'S2','highSide':'top','lowSide':'bottom','runMm':3048.0,
             'fallMm':76.0,'slopedLengthMm':3048.947359,'percent':2.4934,'angleDeg':1.4283},
        ])
        self.assertEqual(k['glassAreaSft'],orig['skylight']['glassAreaSft'])
        self.assertEqual(q['commercial']['sellingAmount'],orig['commercial']['sellingAmount'])
        s=roof_sketch(q,customer_quote=True)
        for k in ('data-slope-section="width"', 'data-slope-section="depth"', 'Section S1',
                  'Right high → Left low', 'Level run 3048 mm · Fall 152 mm',
                  'data-glass-overhang-side="left"', 'data-wall-support-side="top"'):
            self.assertIn(k,s)
        self.assertNotIn('provisional access glass:',s)
        self.assertIn('Workshop Rooftop',r['svg'])
        self.assertIn('Total product weight', s)
        self.assertIn('Glass only:',s)
        self.assertIn('Low: Left',s)
        self.assertIn('High: Right',s)
        self.assertNotIn('data-slope-section=',api_gate_quote(CFG)['svg'])

    def test_three_fixing_and_slope_sections_share_a_row_in_pdfs_only(self):
        cfg=self._cfg(wallSupport={'top':'below','left':'side','right':'side','bottom':'side'},
                      roofSlope={'depth':{'highSide':'bottom','fallMm':100}})
        r=api_gate_quote(cfg)
        def sections(svg):
            return re.findall(r'data-(?:wall|slope)-section="[^"]+" transform="translate\(([\d.]+) ([\d.]+)\)',svg)
        for print_svg in (roof_sketch(r['quote'],customer_quote=True),roof_sketch(r['quote'],pdf_layout=True)):
            cards=sections(print_svg)
            self.assertEqual(len(cards),3)
            self.assertEqual(len({y for _,y in cards}),1)
            self.assertEqual(sorted({float(x) for x,_ in cards}),[20.0,307.0,594.0])
        self.assertEqual(len({y for _,y in sections(r['svg'])}),2)
        self.assertIn('Glass only:',roof_sketch(r['quote'],customer_quote=True))

    def test_skylight_finish_defaults_to_black_without_changing_explicit_selection(self):
        q = api_gate_quote(CFG)['quote']
        self.assertEqual(q['coating']['finish'],'black_texture')
        self.assertEqual(q['coating']['label'],'Black Texture')
        q = api_gate_quote({**CFG,'finish':'wood_finish'})['quote']
        self.assertEqual(q['coating']['finish'],'wood_finish')
        q = api_gate_quote({**CFG,'finish':'none'})['quote']
        self.assertFalse(q['coating']['enabled'])
