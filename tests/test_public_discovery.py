"""Offline public discovery regression. Run in isolated source, not live production."""
import asyncio
from unittest.mock import patch
from urllib.parse import urlsplit, parse_qs
from WEOS.api import public_mcp as p
from WEOS.api.marketing_demo import build, Demo
from WEOS.api.public_discovery import DETAILS

GATE_TEST_RATES={"WM_LOUVER_GATE_PER_KG":"180","WM_LOUVER_HEAVY_HINGE_PER_LEAF":"2000","WM_LOUVER_HEAVY_4X4_WHEEL_SET":"3500","WM_CNC_HEAVY_2X2_WHEEL_SET":"900","WM_LOUVER_TOP_TRACK_PER_RFT":"200","WM_LOUVER_TOP_WHEEL_PER_PIECE":"1450","WM_LOUVER_TOWER_BOLT_PER_PIECE":"1500","WM_CNC_POWDER_PER_KG":"35","WM_CNC_HINGE_SET_PER_LEAF":"1500","WM_CNC_WHEEL_SET":"2500","WM_CNC_CHANNEL_PER_KG":"220","WM_CNC_RAIL_PER_KG":"320"}

def query(url):
    part=urlsplit(url)
    assert part.scheme=='https' and part.netloc=='weos.allukraft.com' and part.query in ('','source=weos_mcp')
    return {k:v[0] for k,v in parse_qs(part.fragment).items()}

def test_discovery_all_products_and_no_guessing():
    rows=p.get_products()['products'];assert {x['product'] for x in rows}==set(DETAILS)==set(p.PRODUCTS)
    for row in rows:
        options=p.get_configurations(row['product']);assert options['name'] and options['description'] and options['product_url'].startswith('https://weos.allukraft.com/software/')
        assert set(options['required_inputs_for_confirmed_estimate'])>= {'width_mm','height_mm','qty'}
        assert options['clarification_questions'] and options['estimate_guidance']
    with patch.object(p,'compute') as mocked:
        x=asyncio.run(p._evaluate(p.Request(product='s25',width_mm=1800,height_mm=1500,request_mode='confirmed')))
        assert x['status']=='HOLD' and x['reason']=='clarification_required' and set(x['missing_inputs'])=={'qty','layout','glass','finish'}
        assert 'total_before_gst' not in x and 'design_preview_url' not in x
        mocked.assert_not_called()
    x=asyncio.run(p._evaluate(p.Request(product='s25',width_mm=1800,height_mm=1500)))
    assert x['status']=='indicative' and x['estimate_mode']=='illustrative_default_scenario' and set(x['assumptions'])=={'qty','layout','glass','finish'}
    assert query(x['design_preview_url'])['preview']=='1'
    from WEOS.factory.public_tool_usage import SCOPE
    token=SCOPE.set(('mcp','calculate_estimate'))
    try:
        marked=asyncio.run(p._evaluate(p.Request(product='s25',width_mm=1800,height_mm=1500)))
        assert urlsplit(marked['design_preview_url']).query=='source=weos_mcp'
        assert urlsplit(marked['request_quotation_url']).query=='source=weos_mcp'
        assert urlsplit(marked['product_url']).query=='source=weos_mcp'
    finally:SCOPE.reset(token)
    assert not urlsplit(x['design_preview_url']).query
    bad=asyncio.run(p._evaluate(p.Request(product='s25',width_mm=1800,height_mm=1500,qty=1,layout='private@example.com',glass='6mm_toughened',finish='private@example.com',request_mode='confirmed')))
    assert bad['status']=='HOLD' and 'private@example.com' not in str(bad) and 'design_preview_url' not in bad

def test_native_exact_link_and_category_scope():
    cases=[('s25','2-2-0','6mm_toughened','white'),('iron_grill','fixed',None,None),('aluminium_louver','fixed',None,None),('glass_partition','1+1','8mm_toughened','matt_black'),('iron_gate','sliding:v:uniform',None,'matt_black')]
    with patch.dict('os.environ',GATE_TEST_RATES):
        for product,layout,glass,finish in cases:
            request=p.Request(product=product,width_mm=1800,height_mm=1500,qty=2,layout=layout,glass=glass,finish=finish,request_mode='confirmed')
            r=asyncio.run(p._evaluate(request));assert r['status'] in ('indicative','indicative_range'),r
            q=query(r['design_preview_url']);assert q['product']==product and q['layout']==layout and float(q['width_mm'])==1800 and float(q['height_mm'])==1500 and int(q['qty'])==2
            if glass:assert q['glass']==glass
            if finish:assert q['finish']==finish
            # Website validates fixed reference choices, and omits only unavailable extra fields from native payload.
            args=dict(product=product,width_mm=1800,height_mm=1500,qty=2)
            if product not in {'iron_grill','aluminium_louver','glass_partition'}:args|=dict(layout=layout,glass=glass,finish=finish)
            native=build(Demo(**args));assert native['svg'] and native['size_mm']==[1800,1500],product
            if product in {'iron_grill','aluminium_louver'}:
                assert r['status']==native['status']=='indicative_range' and 'total_before_gst' not in r
                assert 'category' in r['budget_basis'].lower()
            else:assert native['total_before_gst']==r['total_before_gst'],product
            for intent,key in [('quote','request_quotation_url'),('measurement','request_site_measurement_url')]:
                f=query(r[key]);assert f['intent']==intent and f['product']==product
                assert set(f)<={'intent','product','width_mm','height_mm','qty','layout','glass','finish'}
            print(product,r['status'],r.get('total_before_gst'),len(native['svg']))

if __name__=='__main__':
    test_discovery_all_products_and_no_guessing();test_native_exact_link_and_category_scope();print('PASS 14 discovery options, confirmed HOLD (no compute), labelled legacy assumptions, invalid private text exclusion, 5 exact native links and consent routes')
