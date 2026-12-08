#!/usr/bin/env python3
"""Real-source corporate homepage visual acceptance; desktop, tablet and phone.

Checks the documentary corporate homepage, authentic product imagery, accessible live links,
and layout at four viewport sizes. No screenshot-as-a-page approximation.
No fabricated business activity or dynamic numbers are asserted.
"""
from __future__ import annotations
import os, pathlib, subprocess, time, json
from playwright.sync_api import sync_playwright

ROOT=pathlib.Path(__file__).resolve().parents[1]
OUT=ROOT/"tmp"/"noetfield-command-visual"
OUT.mkdir(parents=True,exist_ok=True)
server=subprocess.Popen(["python3","-m","http.server","8979","--bind","127.0.0.1","--directory",str(ROOT)],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
results=[]
try:
    time.sleep(1)
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True,args=["--no-sandbox"])
        for name,width,height in [("desktop-1440",1440,900),("desktop-1920",1920,1080),("laptop-1280",1280,800),("tablet",768,1040),("mobile",390,844)]:
            page=browser.new_page(viewport={"width":width,"height":height},device_scale_factor=1)
            errors=[]
            page.on("pageerror",lambda e:errors.append(str(e)))
            response=page.goto("http://127.0.0.1:8979/",wait_until="networkidle",timeout=35000)
            assert response.status==200,response.status
            page.locator("#top .nf-group-hero-photo img").wait_for()
            title=page.locator("h1#hero-title").inner_text()
            assert "engineering intelligence" in title.lower() and "building what" in title.lower(),title
            assert page.locator("a[href='/solutions/']").count()>0
            lead=page.locator("#top .nf-ins-lead").inner_text()
            assert all(term in lead.lower() for term in ("build software", "automate business operations", "real-world assets")),lead
            assert page.locator("#choose-your-path .nf-ins-path-card > .nf-v5-card-photo").count()==3
            assert page.locator("h1").count()==1
            paths=page.locator("#choose-your-path a.nf-ins-path-card")
            capabilities=page.locator("#command-capabilities a.nf-ins-platform-item")
            assert paths.count()==3,paths.count()
            assert capabilities.count()==4,capabilities.count()
            allimgs=page.locator("#top .nf-group-hero-photo img")
            image_results=allimgs.evaluate_all("""els=>els.map(el=>({
              src:el.getAttribute('src'),
              loaded:el.complete&&el.naturalWidth>300,
              naturalWidth:el.naturalWidth,
              naturalHeight:el.naturalHeight
            }))""")
            assert len(image_results)==1,image_results
            assert all(z["loaded"] for z in image_results),image_results
            # Each buying route must have a meaningful photo or real app screenshot,
            # not a decorative 3D shape. External photo failures surface as failures.
            if name=="desktop-1440":
                path_img=paths.locator(".nf-v5-card-photo img")
                path_img.evaluate_all("els=>els.forEach(im=>im.loading='eager')")
                page.locator("#choose-your-path").scroll_into_view_if_needed()
                page.wait_for_function("Array.from(document.querySelectorAll('#choose-your-path .nf-v5-card-photo img')).every(im=>im.complete && im.naturalWidth>250)",timeout=20000)
                route_images=path_img.evaluate_all("""els=>els.map(el=>({
                  src:el.getAttribute("src"), loaded:el.complete&&el.naturalWidth>250
                }))""")
                assert len(route_images)==3,route_images
                assert page.locator("#path-build img").get_attribute("src")=="/assets/visuals/veridcode-proof-studio-concept.svg"
                assert "DESIGN CONCEPT" in page.locator("#path-build").inner_text()
                assert all(img["loaded"] for img in route_images),route_images
            assert page.locator(".nf-next-card-art").count()==0
            assert page.locator(".nf-v5-film-band img").count()==1
            assert page.locator(".nf-v5-final-statement").count()==1
            dimensions=page.evaluate("""() => ({doc:document.documentElement.scrollWidth,viewport:window.innerWidth})""")
            assert dimensions["doc"]<=width+2,dimensions
            page.locator("#technical-overview").evaluate("(e)=>e.open=true")
            if width>=1100:
                action_grid=page.locator("#now .runways").bounding_box()
                final_action=page.locator("#now .runways > .runway:last-child").bounding_box()
                assert action_grid and final_action and final_action["width"]>=action_grid["width"]*.36, (
                    "No narrow orphan card in enterprise action grid",action_grid,final_action
                )
            design_diagnostics=page.evaluate("""() => ({sheet:[...document.styleSheets].filter(s=>s.href&&s.href.includes('institutional-v3')).map(s=>({url:s.href,rules:(()=>{try{return s.cssRules.length}catch(e){return 'error'}})()})), bodyClass:document.body.className,heroClass:document.querySelector('#top')?.className,heroBackground:getComputedStyle(document.querySelector('#top')).background})""")
            print("CORPORATE_DESIGN_DIAGNOSTICS="+json.dumps(design_diagnostics),flush=True)
            assert design_diagnostics["sheet"] and design_diagnostics["sheet"][0]["rules"]>10,design_diagnostics
            assert page.locator("#top .nf-group-hero-photo img").is_visible()
            # The screenshot must remain legible. Old CSS made the first H1
            # line dark-on-dark and painted gradient bars over product titles.
            paint=page.evaluate("""() => ({
              hero:getComputedStyle(document.querySelector("#hero-title")).webkitTextFillColor,
              cards:[...document.querySelectorAll("#choose-your-path a.nf-ins-path-card")].map(el=>({
                labelOverlay:getComputedStyle(el,"::before").backgroundImage,
                headline:getComputedStyle(el.querySelector("strong")).webkitTextFillColor
              }))
            })""")
            assert paint["hero"]=="rgb(247, 244, 238)",paint
            assert len(paint["cards"])==3,paint
            assert all(c["labelOverlay"]=="none" for c in paint["cards"]),paint
            assert all(c["headline"]=="rgb(17, 30, 38)" for c in paint["cards"]),paint
            assert page.locator(".nf-group-quick a").count()==5
            assert page.locator("#top figcaption").is_visible()
            assert page.locator("#top .nf-group-hero-photo img").get_attribute("src") == "/assets/visuals/noetfield-technology-map.svg"
            assert page.locator("#top .nf-group-hero-photo img").evaluate("(im)=>im.complete && im.naturalWidth >= 900")
            assert page.locator("#top figcaption a[href='/applications/']").is_visible()
            assert page.locator(".nf-buyer-evidence>a").count()==3
            stock=page.locator("img[src*='images.unsplash.com']").evaluate_all("els=>els.map(el=>el.getAttribute('src').split('?')[0])")
            assert len(stock)==len(set(stock)),stock
            hero_box=page.locator("#top .nf-group-hero-photo").bounding_box()
            assert hero_box and hero_box["width"]>=280 and hero_box["height"]>=300,hero_box
            if width<=700:
                assert hero_box["y"]<height+200, f"Technology hero too far below first screen: {hero_box}"
                brand_box=page.locator(".nf-ins-header .nf-corp-brand").bounding_box()
                menu_box=page.locator(".nf-q-menu").bounding_box()
                assert brand_box and menu_box and abs(brand_box["y"]-menu_box["y"]) < 20, f"Mobile header wraps: {brand_box}, {menu_box}"
                page.locator(".nf-q-menu").click()
                assert page.locator(".nf-corp-nav").get_attribute("data-open")=="true"
                assert page.locator(".nf-corp-nav a[href='/workflows/']").is_visible()
                page.keyboard.press("Escape")
                assert page.locator(".nf-corp-nav").get_attribute("data-open")=="false"
            links=paths.evaluate_all("els=>els.map(a=>a.getAttribute('href'))")
            assert links==["https://veridcode.vercel.app/","/company-os/","/real-world-capital/"],links
            assert page.locator(".nf-product-directory-grid>a").count()==4
            assert page.locator("#top .nf-group-actions a").first.get_attribute("href")=="#solution-finder"
            assert page.locator("#solution-finder .nf-gateway-row").count()==11
            assert page.locator("#nf-gateway-query").is_visible()
            page.locator("#nf-gateway-query").fill("cybersecurity vulnerability")
            page.locator("#nf-gateway-form button[type=submit]").click()
            assert page.locator("#solution-finder .nf-gateway-row:visible").count()==1
            assert "security vulnerabilities" in page.locator("#solution-finder .nf-gateway-row:visible").inner_text()
            page.locator("#nf-gateway-form button[type=reset]").click()
            for group in range(5):
                page.locator(f'#nf-studio-categories button[data-category="{group}"]').click()
                choices = page.locator("#nf-studio-options button:visible")
                for option in range(choices.count()):
                    b = choices.nth(option)
                    selected = b.get_attribute("data-select")
                    b.click()
                    active = page.locator(f'#nf-gateway-list li[data-outcome="{selected}"]')
                    assert active.is_visible()
                    assert active.locator("svg").count() == 1
                    assert active.locator("a[href]").count() == 2
                    assert page.locator("#nf-gateway-list li:visible").count() == 1
                    assert b.get_attribute("aria-pressed") == "true"
            page.locator("#nf-gateway-form button[type=reset]").click()
            assert page.locator("#solution-finder .nf-gateway-row").count() == 11
            assert page.locator("#solution-finder .nf-gateway-row:visible").count() == 1
            assert page.locator("#nf-studio-categories button").count() == 5
            assert page.locator("#nf-studio-options button").count() == 11
            # Both the hero CTA and the navigation Build link may target the app.
            builder = page.locator("#top").get_by_role("link", name="Open the AI Software Builder", exact=True)
            assert builder.count()==1 and builder.get_attribute("href")=="https://app.noetfield.com/" and builder.is_visible()
            assert page.locator("a[href='/applications/']").count()>0
            assert page.locator("a[href='/solutions/']").count()>0
            assert page.locator("a[href='/demo/complete-run/']").count()>0
            assert not errors,errors
            page.locator("#technical-overview").evaluate("(e)=>e.open=false")
            page.evaluate("window.scrollTo(0,0)")
            page.screenshot(path=str(OUT/f"{name}.png"),full_page=False,animations="disabled")
            page.screenshot(path=str(OUT/f"{name}-full.png"),full_page=True,animations="disabled")
            if name=="desktop-1440":
                # A full-page screenshot can miss off-screen deferred image painting.
                # Explicitly scroll the real product cards into view and photograph
                # their actual paint outcome, not only img.complete/naturalWidth.
                photo_cards=page.locator("#choose-your-path a.nf-ins-path-card > .nf-v5-card-photo")
                photo_cards.evaluate_all("""els=>els.forEach(el=>{const im=el.querySelector("img");if(im){im.loading="eager";im.decoding="sync"}})""")
                page.locator("#choose-your-path").scroll_into_view_if_needed()
                page.wait_for_function("""() => Array.from(document.querySelectorAll('#choose-your-path a.nf-ins-path-card > .nf-v5-card-photo img')).every(im=>im.complete && im.naturalWidth>250)""",timeout=20000)
                media_styles=photo_cards.evaluate_all("""els=>els.map(el=>({
                  src:el.querySelector('img')?.getAttribute('src'),
                  naturalWidth:el.querySelector('img')?.naturalWidth,
                  backgroundImage:getComputedStyle(el).backgroundImage,
                  display:getComputedStyle(el).display,
                  opacity:getComputedStyle(el).opacity,
                  visibility:getComputedStyle(el).visibility,
                  zIndex:getComputedStyle(el).zIndex,
                  topElement:document.elementFromPoint(el.getBoundingClientRect().left+Math.min(30,el.offsetWidth/2),el.getBoundingClientRect().top+Math.min(30,el.offsetHeight/2))?.className,
                  bounding:el.getBoundingClientRect().toJSON()
                }))""")
                print("CORPORATE_DOCUMENTARY_IMAGE_PAINT="+json.dumps(media_styles),flush=True)
                assert all(z["display"]!="none" and z["opacity"]=="1" and z["visibility"]=="visible" for z in media_styles),media_styles
                assert all(z["naturalWidth"]>250 for z in media_styles),media_styles
                assert photo_cards.first.locator("img").is_visible()
                page.screenshot(path=str(OUT/"product-paths-1440.png"),full_page=False,animations="disabled")
                # Also bring the photographed middle chapter into the viewport.
                page.locator("#technical-overview").evaluate("(e)=>e.open=true")
                page.locator(".nf-v5-film-band").scroll_into_view_if_needed()
                page.locator(".nf-v5-film-band img").evaluate("im=>im.loading='eager'")
                page.screenshot(path=str(OUT/"engineering-panorama-1440.png"),full_page=False,animations="disabled")
                # Force all authentic app screenshots, then capture the entire page.
                page.locator("#app .teach img").evaluate_all("els=>els.forEach(im=>im.loading='eager')")
                page.wait_for_function("""() => Array.from(document.querySelectorAll('#app .teach img')).every(im=>im.complete && im.naturalWidth>200)""",timeout=20000)
                page.screenshot(path=str(OUT/"desktop-full-page.png"),full_page=True,animations="disabled")
            results.append(dict(viewport=name,document=dimensions,hero=hero_box,images=image_results,paths=paths.count(),capabilities=capabilities.count(),jsErrors=errors,ok=True))
            page.close()
        # New corporate inner pages must work as pages, not decorative screenshots:
        # mobile menu can open/close without stealing the App CTA or breaking navigation.
        for route,slug in [("/about/","about"),("/investors/","investors")]:
            page=browser.new_page(viewport={"width":390,"height":844},device_scale_factor=1)
            response=page.goto("http://127.0.0.1:8979"+route,wait_until="networkidle",timeout=35000)
            assert response.status==200,(route,response.status)
            toggle=page.locator(".nx-inner-menu")
            assert toggle.is_visible(),route
            page.screenshot(path=str(OUT/f"{slug}-mobile.png"),full_page=False,animations="disabled")
            toggle.click()
            assert toggle.get_attribute("aria-expanded")=="true",route
            nav=page.locator(".nf-corp-header .nf-corp-nav")
            assert nav.is_visible(),route
            assert nav.locator('a[href="https://app.noetfield.com/"]').count()==1,route
            page.screenshot(path=str(OUT/f"{slug}-menu.png"),full_page=False,animations="disabled")
            page.keyboard.press("Escape")
            assert toggle.get_attribute("aria-expanded")=="false",route
            assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth+2"),route
            page.close()
        # The flagship commercial path reuses the already approved public intake
        # and its live link, without generating any real Stripe charge in CI.
        for width,height in [(1440,900),(390,844)]:
            pcap=browser.new_page(viewport={"width":width,"height":height},device_scale_factor=1)
            pcap.route("**/api/intake",lambda route:route.fulfill(
                status=200,content_type="application/json",
                body='{"intake_id":"qa-fixture-only","request_id":"qa-rid","intake_persisted":true}'
            ))
            pcap.route("**/api/intake/health",lambda route:route.fulfill(
                status=200,content_type="application/json",body='{"enabled":true}'
            ))
            errs=[]
            pcap.on("pageerror",lambda e:errs.append(str(e)))
            response=pcap.goto("http://127.0.0.1:8979/real-world-capital/",wait_until="networkidle",timeout=35000)
            assert response.status==200,("capital",response.status)
            assert pcap.locator("h1").count()==1
            assert "real assets" in pcap.locator("h1").inner_text().lower()
            assert pcap.locator("#paths .lane").count()==2
            assert pcap.locator("a[data-offer-payment='rwa-paid-sprint-deposit']").get_attribute("href")=="https://buy.stripe.com/7sY6oI3iUaa06qmcDi1Nu0h"
            assert pcap.locator("#nfCapitalIntake[data-nf-intake-form]").count()==1
            assert pcap.locator("#nfCapitalIntake").get_attribute("data-intake-vector")=="onchain-project"
            assert pcap.evaluate("document.documentElement.scrollWidth<=innerWidth+2"),width
            if width<=600:
                menu=pcap.locator("#capital-menu")
                assert menu.is_visible()
                menu.click()
                assert menu.get_attribute("aria-expanded")=="true"
                assert pcap.locator("#capital-nav").is_visible()
                pcap.keyboard.press("Escape")
                assert menu.get_attribute("aria-expanded")=="false"
            pcap.screenshot(path=str(OUT/f"capital-{width}.png"),full_page=(width==1440),animations="disabled")
            pcap.locator("a[data-select-capital-track='business-acquisition']").click()
            assert pcap.locator('#nfCapitalIntake select[name="topic"]').input_value()=="business-acquisition"
            pcap.locator('#nfCapitalIntake input[name="email"]').fill("qa@example.org")
            pcap.locator('#nfCapitalIntake input[name="org"]').fill("QA Fixture Organization")
            pcap.locator('#nfCapitalIntake textarea[name="notes"]').fill("Non-confidential test: acquisition preparation, qualified project owner, scope requested.")
            with pcap.expect_request("**/api/intake") as req:
                pcap.locator("#nfCapitalIntake button[type='submit']").click()
            payload=req.value.post_data_json
            assert payload["organization"]=="QA Fixture Organization",payload
            assert payload["contact_email"]=="qa@example.org",payload
            assert payload["vector"]=="onchain-project",payload
            assert "business-acquisition" in str(payload),payload
            pcap.locator(".nf-intake-async-status--ok").wait_for(timeout=10000)
            assert not errs,errs
            pcap.close()
        # Founding community: practical no-wallet product entry. QA uses
        # synthetic fixture responses; it never records or emails a real lead.
        for width,height in [(1440,900),(390,844)]:
            comm=browser.new_page(viewport={"width":width,"height":height},device_scale_factor=1)
            comm.route("**/api/intake",lambda route:route.fulfill(
                status=200,content_type="application/json",
                body='{"intake_id":"fixture-community-only","request_id":"qa-community","intake_persisted":true}'
            ))
            comm.route("**/api/intake/health",lambda route:route.fulfill(
                status=200,content_type="application/json",body='{"enabled":true}'
            ))
            comm_errors=[]
            comm.on("pageerror",lambda e:comm_errors.append(str(e)))
            response=comm.goto("http://127.0.0.1:8979/community/",wait_until="networkidle",timeout=35000)
            assert response.status==200,response.status
            assert comm.locator("h1").count()==1
            assert comm.locator("h1").inner_text().startswith("Get in early")
            assert comm.locator(".cards .card").count()==3
            assert comm.locator("a[href='https://app.noetfield.com/']").count()>0
            assert comm.locator("#nfCommunityIntake").get_attribute("data-intake-vector")=="founding-community"
            assert comm.locator("#nfCommunityIntake input[name='consent']").is_visible()
            assert comm.evaluate("document.documentElement.scrollWidth<=innerWidth+2"),width
            comm.screenshot(path=str(OUT/f"community-{width}.png"),full_page=(width==1440),animations="disabled")
            comm.locator("#nfCommunityIntake input[name='email']").fill("fixture@example.org")
            comm.locator("#nfCommunityIntake select[name='topic']").select_option("early-access-ai-software")
            comm.locator("#nfCommunityIntake input[name='consent']").check()
            with comm.expect_request("**/api/intake") as req:
                comm.locator("#nfCommunityIntake button[type='submit']").click()
            submitted=req.value.post_data_json
            assert submitted["contact_email"]=="fixture@example.org",submitted
            assert submitted["vector"]=="founding-community",submitted
            assert submitted["metadata"]["topic"]=="early-access-ai-software",submitted
            assert submitted["metadata"]["consent_updates"] is True,submitted
            assert submitted["metadata"]["consent_scope"]=="noetfield-product-and-community-updates-v1",submitted
            comm.locator(".nf-intake-async-status--ok").wait_for(timeout=10000)
            assert not comm_errors,comm_errors
            comm.close()
        browser.close()
finally:
    server.terminate()
    try:server.wait(timeout=5)
    except subprocess.TimeoutExpired:server.kill()
(OUT/"report.json").write_text(json.dumps(results,indent=2)+"\n",encoding="utf-8")
print(json.dumps(results,indent=2))
print("noetfield_command_center_visual: PASS")

# Expose P0 site-audit evidence in the visual CI log for exact, actionable correction.
audit=subprocess.run(["python3","scripts/nf_site_audit_v1.py","--mode","disk","--fail-on","P0","--json"],cwd=ROOT,capture_output=True,text=True)
try:
    audit_data=json.loads(audit.stdout)
    p0=[{"check":f.get("check"),"reason":f.get("reason"),"page":f.get("page"),"evidence":f.get("evidence")} for f in audit_data.get("findings",[]) if f.get("severity")=="P0"]
    print("COMMAND_CENTER_SITE_AUDIT_P0="+json.dumps(p0,ensure_ascii=False),flush=True)
except json.JSONDecodeError:
    print("COMMAND_CENTER_SITE_AUDIT_ERROR="+(audit.stderr or audit.stdout)[-1000:],flush=True)

# Only the route-group fingerprints are printed; never expose private build paths.
try:
    import sys
    sys.path.insert(0,str(ROOT/"scripts"))
    from site_audit import audit as nav_audit, crawl as nav_crawl
    nav_dir=OUT/"nav-snapshots"
    idx=nav_crawl.crawl_disk(ROOT,nav_dir,max_pages=120)
    groups={}
    for row in idx["index"]:
        if row.get("row_class")!="HTML":continue
        blob=(nav_dir/row["snapshot"]).read_text(encoding="utf-8")
        mark=tuple(sorted(nav_audit.nav_fingerprint(blob)))
        groups.setdefault(mark,[]).append(row["www_path"])
    print("COMMAND_CENTER_NAV_GROUPS="+json.dumps([{"pages":v,"links":k} for k,v in groups.items()]),flush=True)
except Exception as exc:
    print("COMMAND_CENTER_NAV_DIAGNOSTIC_ERROR="+str(exc),flush=True)
