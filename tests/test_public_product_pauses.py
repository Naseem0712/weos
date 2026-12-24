from fastapi.testclient import TestClient
from fastapi import FastAPI
from WEOS.api.marketing_demo import router,build,Demo
from WEOS.api.public_mcp import compute,Request,get_products
from WEOS.api.public_discovery import DETAILS
import pytest

def test_hidden_public_and_new_products():
    rows=get_products()['products'];ids={x['product'] for x in rows}
    assert next(x for x in rows if x['product']=='ventilator')['family']=='casement'
    assert ids==set(DETAILS) and {'ventilator','folding','skylight'}<=ids
    assert 'cladding' not in ids and 'upvc' not in ids
    app=FastAPI();app.include_router(router)
    client=TestClient(app)
    assert client.post('/api/public/v1/marketing-preview',json=dict(product='cladding',width_mm=1000,height_mm=1000)).status_code==422
    r=compute(Request(product='ventilator',width_mm=600,height_mm=450,qty=2,layout='fixed',glass='5mm_clear_toughened'))
    w=build(Demo(product='ventilator',width_mm=600,height_mm=450,qty=2,layout='fixed',glass='5mm_clear_toughened'))
    assert r['billable_sqft']==w['billable_sqft']==8
    assert r['area_sqft']==w['area_sqft'] and r['total_before_gst']==w['total_before_gst'] and w['svg']
    r=compute(Request(product='skylight',width_mm=2400,height_mm=2400))
    w=build(Demo(product='skylight',width_mm=2400,height_mm=2400))
    assert r['status']==w['status']=='indicative' and r['glass']==w['glass']=='lam_6_152_6' and w['svg']
    assert r['total_before_gst']==w['total_before_gst']
    assert 'purchaseRate' not in str(r) and 'costTotal' not in str(r)
    r=compute(Request(product='folding',width_mm=4000,height_mm=2100))
    w=build(Demo(product='folding',width_mm=4000,height_mm=2100))
    assert r['status']==w['status']=='indicative' and r['geometry_status']=='HOLD' and r['nominal_leaf_width_mm']<=1219.2
    assert 'svg' not in w and r['total_before_gst']==w['total_before_gst']
    with pytest.raises(ValueError,match='4 ft'):
        compute(Request(product='folding',width_mm=5000,height_mm=2100,layout='3+1'))
