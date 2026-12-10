"""Browser regression for V1 casement controls (run directly with Playwright/Chromium installed)."""
import os
import re
from pathlib import Path
from playwright.sync_api import sync_playwright
src=(Path(__file__).resolve().parent / 'website/index.html').read_text()
def get(name):
    return re.search(r'^function '+name+r'\([\s\S]*?^}',src,re.M)[0]
helpers=['casementPanelRole','casementHandleSide','casementBandWidthMm','casementBandHeightMm','equalCasementSizes','equalCasementWidths',
'equalCasementHeights','casementPanelSubdivision','setLocalCasementDivision','defaultCasementPanel','flattenCasementLayout','ensureCasementLayoutSkeleton','applyCasementHeightSplit','applyCasementVerticalSplit',
'fillMissingSizes','ensureCasementPanels','keepCasementToolPosition','renderCasementBandList','renderCasementPanelList','drawingHandleStyle','syncHandleDrawingChoices','resetHandleDrawingForProduct']
a=src.index('// Flexible window-config + Fold & Sliding controls');b=src.index('// Name inputs',a)
script='\n'.join(map(get,helpers))+src[a:b]
markup="""
<style>
body{margin:0} .cart-inspector{position:relative;width:450px;height:540px;overflow:auto;border:1px solid #444;}
.pad{height:640px} .tail{height:900px}
#casementPanelBox{overflow-anchor:none} [data-cp]{min-height:42px}
body.mobile .cart-inspector{height:auto;overflow:visible}
</style>
"""
markup+="""
<div class="cart-inspector"><div class="pad"></div>
<input id="lineW" value="1600"><input id="lineH" value="1200"><input id="lineSystem" value="casement" type="hidden">
<section id="casementPanelBox">
<input type="number" id="lineGlassShutters" min="1" value="1">
<select id="casementHSplit"><option>1</option><option>2</option><option>3</option><option>4</option></select>
<select id="casementVSplit"><option>1</option><option>2</option><option>3</option><option>4</option></select>
<select id="lineHandle"><option value="premium">Premium SKU</option></select>
<select id="lineHandleStyle"><option value="standard">Premium lever (default)</option><option value="touch">Touch</option><option value="mortice">Mortice</option></select>
<span id="casementVSplitHint"></span><div id="casementBandList"></div><div id="casementPanelList"></div>
</section><div class="tail"></div></div>
<script>
const $=id=>document.getElementById(id);
const state={}; let preview=0, prices=0;
const seriesSelectOptions=()=>'<option></option>';
const renderSlidingHandleList=()=>{};
const refreshPreview=()=>{preview++;setTimeout(()=>ensureCasementPanels({render:false}),25)};
const scheduleLivePrice=()=>{prices++;setTimeout(()=>ensureCasementPanels({render:false}),38)};
"""
markup+=script+'\nensureCasementPanels();</script>'
def main():
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=os.environ.get('WEOS_TEST_CHROMIUM'),args=['--no-sandbox'])
        page=browser.new_page(viewport={'width':1000,'height':800})
        errors=[];page.on('pageerror',lambda err: errors.append(str(err)))
        for mobile in (False,True):
            page.set_content(markup)
            if mobile:page.evaluate("document.body.classList.add('mobile');window.scrollTo(0,490)")
            else:page.eval_on_selector('.cart-inspector','e=>e.scrollTop=490')
            count=page.locator('#lineGlassShutters');count.focus()
            start=count.bounding_box()['y']
            for value in ('4','2','3','1'):
                before=page.evaluate('preview')
                count.fill(value)
                assert page.evaluate('preview')==before+1
                count.dispatch_event('change')
                page.wait_for_timeout(80)
                assert page.evaluate('preview')==before+1
                assert page.locator('#casementPanelList [data-cp]').count()==int(value)
                assert abs(count.bounding_box()['y']-start)<=1
                assert page.evaluate('document.activeElement.id')=='lineGlassShutters'
            page.select_option('#casementVSplit', '2')
            page.locator('[data-cp-pick="1"]').click()
            page.locator('[data-cp-division="1"]').select_option('horizontal')
            assert page.locator('[data-cp-child]').count() == 2
            assert page.locator('[data-cp-child="1:0"]').input_value() == 'fix'
            assert page.locator('[data-cp-child="1:1"]').input_value() == 'door'
            page.locator('[data-cp-child="1:0"]').select_option('door')
            page.locator('[data-cp-division="1"]').select_option('vertical')
            assert page.locator('[data-cp-child="1:0"]').input_value() == 'door'
            assert page.evaluate('state.draftCasementPanels.length') == 3
            assert page.evaluate('state.draftCasementPanels[1].widthMm') == 400
            page.locator('[data-cp-division="1"]').select_option('')
            assert page.locator('[data-cp-child]').count() == 0
            assert page.evaluate('state.draftCasementPanels.length') == 2
            page.select_option('#casementHSplit','2')
            assert page.locator('#casementBandList [data-cb]').count()==2
            page.select_option('#casementVSplit','3')
            assert count.input_value()=='3'
            assert page.evaluate('state.draftCasementPanels.length')==4
            assert page.evaluate("drawingHandleStyle({options:{handleStyle:'mortice'}})")=='mortice'
            assert page.evaluate("drawingHandleStyle({handleStyle:'touch'})")=='touch'
            page.evaluate("$('lineSystem').value='sliding'; resetHandleDrawingForProduct()")
            assert page.locator('#lineHandleStyle').input_value()=='standard'
            page.evaluate("syncHandleDrawingChoices('casement')")
            assert page.locator('#lineHandleStyle').input_value()=='standard'
            assert page.locator('#lineHandleStyle option[value=touch]').is_disabled()
            page.select_option('#lineHandleStyle','mortice')
            assert page.locator('#lineHandleStyle').input_value()=='mortice'
            assert not errors, errors
            print('Chromium verified:', 'page scroll' if mobile else 'tool panel scroll')
            # Use a fresh document so script-level const declarations restart.
            page.goto('about:blank')

if __name__ == '__main__':
    main()
