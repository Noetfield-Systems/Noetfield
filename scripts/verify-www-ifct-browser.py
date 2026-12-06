"""IFCT Studio: browser behavior and privacy boundary checks on built artifacts."""
import functools
import json
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "ifct-browser-receipts"
OUT.mkdir(exist_ok=True)
server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(SimpleHTTPRequestHandler, directory=str(ROOT / "www-pages-dist")))
threading.Thread(target=server.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{server.server_port}"
results = []
try:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for width, height in [(1440, 900), (390, 844), (320, 800)]:
            ctx = browser.new_context(viewport={"width": width, "height": height}, accept_downloads=True, reduced_motion="reduce")
            foreign = []
            def guard(route):
                if route.request.method == "GET" and route.request.url.startswith(base + "/"):
                    route.continue_()
                else:
                    foreign.append(route.request.url)
                    route.abort()
            ctx.route("**/*", guard)
            page = ctx.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            assert page.goto(base + "/inquiry/ifct/", wait_until="networkidle").ok
            assert page.locator("h1").is_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 2"), width
            page.screenshot(path=str(OUT / f"studio-{width}.png"), animations="disabled", full_page=width != 320)
            page.locator('[data-layer="2"]').click()
            assert page.locator("#layer-title").inner_text() == "Collective knowledge"
            assert page.locator('[data-layer="2"]').get_attribute("aria-pressed") == "true"
            assert page.locator("#match-exact").inner_text() == "64.15%"
            page.locator("#opportunities").fill("1")
            assert page.locator("#match-exact").inner_text() == "5.00%"
            page.locator("#match-run").click()
            assert "10,000 matches" in page.locator("#match-result").inner_text()
            page.locator("#accuracy").fill("100")
            page.locator("#agreement-run").click()
            assert "100.00% simulated" in page.locator("#agreement-result").inner_text()
            page.locator("#noise").fill("0")
            assert page.locator("#clean-wave").get_attribute("points") == page.locator("#mixed-wave").get_attribute("points")
            page.locator("#claim-filter").select_option("unsupported")
            assert page.locator(".claim:visible").count() == 2
            page.locator("#observation").fill("Synthetic QA observation <b>not HTML</b>")
            page.locator("#note-form button[type=submit]").click()
            assert page.locator("#note-count").inner_text() == "1"
            assert page.locator("#note-list b").count() == 0
            assert page.evaluate("localStorage.getItem('noetfield.inquiry.ifct.notes.v1')") is None
            page.locator("#persist").check()
            page.reload(wait_until="networkidle")
            assert page.locator("#note-count").inner_text() == "1"
            with page.expect_download() as dl:
                page.locator("#export-notes").click()
            assert dl.value.suggested_filename == "ifct-observations.json"
            page.once("dialog", lambda dialog: dialog.accept())
            page.locator("#clear-notes").click()
            assert page.locator("#note-count").inner_text() == "0"
            assert page.evaluate("localStorage.getItem('noetfield.inquiry.ifct.notes.v1')") is None
            assert page.goto(base + "/inquiry/campus/", wait_until="networkidle").ok
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 2"), width
            assert page.locator(".lesson").count() == 18
            page.locator("#thinking-1 summary").click()
            page.locator('input[name="thinking-1"][value="0"]').check()
            page.locator('[data-lesson="thinking-1"]').click()
            assert "1 / 18" in page.locator("#progress-text").inner_text()
            assert page.evaluate("localStorage.getItem('noetfield.inquiry.academy.progress.v1')") is None
            page.locator("#save-progress").check()
            page.reload(wait_until="networkidle")
            assert "1 / 18" in page.locator("#progress-text").inner_text()
            page.locator('[data-node="culture"]').click()
            assert page.locator("#node-title").inner_text() == "Culture"
            page.locator("#question").fill("How can knowledge converge?")
            page.locator("#dialogue-form button").click()
            assert "How can knowledge converge?" in page.locator("#dialogue-result").inner_text()
            assert page.locator("#copy-dialogue").is_enabled()
            assert page.locator("#contribution-form").is_visible()
            page.locator("#course-search").fill("operational definitions")
            assert page.locator(".course:visible").count() == 1
            page.locator("#course-search").fill("")
            page.locator("#level-filter").select_option("Intermediate")
            assert page.locator(".course:visible").count() == 2
            page.locator("#level-filter").select_option("all")
            page.locator("#continue-learning").click()
            assert page.locator("#thinking-2").evaluate("(e)=>e.open")
            page.locator('[data-practice="method"]').click()
            assert "one-page protocol" in page.locator("#brief-title").input_value()
            page.locator("#brief-form button[type=submit]").click()
            assert "Research question" in page.locator("#brief-result").inner_text()
            with page.expect_download() as dl:
                page.locator("#brief-download").click()
            assert dl.value.suggested_filename == "inquiry-research-brief.md"
            assert page.locator("#brief-dialogue").is_enabled()
            page.locator("#brief-dialogue").click()
            assert page.locator("#lens").input_value() == "research"
            assert page.locator('[data-node="evidence"]').count() == 1
            assert page.evaluate("navigator.serviceWorker.getRegistration('/inquiry/campus/').then(r=>!!r)")
            page.evaluate("navigator.serviceWorker.ready")
            assert page.evaluate("navigator.serviceWorker.getRegistration('/inquiry/ifct/').then(r=>!r)")
            ctx.set_offline(True)
            page.reload(wait_until="domcontentloaded")
            assert page.locator(".lesson").count() == 18
            ctx.set_offline(False)

            page.screenshot(path=str(OUT / f"campus-{width}.png"), animations="disabled", full_page=width != 320)
            assert not errors, errors
            assert not foreign, foreign
            results.append({"viewport": [width,height], "interaction": "PASS", "external_requests": 0, "page_errors": 0})
            ctx.close()
        browser.close()
finally:
    server.shutdown()
(OUT / "receipt.json").write_text(json.dumps({"results":results}, indent=2))
print("IFCT Studio browser checks: PASS", results)
