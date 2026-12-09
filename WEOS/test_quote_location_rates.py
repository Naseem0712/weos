"""Browser regression for the real Location/Position panel and rate controls."""
import os
import re
from pathlib import Path
from playwright.sync_api import sync_playwright

SOURCE = (Path(__file__).resolve().parent / "website/index.html").read_text()


def fixture():
    style = re.search(r"<style>(.*?)</style>", SOURCE, re.S)[1]
    start = SOURCE.index('<div class="inspector-sticky" id="inspectorStickyBar">')
    end = SOURCE.index('<div class="row">', start)
    panel = SOURCE[start:end]
    a = SOURCE.index("function windowServiceRateSystem(")
    b = SOURCE.index("function drawingHandleStyle(", a)
    scripts = SOURCE[a:b]
    return f"""<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
<style>{style}</style><style>
.fixture-pad{{height:580px}} .fixture-tail{{height:980px}}
@media(min-width:1001px){{#view-cart .cart-inspector.cart-tools{{height:420px;width:350px}}}}
</style><section id="view-cart"><div class="cart-inspector cart-tools">
<div class="fixture-pad"></div>{panel}<div class="fixture-tail"></div></div></section>
<script>
const state={{lines:[{{lineId:'old',windowServiceRates:{{labourPerSft:90,installationPerSft:20}}}}],projectId:'P1'}};
const $=id=>document.getElementById(id);
const savedCompanyGst=()=> 'SYNTHETIC-A';
const isCompanyLoggedIn=()=> true;
const editingTargetIndex=()=>state.editingLineId==='old'?0:-1;
let updates=0, putCount=0;
const scheduleLivePrice=()=>updates++;
async function api(path, request){{
 if (request?.method==='PUT') {{ putCount++; return {{rates:request.body}}; }}
 return {{rates:null}};
}}
{scripts}
(async()=>{{await loadWindowServiceRates(savedCompanyGst());$('quoteWindowServiceFields').hidden=false;
 refreshWindowServiceRateInputs({{labourPerSft:120,installationPerSft:40}});
}})();
</script>"""


def main():
    markup = fixture()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("WEOS_TEST_CHROMIUM"), args=["--no-sandbox"])
        for mobile, width in ((False, 1200), (True, 430)):
            page = browser.new_page(viewport={"width":width,"height":780})
            page.route("http://fixture.test/", lambda r:r.fulfill(status=200, content_type="text/html", body=markup))
            page.goto("http://fixture.test/")
            assert page.locator("#quoteLocationFields #lineSellRate").count() == 1
            assert page.locator("#quoteLocationFields #lineSaleUnit").count() == 1
            pin = page.locator("#toggleQuoteRatePin")
            bar = page.locator("#inspectorStickyBar")
            assert bar.evaluate("e=>getComputedStyle(e).position") == ("static" if mobile else "sticky")
            if not mobile:
                page.eval_on_selector(".cart-inspector", "e=>e.scrollTop=660")
                assert bar.bounding_box()["y"] < 30
            pin.click()
            assert bar.evaluate("e=>getComputedStyle(e).position") == ("sticky" if mobile else "static")
            page.locator("#toggleQuoteRatePanel").click()
            assert not page.locator("#quoteLocationFields").is_visible()
            assert page.locator("#btnAddLine").is_visible()
            page.locator("#toggleQuoteRatePanel").click()
            assert page.locator("#lineLocation").is_visible()
            assert page.locator("#quoteLabourRate").input_value() == "120"
            page.fill("#quoteLabourRate","150")
            page.fill("#quoteInstallRate","0")
            page.click("#applyWindowServiceRates")
            page.wait_for_function("updates === 1 && putCount === 1")
            assert page.evaluate("quoteDraftWindowServiceRates('sliding','window',false)") == {"labourPerSft":150,"installationPerSft":0}
            page.evaluate("state.editingLineId='old'")
            assert page.evaluate("quoteDraftWindowServiceRates('casement','window',false)") == {"labourPerSft":90,"installationPerSft":20}
            assert page.evaluate("quoteDraftWindowServiceRates('casement','window',true)") == {"labourPerSft":150,"installationPerSft":0}
            assert page.evaluate("quoteDraftWindowServiceRates('pergola','pergola',false)") is None
            page.locator("#toggleQuoteRatePanel").click()
            page.reload()
            assert not page.locator("#quoteLocationFields").is_visible()
            print("Quote rates, pin, hide and saved-line isolation:", "mobile" if mobile else "desktop")
            page.close()


if __name__ == "__main__":
    main()
