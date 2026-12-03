"""Browser QA on the built public artifact; never submits to a real service."""
import functools
import json
import threading
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"clinic-browser-receipts"
OUT.mkdir(exist_ok=True)
DIST=ROOT/"www-pages-dist"
assert (DIST/"clinic/index.html").is_file(), "build public artifact first"
server=ThreadingHTTPServer(("127.0.0.1",8001),functools.partial(SimpleHTTPRequestHandler,directory=str(DIST)))
threading.Thread(target=server.serve_forever,daemon=True).start()
base=f"http://127.0.0.1:{server.server_port}"
receipts=[]
def assert_no_overflow(page, label, width):
    metrics=page.evaluate("""() => ({
      viewport: innerWidth, documentWidth: document.documentElement.scrollWidth,
      offenders: [...document.querySelectorAll('body *')].map(e=>({e,r:e.getBoundingClientRect()}))
        .filter(({e,r})=>r.width>0 && r.right>innerWidth+2 && getComputedStyle(e).position!=='fixed')
        .sort((a,b)=>b.r.right-a.r.right).slice(0,15)
        .map(({e,r})=>({tag:e.tagName,cls:String(e.className).slice(0,160),right:Math.round(r.right),width:Math.round(r.width)}))
    })""")
    if metrics["documentWidth"]>width+2:
        page.screenshot(path=str(OUT/f"overflow-{label}-{width}.png"),full_page=True)
        (OUT/f"overflow-{label}-{width}.json").write_text(json.dumps(metrics,indent=2))
    assert metrics["documentWidth"]<=width+2, json.dumps(metrics)

try:
    with sync_playwright() as p:
        browser=p.chromium.launch()
        for width,height in [(1440,1000),(768,1024),(390,844),(320,800)]:
            context=browser.new_context(viewport={"width":width,"height":height},reduced_motion="reduce")
            payloads=[]
            def route(req):
                url=req.request.url
                if url.split("?")[0].endswith("/api/intake") and req.request.method=="POST":
                    payloads.append(req.request.post_data_json)
                    req.fulfill(status=200,content_type="application/json",body=json.dumps({"intake_persisted":True,"intake_id":"INT-TEST00000001","request_id":"RID-CLINIC-BROWSER-TEST"}))
                elif url.split("?")[0].endswith("/api/intake/health"):
                    req.fulfill(status=200,content_type="application/json",body='{"enabled":true}')
                elif url.startswith(base+"/") and req.request.method=="GET":
                    req.continue_()
                else:
                    req.abort()
            context.route("**/*",route)
            page=context.new_page()
            errors=[]
            page.on("pageerror",lambda e:errors.append(str(e)))
            response=page.goto(base+"/clinic/",wait_until="networkidle")
            assert response.status==200
            assert page.locator("h1").inner_text().startswith("Secure what matters.")
            page.locator("#nfHeader .menuPrimary").wait_for(state="attached")
            assert page.locator(".cv-hero-art img").evaluate("img=>img.complete && img.naturalWidth>0")
            assert_no_overflow(page,"landing",width)
            page.screenshot(path=str(OUT/f"landing-{width}.png"),full_page=True)
            for focus in ["cybersecurity","technology-assessment","applied-ai"]:
                page.select_option("#cv-type",focus)
                page.locator(".cv-question").first.wait_for()
                assert page.locator(".cv-question").count()==5
                for i in range(5):
                    page.locator(f'input[name="q{i}"][value="{ "yes" if i<3 else "unsure" }"]').check()
                page.locator("#clinicDiagnostic button").click()
                assert "2 of 5" in page.locator("#cv-result").inner_text()
                assert page.locator("#cv-result a").get_attribute("href")=="/clinic/contact/?topic="+focus
                assert not payloads
            page.goto(base+"/clinic/cybersecurity/",wait_until="networkidle")
            assert page.locator("#engagements .nf-e-cell").count()==6
            assert_no_overflow(page,"cybersecurity",width)
            page.screenshot(path=str(OUT/f"cybersecurity-{width}.png"),full_page=True)
            for topic in ("rapid-cyber-diagnostic","cyber-health-assessment","ai-agent-security","mcp-security-sprint","software-security-sprint","white-label-engineering"):
                link=page.locator(f'#engagements a[href="/clinic/contact/?topic={topic}"]')
                assert link.is_visible()
                link.click()
                page.wait_for_url("**/clinic/contact/?topic="+topic)
                page.wait_for_function("(topic) => document.querySelector('[name=topic]')?.value === topic",arg=topic)
                assert page.locator('[name="topic"]').input_value()==topic
                assert_no_overflow(page,"cyber-"+topic,width)
                page.go_back(wait_until="networkidle")
            page.locator('#start a[href*="practice=security-engineering"]').click()
            page.wait_for_function("() => document.querySelector('#engineering-form')?.dataset.practice === 'security-engineering'")
            assert page.locator("#engineering-form [name=offer]").input_value()=="custom"
            assert page.locator("#engineering-form").get_attribute("data-practice")=="security-engineering"
            page.goto(base+"/developers/#agent-evidence-quickstart",wait_until="networkidle")
            assert_no_overflow(page,"developer-quickstart",width)
            assert page.locator("#agent-evidence-http tbody tr").count()==11
            assert "reference_feature_coverage" in page.locator("#agent-evidence-quickstart").inner_text()
            assert "agent_integration_evidence_check" in page.locator("#agent-evidence-mcp").inner_text()
            page.screenshot(path=str(OUT/f"developer-quickstart-{width}.png"),full_page=True)
            page.locator('#agent-evidence-quickstart a[href="/tools/#agent-integration-evidence-check"]').click()
            page.locator("#nfAgentEvidence").wait_for(state="visible")
            assert page.locator("#nfAgentEvidence").is_visible()
            assert_no_overflow(page,"evidence-check",width)
            assert not payloads
            page.goto(base+"/clinic/contact/?topic=mcp-security-sprint",wait_until="networkidle")
            assert page.locator('[name="topic"]').input_value()=="mcp-security-sprint"
            assert_no_overflow(page,"consultation",width)
            page.screenshot(path=str(OUT/f"consultation-{width}.png"),full_page=True)
            page.fill('[name="email"]',"browser-test@example.invalid")
            page.fill('[name="name"]',"Synthetic browser test")
            page.fill('[name="org"]',"Synthetic test organization")
            page.fill('[name="notes"]',"Synthetic local-only intake test; never submitted to production.")
            page.locator("#nfClinicIntake button[type=submit]").click()
            page.get_by_text("Request recorded",exact=True).wait_for()
            assert len(payloads)==1
            data=payloads[0]
            assert data["vector"]=="contact" and data["sku"]=="general"
            assert data["metadata"]["form_id"]=="nfClinicIntake"
            assert data["metadata"]["page"]=="/clinic/contact/"
            assert data["metadata"]["topic"]=="mcp-security-sprint"
            assert not errors,errors
            receipts.append({"width":width,"height":height,"diagnostics":3,"cyber_offer_paths":6,"direct_engineering":True,"developer_quickstart":True,"offer_prefill":True,"intercepted_intake":True,"production_write":False})
            context.close()
        browser.close()
finally:
    server.shutdown()
    (OUT/"receipt.json").write_text(json.dumps({"checks":receipts,"scope":"built artifact; intercepted synthetic intake; no live CRM or payment proof"},indent=2))
print("Clinic browser QA PASS",json.dumps(receipts))
