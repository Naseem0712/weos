"""Anonymous native marketing previews: run against isolated source checkout, never production workspace."""
from xml.etree import ElementTree
from fastapi import FastAPI
from fastapi.testclient import TestClient
from WEOS.api import marketing_demo as m

PATH='/api/public/v1/marketing-preview'
ALLOWED={'product','size_mm','qty','area_sqft','status','note','reason','layout','glass','finish','scope','panel_counts','svg','materials','currency','unit_before_gst','total_before_gst','budget_min_before_gst','budget_max_before_gst','budget_basis','budget_measure','budget_quantity','design','width_mm','height_mm','series','billable_sqft','nominal_leaf_count','nominal_leaf_width_mm','material','layout_requested','billable_width_mm','billable_height_mm','glass_allowance_sqft','leaf_count','geometry_status','price_basis','selected_dimensions','clear_bays','fabrication_note'}
PRICED=(set(m.PRODUCTS)-{'aluminium_louver','iron_grill'})|{'glass_partition'}
RANGES={'railing','staircase','aluminium_louver','iron_grill','pergola'}
DIMENSIONS={'railing':(2600,1100),'staircase':(1800,1080),'ventilator':(600,450),'cladding':(2000,1500),'pergola':(3000,2400),'skylight':(3000,2400),'telescopic':(3000,2100)}

from test_public_reference_pricing import public_gate_tariffs

def test_all_native_product_previews(public_gate_tariffs):
    app=FastAPI();app.include_router(m.router);c=TestClient(app)
    for k in sorted(set(m.PRODUCTS)|m.EXTRAS):
        w,h=DIMENSIONS.get(k,(1800,2100));resp=c.post(PATH,json=dict(product=k,width_mm=w,height_mm=h));out=resp.json()
        assert resp.status_code==200 and out.keys()<=ALLOWED,(k,out.keys())
        if k=='folding':
            assert out['status']=='indicative' and out['geometry_status']=='HOLD' and 'svg' not in out and out['leaf_count']>=2
        else:
            assert 'svg' in out and out['svg'],(k,out)
            assert ElementTree.fromstring(out['svg']).tag.endswith('svg')
            assert bool(out.get('materials'))
        assert ('total_before_gst' in out)==(k in PRICED)
        assert out['status']==('indicative' if k in PRICED else 'indicative_range' if k in RANGES else 'HOLD')
        if k in RANGES: assert 0 < out['budget_min_before_gst'] <= out['budget_max_before_gst'] and 'category-level budget' in out['budget_basis']
        assert all(x not in str(out).lower() for x in ('purchase_rate','totalcost','markuppercent','customer_id','customername','sellingcost','aluminiumcost','hardwarecost'))
        print(k,out['status'],len(out.get('svg') or ''))

def test_strict_inputs_and_hold():
    app=FastAPI();app.include_router(m.router);c=TestClient(app)
    for bad in (dict(product='private'),dict(width_mm=0),dict(width_mm=7000),dict(qty=21),dict(qty=1.5),dict(customer_id='x'),dict(width_mm='1000'),dict(layout='x'*25),dict(finish='x'*25)):
        body=dict(product='c40',width_mm=1500,height_mm=1500)|bad
        assert c.post(PATH,json=body).status_code==422,body
    assert c.post(PATH,json={'product':'c40','width_mm':1500,'height_mm':1500,'layout':'wrong'}).json()['status']=='HOLD'

def test_svg_attacks():
    samples=('<svg><script>alert(1)</script></svg>','<svg><a href="https://bad.example"/></svg>','<svg><rect onclick="x"/></svg>','<svg><text>Purchase rate 42</text></svg>','<svg><metadata>private</metadata></svg>','<svg><image href="https://bad.example"/></svg>', '<svg><style>@import "https://bad.example"</style></svg>','<svg><rect style="fill:url(https://bad.example)"/></svg>','<svg><rect data-CostTotal="99"/></svg>','<svg><rect style="background:javascript:foo"/></svg>','<svg><animate attributeName="href" to="https://bad.example"/></svg>','<svg><rect style="fill:url(data:abc)"/></svg>')
    for svg in samples: assert m._image(svg) is None,svg

if __name__=='__main__':
    test_all_native_product_previews();test_strict_inputs_and_hold();test_svg_attacks();print('PASS 21 native products, 9 strict input fixtures, 1 unsupported layout, 12 SVG attack fixtures')

def test_c40_specific_diagnostics():
    from WEOS.api.public_mcp import Request, compute, selection_hold
    from WEOS.factory.public_tool_usage import result_reason
    for field, bad, reason in (("layout","3-2-1","unsupported_layout"),("glass","dgu_10_8_10","unsupported_glass"),("finish","brush_gold","unsupported_finish")):
        body=dict(product="c40",width_mm=1200,height_mm=1500)|{field:bad}
        with __import__('pytest').raises(ValueError) as e: compute(Request(**body))
        r=selection_hold("c40",e.value)
        assert result_reason(r)==reason
        app=FastAPI();app.include_router(m.router)
        assert TestClient(app).post(PATH,json=body).json()["reason"]==reason
    assert result_reason(selection_hold("c40",ValueError("The selected Euro handing could not be produced.")))=="native_handing_mismatch"
    assert "PRIVATE RATE" not in str(selection_hold("c40",ValueError("PRIVATE RATE 123")))
