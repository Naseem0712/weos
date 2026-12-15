"""Startup smoke: real browser page, synthetic workspace and deliberately slow resources."""
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse
import os

from playwright.sync_api import sync_playwright

from WEOS.api.web_shell import _assets

HTML, REVISION, SCRIPT, _ = _assets(Path(__file__).resolve().parent / "website/index.html")
SCRIPT_PATH = f"/weos-app/{REVISION}.js"


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("WEOS_TEST_CHROMIUM"), args=["--no-sandbox"])
        for offline, cart in ((False, False), (True, False), (False, True)):
            page = browser.new_page()
            page.add_init_script("""
              sessionStorage.setItem('weos.activeCompanyGst','36ABCDE1234F1Z9');
              sessionStorage.setItem('weos.workspaceSession','synthetic-refresh');
              sessionStorage.setItem('weos.cart.v1','{"marker":"draft-must-survive"}');
            """)
            if cart:
                page.add_init_script("""
                  sessionStorage.setItem('weos.view.v1', '{"companyGst":"36ABCDE1234F1Z9","view":"cart"}');
                  sessionStorage.setItem('weos.cart.v1', JSON.stringify({
                    companyGst: "36ABCDE1234F1Z9", selectedLine: 0, lines: [{
                      lineId: "fixture", product: "29mm_sliding", width: 1500, height: 1200,
                      system: "sliding", trackCount: 2, glassShutters: 2, qty: 1,
                      glass:"6mm_toughened",colour:"white",
                    }],
                  }));
                """)
            counts = Counter()
            preview_order = []
            held_options = []
            held_products = []
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            payloads = {
                "/health":{"status":"ok"}, "/api/products":{"products":[{"id":"29mm_sliding","displayName":"Sliding","category":"Windows","productType":"sliding","manufacturingReady":True}]}, "/api/sections":{"series":[]},
                "/api/company/workspace/open":{"gstNo":"36ABCDE1234F1Z9","company":{"companyName":"Demo"}},
                "/api/company/workspace":{"gstNo":"36ABCDE1234F1Z9","company":{"companyName":"Demo"},"totals":{}},
            }

            def route(r):
                path = urlparse(r.request.url).path
                counts[path] += 1
                if path == "/":
                    return r.fulfill(status=200,content_type="text/html",body=HTML)
                if path == SCRIPT_PATH:
                    return r.fulfill(status=200, content_type="application/javascript", body=SCRIPT)
                if cart and path == "/api/products":
                    held_products.append(r)
                    return
                if cart and path in ("/api/glass/cart-options", "/api/finishes", "/api/company/window-service-rates"):
                    held_options.append((r, path))
                    return
                if path == "/api/preview":
                    preview_order.append((counts["/api/products"], r.request.post_data_json))
                    return r.fulfill(status=200, json={"svg":"<svg data-test-drawing=\"rendered\"></svg>"})
                if path == "/health":
                    assert "x-weos-session" not in r.request.headers
                if path == "/api/company/workspace/open":
                    assert r.request.post_data_json["includeSummary"] is False
                    if offline and counts[path] == 1:
                        return r.abort("timedout")
                if path.startswith("/api/") or path=="/health":
                    return r.fulfill(status=200,json=payloads.get(path,{}))
                return r.fulfill(status=404,body="")

            page.route("**/*",route)
            page.goto("http://127.0.0.1:8000/", wait_until="domcontentloaded" if cart else "networkidle")
            if cart:
                # The original SVG must appear even with the product list still held.
                page.locator('#livePreview [data-test-drawing="rendered"]').wait_for(state="attached", timeout=6000)
                assert len(held_products) == 1
                assert counts["/api/quote/live"] == 0, counts
                assert counts["/api/preview"] == 1
                held_products[0].fulfill(status=200, json=payloads["/api/products"])
                page.locator("#lineProduct option[value='29mm_sliding']").wait_for(state="attached")
                page.wait_for_timeout(200)
                for held_route, held_path in list(held_options):
                    held_route.fulfill(status=200, json={"options": [{"id":"6mm_toughened","label":"6 mm"}]})
                page.wait_for_load_state("networkidle")
            assert counts["/api/company/workspace/open"] == 1, counts
            for irrelevant in ("/api/company/logo","/api/company/stamp","/api/company/signature",
                               "/api/railing/materials","/api/railing/materials/options","/api/admin/meta"):
                assert counts[irrelevant] == 0, (irrelevant, counts)
            if offline:
                assert counts["/api/products"] == 0
                assert page.get_by_role("status").get_by_text("Your local draft was not cleared.",exact=False).count() >= 1
                assert "draft-must-survive" in page.evaluate("sessionStorage.getItem('weos.cart.v1')")
                assert page.evaluate("sessionStorage.getItem('weos.workspaceSession')") == "synthetic-refresh"
                with page.expect_response(lambda r: urlparse(r.url).path == "/api/products"):
                    page.get_by_role("button", name="Retry connection").click()
                page.locator("#workspaceStartupNotice").wait_for(state="hidden")
                assert counts["/"] == counts[SCRIPT_PATH] == 1, counts
                assert counts["/api/company/workspace/open"] == 2, counts
                assert counts["/api/products"] == 1, counts
                assert not page.locator("#workspaceStartupNotice").is_visible()
            elif cart:
                assert counts["/api/projects"] == 1, counts
                assert 1 <= counts["/api/preview"] <= 2, counts
                before_preview, preview = preview_order[0]
                assert before_preview == 1 and preview["product"] == "29mm_sliding", preview_order
                assert (preview["width"], preview["height"]) == (1500, 1200), preview
                assert preview["glass"] == "6mm_toughened" and preview["colour"] == "white", preview
            else:
                assert counts["/api/products"] == 1 and counts["/api/sections"] == 1
                page.evaluate("window.setView('company')")
                page.wait_for_load_state("networkidle")
                assert counts["/api/company/workspace"] == 1
                assert counts["/api/company/workspace/open"] == 1
                assert counts["/api/products"] == 1
            assert not errors, errors
            page.close()
        browser.close()
    print("Refresh: single lightweight auth/catalogue, no hidden-media/railing preload, draft survives and retry stays on the page")


if __name__ == "__main__":
    main()
