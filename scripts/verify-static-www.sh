#!/usr/bin/env bash
# Offline static www checks — no dev server required.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

fail=0
ok() { echo "OK   verify-static-www: $1"; }
bad() { echo "FAIL verify-static-www: $1" >&2; fail=1; }

check_file() {
  local label="$1" file="$2"
  shift 2
  [[ -f "$file" ]] || { bad "$label — missing $file"; return; }
  local missing=0 needle
  for needle in "$@"; do
    if ! grep -qF "$needle" "$file"; then
      echo "     missing in $file: $needle" >&2
      missing=1
    fi
  done
  [[ "$missing" -eq 0 ]] && ok "$label" || bad "$label"
}

check_absent() {
  local label="$1" file="$2"
  shift 2
  [[ -f "$file" ]] || { bad "$label — missing $file"; return; }
  local present=0 needle
  for needle in "$@"; do
    if grep -qF "$needle" "$file"; then
      echo "     unexpectedly present in $file: $needle" >&2
      present=1
    fi
  done
  [[ "$present" -eq 0 ]] && ok "$label" || bad "$label"
}

# NOETFIELD_DOMAIN_CANONICAL_V2 protected corporate surfaces.
check_file "protected corporate homepage" index.html \
  '<title>Noetfield | AI Software & Business Automation for Companies</title>' \
  '<link rel="canonical" href="https://www.noetfield.com/" />' \
  '<body class="nf-corp nf-home nf-editorial nf-e-home">' '<main id="main">' \
  '/assets/noetfield-corporate-v1.css?v=5' \
  'nf-corp-header' 'nf-corp-footer' 'nf-corp-nav' \
  'SOFTWARE CREATION · REAL SOURCE · INDEPENDENT EVIDENCE' \
  'Build, inspect, improve and publish with Noetfield.' \
  'APP ACCESS · ALPHA' \
  'Make your next move operational.' \
  '/assets/product/app-teach/teach-workspace-overview.jpg' \
  'Explore Products' \
  'DELIVERY PATH · STEP THROUGH' \
  'SAMPLE ARTIFACT · SHAPE ONLY' 'NO INVENTED SHAS OR PASS CLAIMS' \
  'a receipt is not certification' \
  'Governed replacement' 'Claims-boundary correction' \
  'TrustField' 'href="https://trustfield.ca/"' 'NOETFIELD PRODUCT · PHASE A' \
  'human decision authority' \
  'href="/contact/"' 'Open Noetfield App' \
  'TRY THE CURRENT APP' 'REQUEST A SOFTWARE BUILD' 'EXAMINE A VERIFIED RUN' \
  'nf-button nf-button--primary' 'nf-button nf-button--secondary' \
  'nf-corp-section' 'nf-corp-hero' \
  'family=Newsreader' 'family=DM+Mono' \
  'href="/system/"' 'href="/applications/"' 'href="/about/"' 'href="/proof/"' \
  'href="/public-interest/"' 'href="/workflows/"' 'href="/developers/"' \
  'href="/motors/"' 'href="/assurance/"' 'href="/applications/trustfield/"' \
  'https://app.noetfield.com/' \
  '/assets/noetfield-home-v2.css'
# P0 customer-facing language: three buying paths and wallet-free community intake.
check_file "market-language homepage and primary navigation" index.html \
  'Software and AI systems' 'for real business work.' 'business owners, operators and product teams' 'href="/solutions/"' \
  'Build Software with AI' 'Automate Your Business' \
  'Real-World Assets &amp; Digital Capital' \
  'href="/community/"' 'Open the AI Software Builder' \
  'Join Early Access' 'AI Business Operations' 'Digital Asset Services'
check_file "market-language early access: real intake" community/index.html \
  'href="https://app.noetfield.com/"' \
  'href="/company-os/"' 'href="/real-world-capital/"' \
  'name="consent" type="checkbox" required' \
  'data-nf-intake-form' 'data-intake-vector="founding-community"' \
  '/assets/noetfield-intake-core.js?v=42' \
  '/assets/noetfield-forms.js?v=42' \
  'Free to join' 'Sign up with email' 'Choose your interests' \
  'Share your interests with Noetfield' \
  'href="/privacy/"'
check_absent "no fictional community conversions" community/index.html \
  'free guaranteed airdrop' 'guaranteed token allocation' \
  'already joined thousands' 'instant account creation'
check_absent "early access does not foreground negative claims" community/index.html \
  'No guaranteed invitation or token' 'No external customers' \
  'No wallet connection, payment or token allocation.'

# Wave 1: Real-World Capital must be a usable buyer entry, not another deck.
# Deposit is scope-approved only; the free enquiry must persist via the shared intake.
check_file "Real-World Capital customer journey" real-world-capital/index.html \
  '<link rel="canonical" href="https://www.noetfield.com/real-world-capital/">' \
  '<h1 id="capital-title">Real assets.' \
  'FOR OWNERS & ORIGINATORS' 'FOR BUYERS & CAPITAL PROVIDERS' \
  'data-select-capital-track="rwa-private-credit"' \
  'data-select-capital-track="business-acquisition"' \
  'data-nf-intake-form' 'data-intake-vector="onchain-project"' \
  '/assets/noetfield-intake-core.js?v=42' '/assets/noetfield-forms.js?v=42' \
  'https://scan.noetfield.com/rwa-clinic/' \
  'https://buy.stripe.com/7sY6oI3iUaa06qmcDi1Nu0h' \
  'Pay the deposit after both parties confirm the written scope and deliverables.' \
  '/privacy/' 'technical assessment' 'not securities approval'
check_absent "capital landing has no unsupported commercial promises" real-world-capital/index.html \
  'Guaranteed returns' 'regulator approved' 'licensed exchange' '100% tokenized ownership' \
  'real customers served' 'million in assets managed'
check_absent "RWA sales copy does not broadcast internal stages" real-world-capital/index.html \
  'not evidence of external customer revenue' 'no duplicate customer database' \
  'speculative pool or invented partner network'

check_file "verification commercial intake is real and scoped" assurance/index.html \
  'Request a Verification Pilot' '/connect/?type=business&amp;initiative=noetfield&amp;offer=verification-pilot&amp;source=assurance' \
  'portable, third-party Acceptance Gateway API/SDK' 'no external interoperability or independent security certification is claimed'
check_file "customer offer links are safely routed" assets/noetfield-connect-v3.js \
  '"verification-pilot"' '"software-build"' '"rwa-sprint"' 'sourceContext.value="Offered service: "'
check_file "corporate software-project conversion" index.html \
  'REQUEST A SOFTWARE BUILD' 'offer=software-build' 'AI Workflow Automation'

check_absent "protected homepage has no stale TrustField product framing" index.html \
  'validation vertical' 'LIVE PRODUCT' 'SourceB' \
  'nf-sourcea-xlink' 'Ops Health Audit' 'Also from Noetfield Systems'
check_absent "protected homepage has no private or unsupported conversion" index.html \
  'nfLiveProofHero' 'nfInvestorForm' 'href="/workspace/' 'href="/invest/"' 'Invest in Noetfield' \
  'Trust Brief' 'Copilot Governance Pack'

check_file "protected ecosystem and investor surface" investors/index.html \
  '<title>Investors / Ecosystem — Noetfield Systems</title>' \
  '<link rel="canonical" href="https://www.noetfield.com/investors/" />' \
  'For seed investors and strategic partners' 'The AI company layer' \
  'opportunities for partners across software' \
  'TrustField' 'Noetfield Systems Inc. product' 'technical evidence' \
  'href="/contact/?topic=program-funding"' 'href="/proof/"' \
  'href="/proof/claims-boundary-correction/"'
check_absent "protected investors hub has no embedded intake" investors/index.html \
  'nfInvestorForm' 'data-nf-intake-form' 'noetfield-intake-core.js' 'href="/workspace/' \
  'SourceB' 'validation vertical developed and operated'

check_file "research trader reads its totals rather than asserting them" research-trader/index.html \
  '<link rel="canonical" href="https://www.noetfield.com/research-trader/" />' \
  '<h1 id="rt-title">An agent that mostly says no</h1>' \
  '/api/research-trader/state' \
  'data-rt="cyclesRun"' 'data-rt="spendUsd"' \
  'rt-live__fallback' \
  'This copy of the page does not state them' \
  'nf-motor-architecture' 'nf-corp-table' 'nf-motor-receipt' \
  'NON_POSITIVE_OR_NON_FINITE_LEVEL' 'LOW_REWARD_RISK' 'MODE_NOT_ALLOWED' \
  'RESEARCH_ONLY' \
  'nf-corp-header' 'nf-corp-footer'

# The page argues that its numbers are checkable. A running total baked into the
# markup is the exact failure that argument forbids: it is true on the day it
# ships and false the next morning, with nothing on the page to say so. These
# were the literal sentences that did it, and the schedule that was an hour out.
check_absent "research trader states no frozen running total" research-trader/index.html \
  'As of 7 August 2026, across eight daily cycles' \
  'none of the seven cleared the risk gate' \
  'A gate that has passed nothing yet' \
  'Every morning at seven' \
  'at 07:00 Vancouver time' \
  'workers.dev/" rel="noopener noreferrer">Open the live brief'

check_file "protected proof truth boundaries" proof/index.html \
  '<title>Evidence register — Noetfield Systems</title>' \
  '<link rel="canonical" href="https://www.noetfield.com/proof/" />' \
  '<h1 id="proof-title">Evidence register</h1>' \
  'Governed replacement demonstration' \
  'Claims-boundary correction' \
  'href="/proof/claims-boundary-correction/"' \
  'Does not prove' 'Supersedes' \
  'nf-corp-header' 'nf-corp-footer' 'nf-evidence-register'

check_file "protected enterprise commercial surface" enterprise/index.html \
  '<title>Legacy commercial lane — Enterprise — Noetfield</title>' \
  '<meta name="robots" content="noindex,nofollow" />' \
  'nf-legacy-lane-banner' \
  '<link rel="canonical" href="https://www.noetfield.com/enterprise/" />' \
  '<h1 class="nf-hero-h1--wide">Governed AI operations—from sandbox receipt to board-ready proof.</h1>' \
  'noetfield-shell.js?v=42' 'Apply for pilot' 'Request Trust Brief' 'Start sandbox' \
  'No custody rails' 'not company certification'

check_file "historical v42 expectations archived" \
  tests/fixtures/www/historical-v42-protected-surface-expectations.json \
  'historical-v42-protected-surface-expectations-v1' \
  'homepage intelligence-first' 'investors async intake' 'investors honesty' \
  'noetfield-www.css?v=42' 'nfInvestorForm' 'Shipped today'

check_file "AI Motor category definition and engagement stay public" motors/index.html \
  '<title>AI Motors — How a run is allowed</title>' \
  '<link rel="canonical" href="https://www.noetfield.com/motors/" />' \
  'How a run is allowed' \
  'A Noetfield Motor runs only the work that was already allowed' \
  'A separate check judges the result' \
  'The Motor does not invent goals. It does not mark its own homework.' \
  'A Motor is defined by what it does when execution should not continue.' \
  'Harness · model &amp; agent routing' 'Verifier · judgment' 'Recovery' 'Evidence record' \
  'href="/contact/?topic=governed-motor"' '/assets/noetfield-corporate-v1.css?v=5'
check_absent "public Motor page has no private workspace or obsolete category framing" motors/index.html \
  'href="/workspace/onboarding"' 'href="/workspace/cognitive-dashboard"' \
  'href="/workspace/workspace"' 'Motor &amp; Custom Workflow' 'Custom GPT motor setup' \
  'Tesla' 'Tesla-class' 'governs and executes the whole system' 'governs the environment' \
  'many models, engines, agents, runways and workflows inside one Motor' \
  'many engines inside'
check_absent "homepage has no Tesla-class car analogy or whole-system Motor framing" index.html \
  'Verified operational outcome' \
  'Tesla' 'Tesla-class' 'like a Tesla' \
  'governed execution systems that coordinate' \
  'governs and executes the whole system' \
  'records the operational system'

check_file "private invest route contract" invest/index.html \
  '<meta name="robots" content="noindex,nofollow" />' \
  'For verified investors only. Not a public offer.' \
  'Investor workflow product' 'Public information about evidence-based diligence workflows.' \
  '/assets/noetfield-invest-auth-v1.js?v=3'
check_file "private invest Pages access control" 'functions/invest/[[path]].js' \
  'nf_invest_token' 'verifyAccessToken(token, env)' 'return redirectSignIn(request);' \
  'headers.set("Cache-Control", "private, no-store")'
check_file "private invest session issuance" api/auth/invest-session.js \
  'verifyAccessToken(token)' 'nf_invest_token=${encodeURIComponent(token)}' \
  'Path=/invest; HttpOnly; Secure; SameSite=Lax; Max-Age=3600'
check_file "private invest browser config is server-rendered" api/auth/invest-config.js \
  'Cache-Control", "private, no-store' 'X-Robots-Tag", "noindex, nofollow' \
  'process.env.SUPABASE_URL' 'process.env.SUPABASE_ANON_KEY'
check_file "invest auth loads no-store runtime config" assets/noetfield-invest-auth-v1.js \
  'const CONFIG_URL = "/api/auth/invest-config";'
check_absent "private invest has no unsigned boolean bypass" 'functions/invest/[[path]].js' \
  'nf_invest_auth=1'
check_absent "public investor workflow is informational, not an offering" investor-workflows/index.html \
  'public securities offering' 'buy shares' 'purchase equity' 'subscribe for shares'
check_file "public investor workflow uses scoped enquiry paths" investor-workflows/index.html \
  'href="/contact/?topic=investor-audit"' \
  'href="/contact/?topic=investor-diligence"' \
  'href="/contact/?topic=investor-workflow"' \
  'Diligence Runway' \
  'href="/runways/"'
check_absent "recovered investor workflow has no workspace conversion" investor-workflows/index.html \
  'href="/workspace/'
check_file "frontier prototype uses scoped enquiry" frontier-systems/index.html \
  'href="/contact/?topic=frontier-governance-prototype"' \
  'Discuss the governance-control prototype'
check_absent "recovered frontier page has no workspace conversion" frontier-systems/index.html \
  'href="/workspace/'

check_file "about corporate positioning and TrustField boundary" about/index.html \
  'Noetfield Systems Inc.' 'Sina Kazemnezhad' 'Corporate boundaries' \
  'engineering and product company' 'Who we serve, and what we sell.' 'Eight connected specialist practices.' \
  'TrustField' 'product and service offering of Noetfield Systems Inc.' 'href="https://trustfield.ca/"' \
  'Explore our work'
check_absent "about has no SourceB catalogue" about/index.html 'SourceB'
check_absent "about has no stale product TrustField copy" about/index.html \
  'validation vertical developed and operated' 'LIVE PRODUCT' 'separate venture'

# TrustField is a Noetfield Systems Inc. product; enforce the current corporate boundary.
check_file "homepage TrustField boundary" index.html \
  'TrustField' 'href="https://trustfield.ca/"' \
  'NOETFIELD PRODUCT · PHASE A'
check_absent "homepage has no stale TrustField boundary copy" index.html \
  'validation vertical developed and operated' 'LIVE PRODUCT' 'separate venture'

# Homepage bounded editorial narrative. V5 adds two meaningful, full-bleed
# photographic chapters (engineering / final CTA) to the 11-section baseline.
# Founder commission adds commercial practice, product and discovery chapters. Retain a strict cap of 17.
section_count="$(grep -o '<section' index.html | wc -l || true)"
if [[ "$section_count" -le 17 ]]; then
  ok "homepage section count ≤17 ($section_count)"
else
  bad "homepage section count ≤17 — found $section_count sections"
fi

check_file "start sandbox page" start/index.html \
  'nf-hero-flow' 'Try in minutes' '14-day trial' '50 evaluate calls' 'Apply for pilot' \
  'data-trial-os-flow' 'href="/copilot/demo/">view the public demo guide' \
  'href="/openapi.json">Governance API' 'noetfield-www.css?v=42'

check_file "pricing packaging page" pricing/index.html \
  '<title>Specialized lane — Pricing &amp; packaging — Noetfield</title>' \
  '<meta name="robots" content="index,follow" />' \
  'nf-legacy-lane-banner' 'Published tiers' 'Apply for pilot' 'Milestone pricing' \
  'Developer access · free' 'noetfield-www.css?v=42' 'What regulated buyers receive from Noetfield'

check_file "pilot landing page" copilot/pilot/index.html \
  'noetfield-www.css?v=42' 'Board-grade trust' 'GTM-locked pilot success signals' \
  'interest=pilot' 'nfPilotApplyForm' 'Milestone pricing' \
  'Export assurance' 'QuickScan' 'Pilot deliverables' 'tamper-evident' \
  'Copilot Governance Pack' 'Regulated buyer map' 'Honest scope' \
  'Digital trust lane' 'Governance gaps' 'Buyer voices' 'Policy-bound workflows' \
  'noetfield-intake-core.js' 'nfPilotApplyStatus'

check_file "corporate collaboration with real shared intake" work-with-us/index.html \
  'noetfield-www.css?v=42' 'Work With Noetfield' 'nfCorporateCollaborationForm' \
  'Founder or cofounder' 'Human specialist' 'AI agent with responsible operator' \
  'Investor or ecosystem contributor' 'nfCorporateCollaborationStatus' \
  'noetfield-intake-core.js' 'noetfield-collaboration-entry.js' '/company-os/' \
  'name="consent"' 'Send proposal'

check_file "pilot intake page" trust-brief/intake/index.html \
  'noetfield-intake-pilot-mode.js' 'intakeHeroPilot' 'Copilot Governance Pack' \
  'Submit pilot application' 'tb_pilot_band' 'intakeStickyCta' 'tbPreparePilot' \
  'we reply within one business day' 'What speeds pilot kickoff' 'noetfield-intake-core.js' 'notified asynchronously'

check_file "gate intake page" gate/intake/index.html \
  'intakeStickyCta' 'board PDF in governance meeting' 'Apply for pilot' \
  'noetfield-intake.css' 'Engagement intake'

check_file "contact async intake" contact/index.html \
  'nfContactForm' 'data-nf-intake-form' 'noetfield-forms.js' 'noetfield-intake-core.js'

check_file "investor diligence vault" investors/diligence/index.html \
  'Investor Diligence Vault' 'nfInvestorDiligenceForm' 'investor-diligence' \
  'Shadow Governance Brief' '18-item checklist' 'nf-vault-checklist' \
  'href="/proof/">public evidence index' 'href="/openapi.json"' \
  'noetfield-intake-core.js'

check_file "msp end-client buyer block" msp/index.html \
  'msp-end-client' 'End client' 'Apply for pilot' '/copilot/pilot/'

check_file "status intake health" status/index.html \
  'data-intake-health-host' 'noetfield-intake-status.js' 'Intake delivery' '/next/'

check_file "independent commercial engineering intake" engineering/index.html \
  'id="engineering-form"' 'NFIntakeCore.postIntake' 'name="engagement"' '#project-enquiry'
check_file "approved commercial homepage discovery" index.html \
  'Discuss a Project' 'href="/engineering/#project-enquiry"' 'Explore Capabilities' 'Explore Products' \
  'id="commercial-practices"' 'id="walkthrough"' 'id="runways"' 'id="receipt"' 'id="product"'
check_absent "talent route excludes commercial client intake roles" work-with-us/index.html \
  'value="client"' 'data-collab-role="client"'

check_file "header corporate three-world nav" assets/partials/header.html \
  'href="/"' '/work-with-us/' '/company-os/' '/onchain/' '/proof/' '/developers/' \
  '/investors/' '/governance/' 'Start a Request'

check_file "footer three-world nav" assets/partials/footer.html \
  '/investors/' '/corporate.json' 'Build a Business' 'Transform Operations' \
  'Bring Value Onchain' 'TrustField · by Noetfield'

check_file "templates catalog page" templates/index.html \
  'copilot-governance-v1' 'bank-pilot-v1' 'Trust Brief' \
  'Governance Runtime' 'noetfield-www.css?v=42' 'Deploy governed AI templates'

check_file "runtime landing page" runtime/index.html \
  'Policy before execution' 'REQUIRE_HUMAN_REVIEW' 'copilot-governance-v1' \
  'POST /api/v1/governance/evaluate' 'Illustrative sandbox output' 'noetfield-www.css?v=42'

check_file "federal lane page" federal/index.html \
  'Federal Governance Pack' 'href="/contact/?topic=federal-governance-pack"' \
  'href="/bank-pilot/"' 'href="/proof/"' 'href="/trust-ledger/"' \
  'AIA' 'Copilot procurement checklist' 'Not a federal certifier' 'noetfield-www.css?v=42'

check_file "partner banner embed" banner/index.html \
  'noindex,nofollow' 'REQUIRE_HUMAN_REVIEW' 'Illustrative — no fabricated hash' 'copilot-governance-v1'

check_file "header commercial CTA" assets/partials/header.html \
  'Start a Request' 'href="/connect/"'

check_file "next steps hub" next/index.html \
  'next-buyer' 'next-investor' 'next-partner' 'next-ops' \
  'noetfield-intake-status.js' 'Apply for pilot' 'Enterprise standard'

check_file "www pages routes" governance/www-pages-routes.json \
  '/api/health'

check_file "www chat handler" api/public/chat/index.js \
  'www-local' 'operations@noetfield.com'

python3 scripts/verify_motor_boundary_v1.py || exit 1

chmod +x scripts/verify-public-chat-truth.sh
scripts/verify-public-chat-truth.sh
python3 scripts/verify-public-denylist-sync.py
python3 scripts/verify-route-nav-truth.py
python3 scripts/verify-validator-node-registry.py --skip-live-receipt
python3 scripts/verify-route-inventory.py

check_file "www intake serverless" api/intake.js \
  'sendIntakeEmails' 'operations@noetfield.com'

check_file "global form wiring asset" assets/noetfield-forms.js \
  'data-nf-intake-form' 'nfSandboxForm' 'NFIntakeCore'

check_file "footer evidence-first" assets/partials/footer.html \
  'Start a Request' 'Inspect Proof' 'Corporate manifest'

check_file "trust center diligence theme" trust/index.html \
  'nf-corp' 'Trust begins with explicit boundaries.' 'Execution containment' \
  'Certifications and non-certifications' 'Security contact' 'nf-corp-header'

check_file "copilot dual artifact" copilot/index.html \
  'nf-hero-artifacts' 'Apply for pilot' 'board-grade governance'

check_file "offerings lock" OFFERINGS_LOCKED.md \
  'Three contract offerings' 'Trust Brief' 'Copilot Governance Pack' 'Bank Pilot' \
  'Primary CTA' 'interest=pilot'

check_file "commercial SSOT" docs/strategy/NOETFIELD_COMMERCIAL_SSOT_LOCKED_v1.md \
  'OFFERINGS_LOCKED' 'Trust Brief' 'operations@noetfield.com' 'W3 economic signal'

check_file "ai-automation lane B" ai-automation/index.html \
  'Make your AI automation defensible' 'Apply for pilot' 'noetfield-www.css?v=42'

check_file "ai factories route" ai-factories/index.html \
  'AI factories for governed work.' 'AI Factory Design' 'Submit to Gate' \
  'noetfield-ai-factory.css?v=1' 'noetfield-ai-factory.js?v=1' \
  '/api/gate/ai-factory-design' 'Trust Ledger'

check_file "ai factories spec route" ai-factories/spec/index.html \
  'YAML Factory Spec.' 'Copyable deployment contract' 'Submit to Gate' \
  'noetfield-ai-factory.css?v=1' 'noetfield-ai-factory.js?v=1'

check_file "ai factories config" noetfield-ai-factory-lanes.json \
  '/ai-factories/' 'AI Factory Design' 'AI Factory'

check_file "ai factories gate config" config/gate-ai-factory-design.json \
  'AI Factory Design' 'YAML Factory Spec' 'ALLOW / BLOCK / ESCALATE'

check_file "ai factories status config" config/status-ai-factory.json \
  'AI Factory' 'ledger_complete' 'ESCALATE'

check_file "ai factories api" api/gate/ai-factory-design.js \
  'buildFactoryReceipt' 'validateGateRequest'

check_file "ai factories status api" api/status/ai-factory.js \
  'buildStatusPreview' 'request_id'

# Version coherence on primary hubs (shell + www css v=42)
for f in trust/index.html copilot/index.html msp/index.html federal/index.html start/index.html pricing/index.html faq/index.html contact/index.html enterprise/index.html; do
  if [[ -f "$f" ]] && ! grep -qE 'noetfield-shell\.js\?v=42' "$f"; then
    bad "shell v42 on $f"
  fi
done
[[ "$fail" -eq 0 ]] && ok "shell v42 on primary hubs"

# No stale intake/forms asset pins (v=41 superseded by v=42)
stale_intake_fail=0
while IFS= read -r -d '' html; do
  if grep -qE 'noetfield-intake-core\.js\?v=41|noetfield-forms\.js\?v=41' "$html"; then
    echo "FAIL verify-static-www: stale intake/forms v=41 in $html" >&2
    grep -En 'noetfield-intake-core\.js\?v=41|noetfield-forms\.js\?v=41' "$html" >&2 || true
    stale_intake_fail=1
  fi
done < <(find . -name '*.html' -not -path './node_modules/*' -not -path './www-pages-dist/*' -print0)
[[ "$stale_intake_fail" -eq 0 ]] && ok "no stale intake-core/forms v=41 in html" || fail=1

# No stale www.css pins (v=41 superseded by v=42)
stale_www_fail=0
while IFS= read -r -d '' html; do
  if grep -qE 'noetfield-www\.css\?v=41' "$html"; then
    echo "FAIL verify-static-www: stale noetfield-www.css v=41 in $html" >&2
    grep -En 'noetfield-www\.css\?v=41' "$html" >&2 || true
    stale_www_fail=1
  fi
done < <(find . -name '*.html' -not -path './node_modules/*' -not -path './www-pages-dist/*' -print0)
[[ "$stale_www_fail" -eq 0 ]] && ok "no stale noetfield-www.css v=41 in html" || fail=1

LEGACY_GTM='design-partner|Design partner|Become a design partner|Purview-only trap|Accepting design partners|Available now vs what capital accelerates'
legacy_fail=0
for f in index.html copilot/pilot/index.html investors/index.html assets/partials/header.html assets/partials/footer.html; do
  if [[ -f "$f" ]] && grep -Eiq "$LEGACY_GTM" "$f"; then
    echo "FAIL verify-static-www: legacy GTM copy in $f" >&2
    grep -Ei -n "$LEGACY_GTM" "$f" >&2 || true
    legacy_fail=1
  fi
done
[[ "$legacy_fail" -eq 0 ]] && ok "no legacy design-partner GTM on public www"

check_file "digital trust lane doc" docs/strategy/NOETFIELD_DIGITAL_TRUST_LANE_LOCKED_v1.md \
  'Digital Trust Lane' 'North star' 'Regulated buyer map' 'Honest moat' 'Learn · Add · Implement · Earn'

if [[ "$fail" -ne 0 ]]; then
  echo "Run: python3 scripts/rebuild-www-v6.py" >&2
  exit 1
fi

# No comparison / competitor framing on public www
COMP_PATTERN='not another|They configure|Complement, not compete|estate catalog|GRC catalog|GRC platforms do not|different from an AI governance|six-figure GRC'
www_fail=0
for f in index.html trust/index.html copilot/index.html copilot/sme/index.html msp/index.html \
  federal/index.html investors/index.html ai-automation/index.html faq/index.html start/index.html pricing/index.html; do
  if [[ -f "$f" ]] && grep -E -i -q "$COMP_PATTERN" "$f"; then
    echo "FAIL verify-static-www: comparison framing in $f" >&2
    grep -E -i -n "$COMP_PATTERN" "$f" >&2 || true
    www_fail=1
  fi
done
[[ "$www_fail" -eq 0 ]] && ok "no comparison framing on public www" || fail=1

# P0 — no internal / founder / agent copy on public www
LEAK_PATTERN='maintained in repo|not claimed on www|plan-with-no-asf|AGENT_SELF_AUDIT|repo-native|ASSERT→|Founder-led \+ agentic|pipeline stage [0-9]|W3 PASS|Product on disk|/docs/ops/|services/governance/README|nf-card__tag">Hub<|Shipped today — honest|API offline|what we ship|our roadmap|Fully agentic|Governance agents|IBM Plex'
leak_fail=0
# copilot/procurement — buyer diligence surface; ops doc hrefs allowed (gtm-ops parity)
for f in index.html start/index.html privacy/index.html terms/index.html status/index.html \
  trust/index.html faq/index.html investors/index.html trust-ledger/verify/index.html; do
  if [[ -f "$f" ]] && grep -E -q "$LEAK_PATTERN" "$f"; then
    echo "FAIL verify-static-www: P0 copy leak in $f" >&2
    grep -E -n "$LEAK_PATTERN" "$f" >&2 || true
    leak_fail=1
  fi
done
[[ "$leak_fail" -eq 0 ]] && ok "no P0 copy leaks on public www" || fail=1

# Client-view language — no founder/SSOT jargon on buyer surfaces (developer demo widget exempt)
LANG_PATTERN='W3 economic signal|Lane SSOT|nurture SSOT|commercial SSOT|SourceA = motor|REGISTRY\.json|OFFERINGS_LOCKED|SSOT: <a|sell-side governance pack \(founder\)|gtm-ops-runbooks|STAGING_DEMO\.md|DEMO_REHEARSAL_CHECKLIST|design partner|design-partner|Accepting design partners|Become a design partner|613 GTM|founder never|Hub approve|RESEND_API_KEY|plan-with-no-asf|AGENT_SELF_AUDIT|docs/ops/|make nf-prove|portfolio [0-9]+/300'
lang_fail=0
for f in index.html start/index.html pricing/index.html copilot/pilot/index.html federal/index.html msp/index.html \
  investors/index.html investors/diligence/index.html gate/intake/index.html trust-brief/intake/index.html \
  status/index.html templates/index.html factory/index.html runtime/index.html copilot/index.html copilot/demo/index.html next/index.html; do
  if [[ -f "$f" ]] && grep -E -q "$LANG_PATTERN" "$f"; then
    echo "FAIL verify-static-www: founder/internal language in $f" >&2
    grep -E -n "$LANG_PATTERN" "$f" >&2 || true
    lang_fail=1
  fi
done
[[ "$lang_fail" -eq 0 ]] && ok "client-view language on public www" || fail=1

check_file "developers one header current on Developers" developers/index.html \
  '<header class="nf-corp-header">' \
  'href="/developers/" aria-current="page"'
if [[ "$(grep -c '<header class="nf-corp-header">' developers/index.html)" -eq 1 ]]; then
  ok "developers has exactly one corporate header"
else
  bad "developers has exactly one corporate header"
fi

check_file "tools hub meeting use" tools/index.html \
  'Use it in a meeting' 'Fill four numbers' 'leave-alone'
check_file "quiet leak practical result" tools/quiet-leak/index.html \
  'data-result-blurb' 'Copy for Slack' 'nf-tools-print' 'name="pay"'

check_file "tools hub honest leave-alone" tools/index.html \
  '<title>Free operator tools' \
  '<link rel="canonical" href="https://www.noetfield.com/tools/" />' \
  'No signup' \
  'Nothing stored' \
  'href="/tools/quiet-leak/"' \
  'href="/tools/crm-followup/"' \
  'href="/tools/meeting-tax/"' \
  'href="/tools/handoff/"' \
  'href="/tools/ai-spend/"' \
  'href="/tools/shadow-ai/"' \
  'href="/tools/who-accepted/"' \
  'href="/tools/copilot-seats/"' \
  'href="/tools/board-five/"' \
  'href="/tools/embed/"'
check_absent "tools hub does not invent a Noetfield audit SKU" tools/index.html \
  '$750' 'create an account' 'Sign up'
check_file "quiet leak hobby line" tools/quiet-leak/index.html \
  'Under $3,000' 'leave it alone' '1.3' '48'
check_file "tools embed kit" tools/embed/index.html \
  'quiet-leak/?embed=1' 'crm-followup/?embed=1' 'We do not track your visitors'
check_file "crm follow-up leave-alone" tools/crm-followup/index.html \
  'do not buy another CRM' 'graveyard' 'Nothing stored'
check_file "meeting tax practical result" tools/meeting-tax/index.html \
  'data-result-blurb' 'Copy for Slack' 'nf-tools-print' 'noetfield-tools.js'
check_file "handoff practical result" tools/handoff/index.html \
  'data-result-blurb' 'Copy for Slack' 'nf-tools-print' 'noetfield-tools.js'
check_file "shadow AI practical result" tools/shadow-ai/index.html \
  'data-result-blurb' 'Copy for Slack' 'nf-tools-print' 'noetfield-tools.js'

check_file "pilot automation copy" copilot/pilot/index.html \
  'Policy-bound workflows' 'Automated governance' 'nf-signal-badge--available'

check_file "procurement buyer copy" copilot/procurement/index.html \
  'Available now — capability scope' 'Apply for pilot' 'buyer-faq'

check_file "legal pages" privacy/index.html \
  'What we collect' 'operations@noetfield.com'
check_file "legal pages terms" terms/index.html \
  'No custody or payment execution' 'operations@noetfield.com'

# Pilot-first on tier hubs — no Trust Brief as sole primary without pilot
for f in faq/index.html enterprise/index.html pricing/index.html; do
  if [[ -f "$f" ]] && grep -qF 'Apply for pilot' "$f"; then
    ok "pilot CTA on $f"
  else
    bad "pilot CTA on $f"
  fi
done

check_file "contact hero intake CTAs" contact/index.html \
  'Start workflow intake' '#contact-form' 'Review public proof' '/proof/'

python3 scripts/verify_canonical_claim_audit_v1.py || fail=1

if [[ -f version.json ]]; then
  bad "version.json must be build-generated only (not committed at repo root)"
fi

[[ -f governance/www-pages-routes.json ]] && grep -qF 'docs/ops' governance/www-pages-routes.json && ok "www-pages-routes blocks docs/ops" || bad "www-pages-routes missing docs/ops block"
[[ -f governance/www-pages-routes.json ]] && grep -qF 'docs/platform' governance/www-pages-routes.json && ok "www-pages-routes blocks docs/platform" || bad "www-pages-routes missing docs/platform block"
[[ -f governance/www-pages-routes.json ]] && grep -qF 'OPS_LIVE_STATUS_LOCKED.json' governance/www-pages-routes.json && ok "www-pages-routes blocks OPS_LIVE" || bad "www-pages-routes missing OPS_LIVE block"
[[ -f governance/www-pages-routes.json ]] && grep -qF 'OFFERINGS_LOCKED.md' governance/www-pages-routes.json && ok "www-pages-routes blocks OFFERINGS_LOCKED" || bad "www-pages-routes missing OFFERINGS_LOCKED block"
[[ -f governance/www-pages-routes.json ]] && ! grep -qF '"/governance"' governance/www-pages-routes.json && ok "www-pages-routes keeps public /governance page" || bad "www-pages-routes must not 404 the public governance hub"
[[ -f governance/www-pages-routes.json ]] && grep -qF '/platform' governance/www-pages-routes.json && ok "www-pages-routes blocks platform" || bad "www-pages-routes missing platform block"
[[ -f governance/index.html ]] && ok "public governance hub html present" || bad "missing governance/index.html"
[[ -f governance/www-pages-routes.json ]] && grep -qF '/.agents' governance/www-pages-routes.json && ok "www-pages-routes blocks .agents" || bad "www-pages-routes missing .agents block"
[[ -f governance/www-pages-routes.json ]] && grep -qF '/data' governance/www-pages-routes.json && ok "www-pages-routes blocks raw data" || bad "www-pages-routes missing raw data block"
[[ -f governance/www-pages-routes.json ]] && grep -qF '/ops' governance/www-pages-routes.json && ok "www-pages-routes blocks private ops" || bad "www-pages-routes missing private ops block"
check_file "explicit public artifact allowlist" governance/www-public-artifact-v1.json \
  'noetfield-www-public-artifact-allowlist-v1' \
  '"static_files": [' '"pages_function_files": [' \
  '"governance/index.html"' '"proof/noetfield.json"' \
  '"functions/_middleware.js"' '"functions/invest/[[path]].js"'
check_absent "public artifact allowlist excludes repository internals" governance/www-public-artifact-v1.json \
  '"AGENTS.md"' '"README.md"' '"repo-policy.json"' '"Makefile"' \
  '"PRODUCT_BRIEF.md"' '"FOUNDER_CANON.md"' '"docs/' '"scripts/' \
  '"tests/' '"reports/' '"packages/' \
  '"assets/noetfield-platform-auth-config-v1.json"'
[[ ! -f vercel.json ]] && ok "vercel.json removed" || bad "vercel.json must be removed"
[[ ! -f .vercelignore ]] && ok ".vercelignore removed" || bad ".vercelignore must be removed"
python3 scripts/verify-public-output-allowlist.py || fail=1
bash scripts/verify-public-chat-truth.sh || fail=1
python3 scripts/verify-founder-profile.py || fail=1

# Truth mockups — ban invented product copy on public www
check_file "customer zero evidence page (single sanctioned context)" proof/customer-zero/index.html \
  '<title>Noetfield as Customer Zero — Noetfield Systems</title>' \
  '<link rel="canonical" href="https://www.noetfield.com/proof/customer-zero/" />' \
  'FIRST-PARTY' 'This case documents first-party operation' \
  'Validation scope' 'technical evidence'
cz_containment=$(python3 - <<'PYCZ'
import pathlib, re, sys
allowed = pathlib.Path("proof/customer-zero/index.html").resolve()
bad = []
for p in pathlib.Path(".").glob("**/index.html"):
    s = str(p)
    if any(x in s for x in ("www-pages-dist", ".claude", "node_modules", "sites/", ".venv", "os/")):
        continue
    text = p.read_text(encoding="utf-8", errors="replace")
    visible = re.sub(r'(id|class|aria-labelledby|href|data-[a-z-]+)="[^"]*"', "", text)
    if re.search(r"(customer|client)[ -]zero", visible, re.I) and p.resolve() != allowed:
        bad.append(s)
print(",".join(sorted(bad)))
PYCZ
)
if [[ -z "$cz_containment" ]]; then
  ok "customer-zero term contained to its single evidence page"
else
  bad "customer-zero term leaked outside its page: $cz_containment"
fi

FAKE_PATTERN='HIPAA policy pack|Factory catalog|Most deployed|\$48,?000|\$48k transfer|18 nodes|24 nodes|Governed Exchange|Audit Factory'
fake_fail=0
for f in index.html templates/index.html runtime/index.html banner/index.html copilot/index.html pricing/index.html start/index.html; do
  if [[ -f "$f" ]] && grep -Eiq "$FAKE_PATTERN" "$f"; then
    echo "FAIL verify-static-www: invented mockup copy in $f" >&2
    grep -Ei -n "$FAKE_PATTERN" "$f" >&2 || true
    fake_fail=1
  fi
done
[[ "$fake_fail" -eq 0 ]] && ok "no invented mockup copy on public www" || fail=1

if [[ "$fail" -ne 0 ]]; then
  exit 1
fi
echo "verify-static-www PASS"
