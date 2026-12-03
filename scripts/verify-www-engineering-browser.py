"""Engineering buyer-path browser checks against built artifact. No live submissions."""
import functools
import json
import threading
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "www-pages-dist"
OUT = ROOT / "engineering-browser-receipts"
OUT.mkdir(exist_ok=True)
assert (DIST / "engineering/index.html").is_file()
server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(SimpleHTTPRequestHandler, directory=str(DIST)))
threading.Thread(target=server.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{server.server_port}"
receipts = []
try:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for width, height in [(1920,1080),(1440,900),(768,1024),(390,844),(320,800)]:
            ctx = browser.new_context(viewport={"width":width,"height":height}, reduced_motion="reduce")
            page = ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            ctx.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base+"/") and route.request.method=="GET" else route.abort())
            res = page.goto(base+"/engineering/?practice=security-engineering&engagement=white-label&utm_source=linkedin&utm_campaign=security-engineering#security-engineering", wait_until="networkidle")
            assert res.status == 200
            assert page.locator("h1").inner_text().startswith("Specialist engineering.")
            assert page.locator(".practice-grid .capability").count() == 4
            assert page.locator("article.offer").count() == 10
            assert page.locator("#engineering-form [name=engagement]").input_value() == "white-label"
            assert page.locator("#practice-context").inner_text() == "Project focus: Security engineering"
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+2"), f"overflow at {width}"
            page.evaluate("window.scrollTo(0,0)")
            page.screenshot(path=str(OUT/f"engineering-{width}.png"),full_page=True)
            if width <= 850:
                page.locator(".nav-toggle").click()
                assert page.locator("#engineering-nav").is_visible()
                page.locator("#engineering-nav a").first.click()
                assert not page.locator("#engineering-nav").is_visible()
            page.locator("#security-engineering [data-practice]").click()
            assert page.locator("#engineering-form [name=offer]").input_value()=="custom"
            page.locator("#agent-ready-api a[data-offer]").click()
            assert page.locator("#engineering-form [name=offer]").input_value()=="agent-ready-api"
            page.locator("#localization-engineering [data-practice]").click()
            assert page.locator("#practice-context").inner_text()=="Project focus: Localization engineering"
            for practice, offer, engagement in [["project-rescue","custom","direct"],["migration-modernization","custom","direct"],["white-label-delivery","white-label-sprint","white-label"],["infrastructure-cost","inference-tune","direct"]]:
                page.locator(f'#commercial-streams [data-practice="{practice}"]').click()
                assert page.locator("#engineering-form [name=offer]").input_value() == offer
                assert page.locator("#engineering-form [name=engagement]").input_value() == engagement
                assert page.locator("#engineering-form").get_attribute("data-practice") == practice
            assert not errors, errors
            receipts.append({"width":width,"height":height,"practice_prefill":True,"offer_prefill":True,"engagement_prefill":True,"horizontal_overflow":False,"page_errors":errors,"production_write":False})
            ctx.close()
        browser.close()
finally:
    server.shutdown()
    (OUT/"receipt.json").write_text(json.dumps({"scope":"built artifact, no live intake or payment proof","checks":receipts},indent=2))
print("Engineering browser QA PASS",json.dumps(receipts))
