"""Exercise the actual fabrication quote and PDF routes for a sample skylight."""
import re
import unittest
from io import BytesIO
from pypdf import PdfReader
from WEOS.api.server import api_gate_quote, api_gate_drawing_pdf
from WEOS.factory.marqt_pdf import _gate_customer_pdf_rows

CFG = dict(bayType='iron_skylight', widthMm=3048, heightMm=3048, qty=2, grillOrientation='vertical',
           louverSpacingMode='cross_grid', frameSectionId='ms_shs_75x75_3_0', grillSectionId='ms_shs_50x50_2_0',
           crossSectionId='ms_shs_50x50_2_0', bladeCount=1, crossBladeCount=1, msRatePerKg=150,
           markupPercent=25, saleUnit='kg', fabricationPreview=True,
           skylight=dict(glassType='11.52L',glassBrand='Saint-Gobain',glassRatePerSft=340,grooveMm=6,
                         overhangMm=dict(left=100,top=0,right=250,bottom=375),fixing='pressure_plate',
                         panels=[dict(row=1,col=1,kind='access',hardwareLabel='Hinges + latch',hardwareCost=750)]))

class SkylightReleaseTest(unittest.TestCase):
    def test_quote_and_drawing(self):
        r=api_gate_quote(CFG)
        q,k=r['quote'],r['quote']['skylight']
        self.assertAlmostEqual(k['glassAreaSft'], (3398-6)*(3423-6)/(304.8**2), places=5)
        self.assertEqual(k['pressurePlate']['pressurePlateRft'],20)
        self.assertEqual(k['pressurePlate']['epdmRmt'],12.192)
        self.assertEqual(len(k['panes']),4)
        self.assertEqual(k['panes'][0]['kind'],'access')
        self.assertTrue(k['panes'][0]['glassSizeProvisional'])
        self.assertAlmostEqual(q['cost']['total'],sum(q['cost']['breakdown'].values()),places=2)
        self.assertEqual(q['cost']['breakdown']['skylight_pressure_plate'], 7200)
        self.assertAlmostEqual(q['commercial']['costTotal']*1.25,q['commercial']['sellingAmount'], delta=.011)
        self.assertGreater(q['commercial']['unitWeightKg'],q['weight']['unitKg'])
        self.assertEqual(set(re.findall('data-glass-overhang-side="(.*?)"',r['svg'])),{'left','right','bottom'})
        self.assertNotIn('fabricationSvg',r)
        specs=dict(_gate_customer_pdf_rows(q,{},CFG))
        for label in ('Left 100 mm','Right 250 mm','Bottom 375 mm'):
            self.assertIn(label,specs['GLASS OVERHANG'])
        self.assertIn('Saint-Gobain',specs['GLASS'])
        self.assertIn('confirm sash deduction',specs['R1C1 ACCESS'])
        p=api_gate_drawing_pdf(CFG)
        text=' '.join(' '.join((p.extract_text() or '').split()) for p in PdfReader(BytesIO(p.body)).pages)
        for snippet in ('Pergola / Skylight','Left 100 mm','Right 250 mm','Bottom 375 mm','R1C1 ACCESS','Hinges + latch','Saint-Gobain'):
            self.assertIn(snippet,text)

    def test_blank_rate_does_not_publish_a_fake_cost(self):
        q=api_gate_quote({**CFG,'sellingRate':500,'skylight':{**CFG['skylight'],'glassRatePerSft':None}})['quote']
        self.assertIsNone(q['commercial']['sellingAmount'])
        self.assertFalse(q['cost']['factoryReady'])
        self.assertIn('supplier rate',' '.join(q['commercial']['errors']))

    def test_standard_gate_not_a_skylight(self):
        q=api_gate_quote({k:v for k,v in {**CFG,'bayType':'fixed_grill'}.items() if k!='skylight'})['quote']
        self.assertNotIn('skylight',q)
        self.assertNotIn('glassKg',q['weight'])


    def test_rotate_rectangular_sections_and_dimension_a_three_by_three_plan(self):
        rect = 'ms_rhs_50x25_1_6'
        cfg = {**CFG, 'widthMm':4075, 'heightMm':3022, 'frameSectionId':rect,
               'grillSectionId':rect, 'crossSectionId':rect, 'bladeCount':2, 'crossBladeCount':2,
               'skylight':{**CFG['skylight'],'overhangMm':dict(left=100,top=100,right=100),
                           'panels':[], 'sectionOrientation':dict(frame='turned',main='turned')}}
        r=api_gate_quote(cfg)
        q,k=r['quote'],r['quote']['skylight']
        self.assertEqual((k['frameSection']['faceMm'],k['frameSection']['depthMm']),(25,50))
        self.assertEqual(k['panelCount'],9)
        for p in k['panes']:
            self.assertAlmostEqual(p['openingWidthMm'], (4075-2*25-2*25)/3, places=5)
            self.assertAlmostEqual(p['openingHeightMm'], (3022-2*25-2*50)/3, places=5)
        self.assertAlmostEqual(k['panes'][0]['widthMm'], 1459.5)
        self.assertIn('1460 × 1104 mm',r['svg'])
        self.assertEqual(set(re.findall('data-clear-grid="(.*?)"',r['svg'])),
                         {'column-1','column-2','column-3','row-1','row-2','row-3'})
        self.assertEqual(set(re.findall('data-glass-overhang-side="(.*?)"',r['svg'])),{'left','right','top'})
        specs=dict(_gate_customer_pdf_rows(q,{},cfg))
        self.assertIn('25 face × 50 depth mm',specs['VERTICAL GRID SECTIONS'])
        self.assertIn('50 face × 25 depth mm',specs['HORIZONTAL GRID SECTIONS'])
        p=api_gate_drawing_pdf(cfg)
        pdf_text=' '.join(' '.join((page.extract_text() or '').split()) for page in PdfReader(BytesIO(p.body)).pages)
        self.assertIn('clear grid 1325 × 957 mm',pdf_text)
        self.assertIn('1460 × 1104 mm',pdf_text)

    def test_manual_horizontal_divider_measured_from_top(self):
        cfg = {**CFG,'louverSpacingMode':'custom_members','customMembers':[
            dict(sectionId='ms_rhs_50x25_1_6',axis='horizontal',offsetMm=350,startMm=0,endMm=2898,sectionOrientation='turned')
        ]}
        k=api_gate_quote(cfg)['quote']['skylight']
        self.assertEqual(k['clearRowSpansMm'],[(75,425),(450,2973)])
        self.assertEqual(k['panes'][0]['openingHeightMm'],350)
        self.assertEqual(k['panes'][0]['heightMm'],434.5)
