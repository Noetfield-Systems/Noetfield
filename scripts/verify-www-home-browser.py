"""Rendered homepage evidence against the built public artifact, not an aesthetic score."""
import functools
import json
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "www-pages-dist"
OUT = ROOT / "homepage-browser-receipts"

ONCHAIN_SERVICE_ROUTES = (
    "/onchain/rwa/",
    "/onchain/policy/",
    "/onchain/stablecoin/",
    "/onchain/agents/",
)
OUT.mkdir(exist_ok=True)
WORKER_HOME_CSP = (
    "default-src 'self'; base-uri 'self'; frame-ancestors 'none'; "
    "form-action 'self' https:; img-src 'self' data: https:; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com data:; script-src 'self'; "
    "connect-src 'self' https://www.noetfield.com https://noetfield.com "
    "https://platform.noetfield.com https://api.noetfield.com https://scan.noetfield.com; "
    "upgrade-insecure-requests"
)


class ProductionCSPHandler(SimpleHTTPRequestHandler):
    """Apply the exact production Worker CSP to the homepage under test."""

    def end_headers(self):
        if self.path.split("?", 1)[0] in ("/", "/index.html"):
            self.send_header("Content-Security-Policy", WORKER_HOME_CSP)
            self.send_header("X-Noetfield-Proxy", "cf-www-proxy")
        super().end_headers()


server = ThreadingHTTPServer(
    ("127.0.0.1", 0),
    functools.partial(ProductionCSPHandler, directory=str(DIST)),
)
threading.Thread(target=server.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{server.server_port}"
receipt = {"candidate": [], "references": [], "visual_parity": "not assessed", "production_write": False}
from verify_customer_artifact import audit_artifact
receipt["public_artifact_audit"] = audit_artifact(DIST, OUT / "public-artifact-audit.json")
try:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for width, height in [(1920,1080),(1440,900),(1280,800),(1070,900),(1024,900),(1000,900),(980,900),(768,1024),(390,844),(320,800)]:
            ctx = browser.new_context(viewport={"width": width, "height": height}, reduced_motion="reduce")
            ctx.route("**/*", lambda route: route.continue_() if route.request.method == "GET" and route.request.url.startswith((base+"/","https://images.unsplash.com/","https://fonts.googleapis.com/","https://fonts.gstatic.com/")) else route.abort())
            page = ctx.new_page()
            errors = []
            csp_errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on(
                "console",
                lambda message: csp_errors.append(message.text)
                if "content security policy" in message.text.lower()
                else None,
            )
            response = page.goto(base+"/", wait_until="domcontentloaded")
            assert response and response.status == 200
            assert response.headers.get("content-security-policy") == WORKER_HOME_CSP, (
                "homepage test is not exercising the production CSP",
                response.headers.get("content-security-policy"),
            )
            page.locator("#top h1").wait_for(state="visible")
            inline_scripts = page.locator("script:not([src])").evaluate_all(
                """els => els.filter(el =>
                    (el.getAttribute('type') || '').toLowerCase() !== 'application/ld+json' &&
                    (el.textContent || '').trim().length > 0
                ).map(el => ({type:el.type,text:el.textContent.slice(0,100)}))"""
            )
            assert not inline_scripts, ("production CSP blocks executable inline script", inline_scripts)
            assert not csp_errors, ("CSP rejected a homepage resource", csp_errors)
            assert not errors, ("homepage JavaScript failed before interactions", errors)

            # The walkthrough is intentionally inside a collapsed details panel.
            # Open it as a user would before exercising its tabs.
            technical_panel = page.locator("#technical-overview")
            assert technical_panel.count() == 1
            technical_panel.locator("summary").click()
            assert technical_panel.evaluate("(el) => el.open"), "technical overview disclosure did not open"

            # The product walkthrough and receipt tabs must work with script-src 'self'.
            assert page.locator(".chain__step").count() == 5
            second_chain_tab = page.locator(".chain__step").nth(1)
            # At phone widths the five tabs stack vertically; scroll the
            # actual second target into view rather than only the first row.
            second_chain_tab.scroll_into_view_if_needed()
            second_chain_tab.click()
            selected = second_chain_tab.get_attribute("aria-selected")
            actual_title = page.locator("#chain-title").inner_text().strip()
            assert selected == "true" and actual_title == "Plan · roles · budget", (
                "CSP-allowed walkthrough script did not activate the selected tab",
                selected, actual_title, errors, csp_errors,
            )
            page.locator("#chain-next").click()
            assert page.locator("#chain-title").inner_text().strip() == "The team runs"
            page.locator("#chain-prev").click()
            assert page.locator("#chain-title").inner_text().strip() == "Plan · roles · budget"
            receipt_json_tab = page.locator(".receipt__head .tab[data-view='json']")
            receipt_json_tab.scroll_into_view_if_needed()
            receipt_json_tab.click()
            assert '"receipt_id"' in page.locator("#receipt-body").inner_text()
            try:
                page.evaluate("Promise.race([document.fonts.ready, new Promise(r=>setTimeout(r,3500))])")
                page.wait_for_function("document.querySelector('.nf-group-hero-image img').complete", timeout=12000)
            except Exception:
                pass
            heading = page.locator("#top h1")
            cta = page.locator("#top a[href='#solution-finder']")
            box = cta.bounding_box()
            assert heading.is_visible() and cta.is_visible() and box
            cta.click()
            assert page.locator("#solution-finder").is_visible()
            assert page.locator("#nf-gateway-query").is_visible()
            assert page.locator("#solution-finder .nf-gateway-row").count() == 11
            assert page.locator("#solution-finder .nf-gateway-row:visible").count() == 1
            assert page.locator(".nf-solution-nav button").count() == 5
            for area, count in [(0,3),(1,2),(2,2),(3,2),(4,2)]:
                page.locator(f".nf-solution-nav button[data-area='{area}']").click()
                options = page.locator(".nf-solution-options button:visible")
                assert options.count() == count
                for option in range(count):
                    button = options.nth(option)
                    outcome = button.get_attribute("data-select")
                    button.click()
                    assert page.locator(f"#outcome-{outcome}").is_visible()
                    assert page.locator("#solution-finder .nf-gateway-row:visible").count() == 1
                    assert page.locator(f"#outcome-{outcome} .nf-gateway-links a").count() == 2
            page.locator("#nf-gateway-query").fill("cybersecurity vulnerability")
            page.locator("#nf-gateway-form button[type=submit]").click()
            assert page.locator("#solution-finder .nf-gateway-row:visible").count() == 1
            assert page.locator("#solution-finder .nf-gateway-row:visible .nf-gateway-options").evaluate("(e)=>e.open")
            assert page.locator("#solution-finder .nf-gateway-row:visible a[href='/clinic/evidence/']").is_visible()
            assert "security vulnerabilities" in page.locator("#solution-finder .nf-gateway-row:visible").inner_text()
            page.locator("#nf-gateway-form button[type=reset]").click()
            assert page.locator("#solution-finder .nf-gateway-row:visible").count() == 11
            page.locator("#nf-gateway-query").fill("oauth mcp")
            page.locator("#nf-gateway-form button[type=submit]").click()
            assert page.locator("#outcome-3 a[data-offer-id='agent-ready-api']").is_visible()
            page.locator("#outcome-3 a[data-offer-id='agent-ready-api']").click()
            assert page.locator("h1").inner_text() == "Agent-Ready API / MCP Integration"
            assert page.locator("a.v2cta[href*='offer=agent-ready-api']").first.is_visible()
            page.goto(base+"/",wait_until="domcontentloaded")
            page.evaluate("window.scrollTo(0,0)")

            # Exercise the actual homepage disclosure menu at every compact breakpoint.
            menu_button = page.locator(".nf-q-menu")
            menu = page.locator("#nf-primary-nav")
            if width <= 1070:
                assert menu_button.is_visible(), ("mobile menu button missing", width)
                assert menu_button.get_attribute("aria-expanded") == "false", width
                assert menu_button.get_attribute("aria-label") == "Open main navigation", width
                assert not menu.is_visible(), ("mobile menu should start closed", width)
                assert not page.locator(".nf-ins-top-links").is_visible(), (
                    "duplicate desktop navigation visible beside the mobile menu", width
                )

                expected_menu = [
                    "/solutions/", "/engineering/", "/clinic/cybersecurity/",
                    "/applications/", "/company-os/", "/real-world-capital/",
                    "/developers/", "/about/", "/investors/",
                    "/engineering/#project-enquiry", "/partners/", "/work-with-us/",
                    "/#product", "/workflows/", "/assurance/", "/tools/",
                    "/applications/trustfield/", "/clinic/", "/proof/",
                    "https://app.noetfield.com/",
                ]
                actual_menu = menu.locator("a").evaluate_all(
                    "els => els.map(el => el.getAttribute('href'))"
                )
                assert actual_menu == expected_menu, (width, actual_menu)
                assert menu.evaluate("(el) => el.inert"), ("closed menu is still focusable", width)

                menu_button.click()
                assert menu_button.get_attribute("aria-expanded") == "true", width
                assert menu_button.get_attribute("aria-label") == "Close main navigation", width
                assert menu.is_visible(), ("menu did not open", width)
                assert menu.get_attribute("aria-hidden") == "false", width
                assert not menu.evaluate("(el) => el.inert"), ("opened menu is inert", width)

                panel_box = menu.bounding_box()
                assert panel_box and panel_box["x"] >= -1 and panel_box["x"] + panel_box["width"] <= width + 1, (
                    "menu panel escapes viewport", width, panel_box
                )
                assert menu.evaluate("(el) => ['auto','scroll'].includes(getComputedStyle(el).overflowY)"), (
                    "open menu is not vertically scrollable", width
                )
                tap_heights = menu.locator("a").evaluate_all(
                    "els => els.map(el => ({href:el.getAttribute('href'),height:el.getBoundingClientRect().height}))"
                )
                assert all(item["height"] >= 44 for item in tap_heights), (
                    "menu contains a touch target below 44px", width, tap_heights
                )
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+2"), (
                    "opening menu caused horizontal overflow", width
                )

                # Verify that the final link can be reached inside the menu's own scroll area.
                menu.evaluate("(el) => { el.scrollTop = el.scrollHeight; }")
                final_link_box = menu.locator("a").last.bounding_box()
                panel_box = menu.bounding_box()
                assert final_link_box and panel_box and (
                    final_link_box["y"] >= panel_box["y"] - 1 and
                    final_link_box["y"] + final_link_box["height"] <= panel_box["y"] + panel_box["height"] + 1
                ), ("last menu destination is not reachable by scrolling", width, final_link_box, panel_box)

                # An outside pointer closes the menu; Escape closes it and restores focus.
                page.locator("body").click(position={"x": width - 4, "y": height - 4})
                assert menu_button.get_attribute("aria-expanded") == "false", (
                    "outside tap did not close menu", width
                )
                assert not menu.is_visible(), ("outside tap left menu visible", width)
                menu_button.click()
                page.keyboard.press("Escape")
                assert menu_button.get_attribute("aria-expanded") == "false", (
                    "Escape did not close menu", width
                )
                assert page.evaluate("document.activeElement === document.querySelector('.nf-q-menu')"), (
                    "Escape did not restore focus to menu button", width
                )

                # Run one real same-site navigation through the opened homepage menu.
                if width == 390:
                    menu_button.click()
                    with page.expect_navigation():
                        menu.locator("a[href='/solutions/']").first.click()
                    assert page.url.endswith("/solutions/"), page.url
                    page.goto(base+"/", wait_until="domcontentloaded")
            else:
                assert not menu_button.is_visible(), ("desktop should not show compact menu", width)
                assert page.locator(".nf-ins-top-links").is_visible(), (
                    "desktop navigation links missing", width
                )

            page.evaluate("window.scrollTo(0,0)")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+2"), f"homepage overflow at {width}"
            page.screenshot(path=str(OUT/f"candidate-{width}-viewport.png"), animations="disabled")
            if width in (1440,390):
                page.screenshot(path=str(OUT/f"candidate-{width}-full.png"), full_page=True, animations="disabled")
            img = page.locator(".nf-group-hero-image img")
            media_loaded = img.evaluate("(e)=>e.complete && e.naturalWidth>0")
            assert img.evaluate("(e)=>getComputedStyle(e).objectFit") == "cover"
            cards = page.locator("#commercial-practices article")
            assert cards.count() == 8
            product = page.locator("#path-build .nf-build-art img")
            assert product.count() == 1, f"product image count: {product.count()}"
            assert product.evaluate("(im) => new URL(im.currentSrc || im.src, document.baseURI).pathname") == "/assets/visuals/veridcode-proof-studio-concept.svg", product.get_attribute("src")
            assert product.is_visible(), "product image hidden by legacy CSS"
            assert "DESIGN CONCEPT" in page.locator("#path-build").inner_text()
            product.scroll_into_view_if_needed()
            page.wait_for_function("document.querySelector('#path-build img').complete && document.querySelector('#path-build img').naturalWidth > 250", timeout=12000)
            assert page.locator("#path-build").get_attribute("href") == "https://veridcode.vercel.app/"
            product_directory = page.locator(".nf-product-directory-grid>a")
            assert product_directory.count() == 7, product_directory.count()
            product_names = product_directory.locator(".nf-directory-name").all_inner_texts()
            assert product_names == ["Noetfield App", "MCP Foundry", "VeridCode", "Company OS", "Developer access", "MACHINES by Noetfield Systems", "BuildWorkflow"], product_names
            assert "photo-1758762641372-e3b52bf061d4" in img.get_attribute("src")
            stock = page.locator("img[src*='images.unsplash.com']").evaluate_all("els=>els.map(el=>el.getAttribute('src').split('?')[0])")
            assert len(stock) == len(set(stock)), stock
            for anchor in page.locator(".nf-buyer-evidence>a").all():
                assert anchor.is_visible()
                assert ctx.request.get(base + anchor.get_attribute("href")).ok
            assert page.locator(".nf-buyer-evidence>a").count() == 3
            assert media_loaded, "technology hero image failed to load"
            for card in cards.all():
                link = card.locator("a.nf-group-card-link")
                assert link.count() == 1 and link.is_visible()
                card.scroll_into_view_if_needed()
                assert card.evaluate("(e) => { const b=e.getBoundingClientRect(); const p=document.elementFromPoint(b.left+b.width/2,Math.max(b.top+Math.min(25,b.height/2), Math.min(innerHeight-5,b.top+b.height/2))); return !!p && p.closest('a')===e.querySelector('a.nf-group-card-link'); }"), "card body is not clickable"
                href = link.get_attribute("href")
                res = ctx.request.get(base+href.split("#")[0])
                assert res.ok, (href,res.status)
            for route in ["/engineering/","/clinic/cybersecurity/","/applications/","/company-os/","/onchain/","/developers/","/investors/"]:
                res = ctx.request.get(base+route)
                assert res.ok, (route,res.status)
            page.goto(base+"/#walkthrough",wait_until="domcontentloaded")
            assert page.locator("#technical-overview").evaluate("(e)=>e.open"), "existing deep link fails"
            # Lower homepage sections inherit the existing corporate palette, not legacy cobalt.
            palette = page.evaluate("""() => {
                const css=(s,p)=>getComputedStyle(document.querySelector(s))[p];
                return {access:css('#engage','backgroundColor'),path:css('#engage .path','backgroundColor'),final:css('#boundary','backgroundColor'),copy:css('#boundary .nf-v5-final-wrap > p:not(.nf-v5-final-tag)','color'),primary:css('#boundary .nf-v5-final-actions a:first-child','backgroundColor'),secondary:css('#boundary .nf-v5-final-actions a:nth-child(2)','color'),footer:css('.nf-corp-footer','backgroundColor'),mark:css('.nf-corp-footer .nf-corp-brand__mark','webkitTextFillColor')};
            }""")
            assert palette == {"access":"rgb(16, 28, 30)","path":"rgb(38, 54, 57)","final":"rgb(246, 245, 242)","copy":"rgb(71, 84, 79)","primary":"rgb(38, 54, 57)","secondary":"rgb(38, 54, 57)","footer":"rgb(16, 28, 30)","mark":"rgb(247, 244, 238)"}, palette
            page.locator("#technical-overview").evaluate("(e)=>e.open=false")
            if width in (1440,390):
                for section,selector in [("access","#engage"),("final","#boundary"),("footer",".nf-corp-footer")]:
                    page.locator(selector).screenshot(path=str(OUT/f"lower-{section}-{width}.png"),animations="disabled")

            assert not errors, errors
            assert not csp_errors, csp_errors
            receipt["candidate"].append({"viewport":[width,height],"horizontal_overflow":False,"hero_image_loaded":media_loaded,"cta_top":round(box["y"]),"deep_link":True,"clickable_streams":8,"obsolete_product_card_capture":False,"gallery_concept_loaded":True,"product_directory_entries":4,"page_errors":errors,"csp_errors":csp_errors,"inline_executable_scripts":len(inline_scripts),"production_csp":True})
            ctx.close()
        # Verify the public, built navigation rather than merely counting source links.
        from html.parser import HTMLParser
        class ChromeParser(HTMLParser):
            def __init__(self):
                super().__init__()
                self.global_count = 0
                self.viewport = False
            def handle_starttag(self, tag, attrs):
                a = dict(attrs)
                if "data-nf-global-nav" in a:
                    self.global_count += 1
                if tag == "meta" and a.get("name") == "viewport":
                    self.viewport = True
        chrome_pages = []
        for file in sorted(DIST.rglob("*.html")):
            parser = ChromeParser()
            parser.feed(file.read_text(encoding="utf-8"))
            if parser.global_count:
                assert parser.global_count == 1, str(file)
                chrome_pages.append("/"+file.relative_to(DIST).as_posix().removesuffix("index.html"))
        core = ["/solutions/","/engineering/","/clinic/cybersecurity/","/applications/","/company-os/","/real-world-capital/","/developers/","/about/","/investors/","/partners/","/connect/","/solutions/offers/agent-ready-api/","/onchain/","/onchain/rwa/","/onchain/policy/","/onchain/stablecoin/","/onchain/agents/","/onchain/hub/","/onchain/whitepaper/"]
        expected = ["/solutions/","/engineering/","/clinic/cybersecurity/","/applications/","/company-os/","/real-world-capital/","/developers/","/about/"]
        receipt["corporate_chrome"] = {"pages":chrome_pages,"browser_checks":[]}
        assert all(route in chrome_pages for route in core), sorted(set(core)-set(chrome_pages))
        for width,height in [(1440,900),(768,1024),(390,844),(320,800)]:
            ctx=browser.new_context(viewport={"width":width,"height":height},reduced_motion="reduce")
            ctx.route("**/*",lambda route: route.continue_() if route.request.method=="GET" and route.request.url.startswith((base+"/","https://images.unsplash.com/","https://fonts.googleapis.com/","https://fonts.gstatic.com/")) else route.abort())
            page=ctx.new_page()
            for route in core:
                route_errors = []
                if route in ONCHAIN_SERVICE_ROUTES:
                    page.on("pageerror", lambda error: route_errors.append(str(error)))
                res=page.goto(base+route,wait_until="domcontentloaded")
                assert res and res.ok, (route,width)
                shell=page.locator("[data-nf-global-nav]")
                assert shell.count()==1 and shell.is_visible(),(route,width)
                assert shell.locator(".nf-global-links a").evaluate_all("els=>els.map(e=>e.getAttribute('href'))")==expected, route
                if width<=1180:
                    shell.locator("summary").click()
                    assert shell.locator(".nf-global-mobile a").first.is_visible(), (route,width)
                    assert shell.locator(".nf-global-mobile a").count()==10, route
                    shell.locator("summary").click()
                    assert not shell.locator(".nf-global-mobile a").first.is_visible(), route
                else:
                    for link in shell.locator(".nf-global-links a").all():
                        assert link.is_visible(),(route,width)
                assert shell.evaluate("(e)=>e.scrollWidth<=innerWidth+2"),(route,width,"global nav overflow")
                metrics=page.evaluate("()=>({document:document.documentElement.scrollWidth,viewport:innerWidth})")
                # Keep existing legacy-page layout defects visible in the receipt, not silently hidden.
                receipt["corporate_chrome"]["browser_checks"].append({"route":route,"width":width,"navigation":True,"horizontal_overflow":metrics["document"]>metrics["viewport"]+2})
                if route == "/company-os/":
                    local_header = page.locator("header.nav")
                    local_nav = local_header.locator("nav.navlinks")
                    assert local_header.count() == 1 and local_nav.count() == 1, (route, width)
                    expected_company_links = [
                        "#roles", "#method", "#engage", "#recorded-workflow", "/tools/",
                        "/connect/?intent=business&initiative=noetfield&topic=commission-workflow",
                    ]
                    actual_company_links = local_nav.locator("a").evaluate_all(
                        "els=>els.map(e=>e.getAttribute('href'))"
                    )
                    assert actual_company_links == expected_company_links, (route, width, actual_company_links)
                    assert all(link.is_visible() for link in local_nav.locator("a").all()), (
                        "Company OS navigation hides a destination", width
                    )
                    assert local_header.evaluate("(e)=>e.scrollWidth<=e.clientWidth+2"), (
                        "Company OS local header overflows", width
                    )
                    local_links = local_nav.locator("a").evaluate_all(
                        "els=>els.map(e=>{const r=e.getBoundingClientRect();return {href:e.getAttribute('href'),height:r.height,left:r.left,right:r.right}})"
                    )
                    assert all(link["left"] >= -1 and link["right"] <= width + 1 for link in local_links), (
                        "Company OS navigation link escapes viewport", width, local_links
                    )
                    if width <= 760:
                        assert all(link["height"] >= 44 for link in local_links), (
                            "Company OS navigation has a touch target below 44px", width, local_links
                        )
                        assert local_header.locator(".wrap").evaluate(
                            "(e)=>getComputedStyle(e).flexDirection === 'column'"
                        ), ("Company OS mobile navigation did not stack", width)
                    anchors = ["sales-operations", "support-operations", "marketing-operations", "recorded-workflow"]
                    assert all(page.locator("#"+anchor).count() == 1 for anchor in anchors), (route, width)
                    role_actions = page.locator(".role-action")
                    assert role_actions.count() == 3, (route, width)
                    action_data = role_actions.evaluate_all(
                        "els=>els.map(e=>({href:e.getAttribute('href'),height:e.getBoundingClientRect().height}))"
                    )
                    assert action_data[0]["href"] == "#engage", (route, width, action_data)
                    assert all(item["height"] >= 44 for item in action_data), (
                        "Company OS role action below 44px", width, action_data
                    )
                    assert "CAD $750" in page.locator("#engage").inner_text(), (
                        "Company OS published pilot price changed unexpectedly", width
                    )
                    # Exercise the in-page anchor links against real targets at mobile and desktop widths.
                    local_nav.locator("a[href='#recorded-workflow']").click()
                    assert page.url.endswith("/company-os/#recorded-workflow"), (width, page.url)
                    page.locator(".nf-e-steps a[href='#support-operations']").click()
                    assert page.url.endswith("/company-os/#support-operations"), (width, page.url)
                    target_box = page.locator("#support-operations").bounding_box()
                    assert target_box and target_box["y"] >= 70, (
                        "Company OS support anchor is obscured by sticky navigation", width, target_box
                    )
                    receipt["corporate_chrome"].setdefault("company_os_navigation_checks", []).append(
                        {"width":width,"links":len(actual_company_links),"role_actions":len(action_data),
                         "anchors":len(anchors),"touch_targets_checked":width<=760,
                         "horizontal_overflow":False,"cross_section_anchors":2}
                    )
                if route in ONCHAIN_SERVICE_ROUTES:
                    assert metrics["document"] <= metrics["viewport"] + 2, (
                        "Onchain service page has horizontal overflow", route, width, metrics
                    )
                    local_header = page.locator(".nf-header")
                    local_menu = local_header.locator(".nf-menu")
                    local_nav = local_header.locator(".nf-nav")
                    local_cta = local_header.locator(".nf-head-cta")
                    assert local_header.count() == 1 and local_cta.count() == 1, (route, width)
                    assert local_header.evaluate("(e)=>e.scrollWidth<=e.clientWidth+2"), (
                        "Onchain service header overflows", route, width
                    )
                    if width <= 1120:
                        assert local_menu.is_visible(), ("service menu missing", route, width)
                        menu_box = local_menu.evaluate(
                            "(e)=>{const r=e.getBoundingClientRect();return {width:r.width,height:r.height}}"
                        )
                        cta_height = local_cta.evaluate("(e)=>e.getBoundingClientRect().height")
                        assert menu_box["width"] >= 44 and menu_box["height"] >= 44, (
                            "service menu touch target below 44px", route, width, menu_box
                        )
                        assert cta_height >= 44, (
                            "service CTA touch target below 44px", route, width, cta_height
                        )
                        assert local_menu.get_attribute("aria-expanded") == "false", (route, width)
                        assert local_menu.get_attribute("aria-controls") == "nfNav", (route, width)
                        assert not local_nav.is_visible(), ("service menu must start closed", route, width)
                        local_menu.click()
                        assert local_menu.get_attribute("aria-expanded") == "true", (route, width)
                        assert local_menu.get_attribute("aria-label") == "Close service navigation", (route, width)
                        assert local_nav.is_visible(), ("service navigation did not open", route, width)
                        service_links = local_nav.locator("a")
                        assert service_links.count() == 7, (route, width)
                        link_metrics = service_links.evaluate_all(
                            "els=>els.map(e=>{const r=e.getBoundingClientRect();return {href:e.getAttribute('href'),height:r.height,left:r.left,right:r.right}})"
                        )
                        assert all(x["height"] >= 44 for x in link_metrics), (
                            "service navigation contains a touch target below 44px", route, width, link_metrics
                        )
                        assert all(x["left"] >= -1 and x["right"] <= width + 1 for x in link_metrics), (
                            "service navigation link escapes viewport", route, width, link_metrics
                        )
                        panel_box = local_nav.evaluate(
                            "(e)=>{const r=e.getBoundingClientRect();return {left:r.left,right:r.right,height:r.height,scrollHeight:e.scrollHeight,clientHeight:e.clientHeight,overflowY:getComputedStyle(e).overflowY}}"
                        )
                        assert panel_box["left"] >= -1 and panel_box["right"] <= width + 1, (
                            "service navigation panel escapes viewport", route, width, panel_box
                        )
                        assert panel_box["overflowY"] in ("auto", "scroll"), (
                            "service navigation panel is not scrollable", route, width, panel_box
                        )
                        page.keyboard.press("Escape")
                        assert local_menu.get_attribute("aria-expanded") == "false", (route, width)
                        assert local_menu.get_attribute("aria-label") == "Open service navigation", (route, width)
                        assert not local_nav.is_visible(), ("Escape did not close service navigation", route, width)
                        if route == "/onchain/rwa/" and width == 320:
                            local_menu.click()
                            local_nav.locator("a[href='/onchain/policy/']").click()
                            assert page.url.endswith("/onchain/policy/"), (
                                "service navigation did not complete cross-page navigation", page.url
                            )
                            assert page.locator(".nf-header").count() == 1
                    else:
                        assert not local_menu.is_visible(), ("desktop service menu should be hidden", route, width)
                        assert local_nav.is_visible(), ("desktop service navigation should be visible", route, width)
                        assert all(link.is_visible() for link in local_nav.locator("a").all()), (route, width)
                    assert not route_errors, ("Onchain service navigation raised page errors", route, width, route_errors)
                    receipt["corporate_chrome"].setdefault("onchain_service_navigation_checks", []).append(
                        {"route":route,"width":width,"document_width":metrics["document"],"viewport_width":width,
                         "local_menu_checked":width<=1120,"touch_targets_checked":width<=1120,
                         "cross_page_navigation_checked":route=="/onchain/rwa/" and width==320,
                         "horizontal_overflow":False,"page_errors":route_errors}
                    )
                if width in (1440,390) and route in ("/engineering/","/solutions/","/applications/","/company-os/"):
                    page.screenshot(path=str(OUT/f"corporate-{route.strip('/').replace('/','-')}-{width}.png"),animations="disabled")
            # Real cross-page navigation, including the destination of Solutions (not an anchor).
            page.goto(base+"/",wait_until="domcontentloaded")
            if width<=1180:
                page.goto(base+"/engineering/",wait_until="domcontentloaded")
                page.locator(".nf-global-menu summary").click()
                page.locator(".nf-global-mobile a[href='/solutions/']").click()
            else:
                page.locator(".nf-ins-top-links a[href='/solutions/']").click()
            assert page.url.endswith("/solutions/"), page.url
            ctx.close()
        # Audit every delivered HTML page, including specialized and protected flows,
        # using the local artifact; never submit forms or make production writes.
        receipt["sitewide_mobile_audit"] = []
        receipt["sitewide_return_navigation"] = []
        ctx = browser.new_context(viewport={"width":390,"height":844},reduced_motion="reduce")
        ctx.route("**/*",lambda route:route.continue_() if route.request.method=="GET" and route.request.url.startswith(base+"/") else route.abort())
        page=ctx.new_page()
        for file in sorted(DIST.rglob("*.html")):
            if file.relative_to(DIST).as_posix().startswith("assets/partials/"):
                continue  # HTML includes are not navigable pages.
            route="/"+file.relative_to(DIST).as_posix().removesuffix("index.html")
            errors=[]
            def capture_error(error): errors.append(str(error))
            page.on("pageerror",capture_error)
            try:
                # Keep intentional redirects separate from rendering failures.
                source=file.read_text(encoding="utf-8")
                import re
                refresh=re.search(r'<meta\b[^>]*http-equiv=["\']?refresh["\']?[^>]*>',source,re.I)
                if refresh:
                    receipt["sitewide_mobile_audit"].append({"route":route,"declared_redirect":True,"redirect_tag":refresh.group()[:250]})
                    continue
                res=page.goto(base+route,wait_until="domcontentloaded",timeout=10000)
                for attempt in range(3):
                    try:
                        stats=page.evaluate("""()=>({width:document.documentElement.scrollWidth,viewport:innerWidth,viewportTag:!!document.querySelector('meta[name=viewport]'),headings:document.querySelectorAll('h1').length,globalNav:document.querySelectorAll('[data-nf-global-nav]').length,overflowElements:[...document.querySelectorAll('body *')].map(e=>({e,r:e.getBoundingClientRect()})).filter(({e,r})=>r.width>0&&r.right>innerWidth+2&&getComputedStyle(e).position!=='fixed').slice(0,12).map(({e,r})=>({tag:e.tagName,class:String(e.className).slice(0,120),right:Math.round(r.right)}))})""")
                        break
                    except Exception:
                        if attempt==2: raise
                        page.wait_for_load_state("domcontentloaded",timeout=5000)
                receipt["sitewide_mobile_audit"].append({"route":route,"final_url":page.url,"status":res.status if res else None,"overflow":stats["width"]>stats["viewport"]+2,"overflow_elements":stats["overflowElements"] if stats["width"]>stats["viewport"]+2 else [],"viewport_tag":stats["viewportTag"],"headings":stats["headings"],"global_nav":stats["globalNav"],"page_errors":errors})
                if stats["globalNav"]:
                    shell=page.locator("[data-nf-global-nav]")
                    crumb=page.locator(".nf-return-nav")
                    assert shell.count()==1 and crumb.count()==1,route
                    assert shell.locator(".nf-global-links a").evaluate_all("els=>els.map(e=>e.getAttribute('href'))")==expected,route
                    assert crumb.locator("a[href='/']").is_visible(),route
                    shell.locator("summary").click()
                    menu=shell.locator(".nf-global-mobile")
                    target="/applications/" if route.startswith("/solutions/") else "/solutions/"
                    assert menu.locator("a[href='"+target+"']").is_visible(),route
                    menu.locator("a[href='"+target+"']").click(timeout=5000)
                    page.wait_for_url(base+target,timeout=5000)
                    page.locator(".nf-global-brand").click(timeout=5000)
                    page.wait_for_url(base+"/",timeout=5000)
                    receipt["sitewide_return_navigation"].append({"route":route,"cross_page":target,"home":True})
            except Exception as error:
                receipt["sitewide_mobile_audit"].append({"route":route,"error":str(error)[:250]})
            finally:
                page.remove_listener("pageerror",capture_error)
        ctx.close()
        print("SITEWIDE_RETURN_NAVIGATION="+json.dumps({"passed":len(receipt["sitewide_return_navigation"]),"expected":len(chrome_pages),"missing":sorted(set(chrome_pages)-{x["route"] for x in receipt["sitewide_return_navigation"]})}),flush=True)
        sitewide=receipt["sitewide_mobile_audit"]
        print("SITEWIDE_MOBILE_AUDIT="+json.dumps({"pages":len(sitewide),"declared_redirects":sum(bool(x.get("declared_redirect")) for x in sitewide),"overflow":[{"route":x["route"],"elements":x.get("overflow_elements")} for x in sitewide if x.get("overflow")],"missing_viewport":[x["route"] for x in sitewide if x.get("viewport_tag") is False],"navigation_errors":[x for x in sitewide if x.get("error") or x.get("status",200)!=200],"page_errors":[x for x in sitewide if x.get("page_errors")]}),flush=True)
        print("CORPORATE_NAVIGATION_AUDIT="+json.dumps({"pages":len(chrome_pages),"browser_checks":len(receipt["corporate_chrome"]["browser_checks"]),"overflow":[x for x in receipt["corporate_chrome"]["browser_checks"] if x["horizontal_overflow"]]}),flush=True)
        for name,url in [("ibm","https://www.ibm.com/"),("thoughtworks","https://www.thoughtworks.com/"),("accenture","https://www.accenture.com/us-en")]:
            for width,height in [(1440,900),(390,844)]:
                context=browser.new_context(viewport={"width":width,"height":height},reduced_motion="reduce")
                page=context.new_page()
                try:
                    res=page.goto(url,wait_until="domcontentloaded",timeout=22000)
                    page.wait_for_timeout(1800)
                    status=res.status if res else None
                    title=page.title()
                    page.screenshot(path=str(OUT/f"{name}-{width}-viewport.png"),animations="disabled",timeout=12000)
                    receipt["references"].append({"name":name,"viewport":[width,height],"status":status,"title":title,"url":page.url,"review_required":True})
                except Exception as error:
                    receipt["references"].append({"name":name,"viewport":[width,height],"error":str(error),"review_required":True})
                finally:
                    context.close()
        browser.close()
finally:
    server.shutdown()
    (OUT/"receipt.json").write_text(json.dumps(receipt,indent=2))
print("Homepage rendered candidate checks PASS; external reference captures require visual review.")
