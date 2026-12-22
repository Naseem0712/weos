from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from WEOS.factory.quote_bulk_markup import quote_bulk_markup
from WEOS.test_c50_live_cost import quote

class BulkMarkupTests(TestCase):
    def test_real_c50_cost_not_old_selling_rate(self):
        payload, direct = quote([{'role':'fix'}, {'role':'door'}], qty=2)
        p = {**payload, 'lineId':'x', 'sellingRate':99999, 'quoteMarkupPct':25}
        original = deepcopy(p)
        result = quote_bulk_markup([p], 65)
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['items'][0]['cost'], direct['cost']['total'])
        self.assertEqual(p, original)
        self.assertEqual(result['items'][0]['lineId'], 'x')

    def test_all_or_none_and_cancelled(self):
        rows=[{'lineId':'a'}, {'lineId':'b'}, {'lineId':'c','cancelled':True}]
        with patch('WEOS.factory.quote_bulk_markup._plan_line', side_effect=[{'cost':1000}, ValueError('rate missing')]) as engine:
            result=quote_bulk_markup(rows, 65)
            self.assertFalse(result['ok'])
            self.assertEqual(result['items'], [])
            self.assertEqual(engine.call_count,2)
        with patch('WEOS.factory.quote_bulk_markup._plan_line', side_effect=[{'cost':1000}, {'cost':2000}]):
            result=quote_bulk_markup(rows, 65)
            self.assertEqual([r['lineId'] for r in result['items']], ['a','b'])

    def test_markup_validation(self):
        for value in [-1,float('nan'),float('inf'),10001]:
            with self.assertRaises(ValueError): quote_bulk_markup([],value)

    def test_api_lock_and_tenant_check(self):
        from WEOS.api.server import QuoteBulkMarkupBody, api_quote_bulk_markup
        from fastapi import HTTPException
        data=QuoteBulkMarkupBody(markup=65, lines=[{'lineId':'a'}], projectId='owned')
        with patch('WEOS.factory.company_workspace.require_company_gst',return_value='GST'), patch('WEOS.api.server._require_owned_project',return_value=('GST',{'status':'approved'})):
            with self.assertRaises(HTTPException) as e: api_quote_bulk_markup(data,None)
            self.assertEqual(e.exception.status_code,409)
        with patch('WEOS.factory.company_workspace.require_company_gst',return_value='GST'), patch('WEOS.api.server._require_owned_project',side_effect=HTTPException(404,'Project not found')):
            with self.assertRaises(HTTPException) as e: api_quote_bulk_markup(data,None)
            self.assertEqual(e.exception.status_code,404)
        with patch('WEOS.factory.company_workspace.require_company_gst',return_value='GST'), patch('WEOS.api.server._require_owned_project',return_value=('GST',{'status':'draft'})), patch('WEOS.factory.quote_bulk_markup.quote_bulk_markup',return_value={'ok':True}):
            self.assertTrue(api_quote_bulk_markup(data,None)['ok'])

    def test_specialty_calculators_use_real_commercial_costs(self):
        gate=dict(bayType='fixed_louvers',widthMm=477,heightMm=477,louverOrientation='vertical',
            louverSpacingMode='pattern_fit',frameSectionId='ms_shs_75x75_3_0',
            louverSectionId='ms_shs_25x25_2_0',louverGapMm=25,msRatePerKg=150,alRatePerBar=850)
        shower={'partitionConfig':'1+1','widthMm':1200,'heightMm':2000,'qty':2,
                'glassThicknessMm':8,'glassId':'partition_fluted_clear','partitionDesign':{},
                'partitionSetup':{'markupPercent':50}}
        rail=dict(shape='straight',lengthMm=2612,heightMm=1100,panels=2,panelSizesMm=[1100,1500],
                  wallStart=False,wallEnd=False,handrail=False,blocksPerGlass=2,supportSystem='blocks',saleUnit='rft')
        vent=dict(widthMm=900,heightMm=1000,qty=2,saleUnit='sqft',rates=dict(
            glassPerSqft=300,outerPerRft=100,sashPerRft=100,mullionPerRft=100,handlePerPc=250,
            hingePerPc=100,louverPerSqft=200,fanOpeningPerPc=100))
        rows=[
          dict(product='gates_privacy',width=477,height=477,qty=2,options={'gate':gate}),
          dict(product='shower_partition',width=1200,height=2000,qty=2,options={'shower':shower}),
          dict(product='railings_stub',width=2612,height=1100,qty=2,options={'railing':rail},saleUnit='rft'),
          dict(product='bathroom_ventilator',width=900,height=1000,qty=2,options={'ventilator':vent}),
        ]
        result=quote_bulk_markup(rows,65)
        self.assertTrue(result['ok'],result)
        for item in result['items']:
            # Railing rounds per linear unit; the other calculators round money.
            self.assertAlmostEqual(item['cost']*1.65,item['amount'],delta=10)
        rows[3]['options']['ventilator']['rates']['glassPerSqft']=0
        failed=quote_bulk_markup(rows,65)
        self.assertFalse(failed['ok'])
        self.assertEqual(failed['items'],[])
