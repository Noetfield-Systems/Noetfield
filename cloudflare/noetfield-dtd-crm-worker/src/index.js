const JSON_HEADERS = {
  "content-type": "application/json; charset=utf-8",
  "cache-control": "no-store",
  "x-content-type-options": "nosniff",
  "referrer-policy": "no-referrer",
  "x-frame-options": "DENY"
};
const MAX_BODY_BYTES = 32_768;
const SIGNATURE_WINDOW_SECONDS = 300;
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const NATIVE_STAGES = new Set(["NEW","QUALIFYING","DISCOVERY","SCOPE_SENT","NEGOTIATING","SIGNED","IN_DELIVERY","DELIVERED","RETAINED","LOST"]);
const accessJwksCache = new Map();

function json(data,status=200,headers={}) {
  return new Response(JSON.stringify(data),{status,headers:{...JSON_HEADERS,...headers}});
}
function clean(value,max=500) {
  if(typeof value!=="string") return "";
  return value.trim().replace(/[\u0000-\u001F\u007F]/g,"").slice(0,max);
}
function normalizeName(value) { return clean(value,200).toLowerCase().replace(/\s+/g," ").trim(); }
function safeWebsite(value) {
  const candidate=clean(value,300);
  try {
    const parsed=new URL(candidate);
    if(parsed.protocol!=="https:"||parsed.username||parsed.password
      ||/localhost|127\\.0\\.0\\.1|192\\.168\\.|10\\./i.test(parsed.hostname)) return "";
    return parsed.toString();
  } catch { return ""; }
}
function constantTimeEqual(left,right) {
  if(typeof left!=="string"||typeof right!=="string"||left.length!==right.length) return false;
  let mismatch=0;
  for(let i=0;i<left.length;i+=1) mismatch|=left.charCodeAt(i)^right.charCodeAt(i);
  return mismatch===0;
}
function bytesToHex(bytes) { return Array.from(new Uint8Array(bytes),(b)=>b.toString(16).padStart(2,"0")).join(""); }
function fromBase64Url(value) {
  const padded=value.replace(/-/g,"+").replace(/_/g,"/")+"=".repeat((4-value.length%4)%4);
  const raw=atob(padded);
  return Uint8Array.from(raw,(c)=>c.charCodeAt(0));
}
function decodeJwtPart(value) { return JSON.parse(new TextDecoder().decode(fromBase64Url(value))); }
async function sha256Hex(value) { return bytesToHex(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(value))); }
async function hmacSha256Hex(secret,message) {
  const key=await crypto.subtle.importKey("raw",new TextEncoder().encode(secret),{name:"HMAC",hash:"SHA-256"},false,["sign"]);
  return bytesToHex(await crypto.subtle.sign("HMAC",key,new TextEncoder().encode(message)));
}
async function deterministicUuid(value) {
  const digest=new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(value)));
  digest[6]=(digest[6]&0x0f)|0x50; digest[8]=(digest[8]&0x3f)|0x80;
  const hex=bytesToHex(digest.slice(0,16));
  return [hex.slice(0,8),hex.slice(8,12),hex.slice(12,16),hex.slice(16,20),hex.slice(20)].join("-");
}
async function getAccessJwks(teamDomain) {
  const now=Date.now(),cached=accessJwksCache.get(teamDomain);
  if(cached&&cached.expiresAt>now&&cached.keys.length) return cached.keys;
  const response=await fetch("https://"+teamDomain+"/cdn-cgi/access/certs",{headers:{accept:"application/json"},cf:{cacheTtl:300,cacheEverything:false}});
  if(!response.ok) throw new Error("ACCESS_JWKS_UNAVAILABLE");
  const payload=await response.json();
  if(!Array.isArray(payload.keys)||!payload.keys.length) throw new Error("ACCESS_JWKS_INVALID");
  accessJwksCache.set(teamDomain,{expiresAt:now+300000,keys:payload.keys});
  return payload.keys;
}
async function verifyCloudflareAccess(request,env) {
  const teamDomain=clean(env.CF_ACCESS_TEAM_DOMAIN,180).replace(/^https?:\/\//i,"").replace(/\/$/,"").toLowerCase();
  const audience=clean(env.CF_ACCESS_AUD_TAG,200);
  if(!teamDomain||!audience) return {ok:false,status:503,error:"CRM_ADMIN_ACCESS_NOT_CONFIGURED"};
  const token=clean(request.headers.get("cf-access-jwt-assertion")||"",16384);
  const headerEmail=clean(request.headers.get("cf-access-authenticated-user-email")||"",254).toLowerCase();
  if(!token||!headerEmail) return {ok:false,status:401,error:"CLOUDFLARE_ACCESS_REQUIRED"};
  try {
    const parts=token.split(".");
    if(parts.length!==3) throw new Error("JWT_FORMAT");
    const header=decodeJwtPart(parts[0]),claims=decodeJwtPart(parts[1]);
    if(header.alg!=="RS256"||typeof header.kid!=="string") throw new Error("JWT_ALGORITHM");
    const jwk=(await getAccessJwks(teamDomain)).find((key)=>key.kid===header.kid&&key.kty==="RSA");
    if(!jwk) throw new Error("JWT_KEY_NOT_FOUND");
    const publicKey=await crypto.subtle.importKey("jwk",jwk,{name:"RSASSA-PKCS1-v1_5",hash:"SHA-256"},false,["verify"]);
    const signedContent=new TextEncoder().encode(parts[0]+"."+parts[1]);
    if(!await crypto.subtle.verify("RSASSA-PKCS1-v1_5",publicKey,fromBase64Url(parts[2]),signedContent)) throw new Error("JWT_SIGNATURE");
    const issuer="https://"+teamDomain,acceptedIssuers=new Set([issuer,issuer+"/"]);
    const audiences=Array.isArray(claims.aud)?claims.aud:[claims.aud];
    const email=clean(claims.email||"",254).toLowerCase(),now=Math.floor(Date.now()/1000);
    if(!acceptedIssuers.has(claims.iss)||!audiences.includes(audience)||!Number.isFinite(claims.exp)||claims.exp<=now
      ||(claims.nbf&&Number(claims.nbf)>now+30)||(claims.iat&&Number(claims.iat)>now+30)
      ||!email||email!==headerEmail||!email.endsWith("@noetfield.com")) throw new Error("JWT_CLAIMS");
    return {ok:true,email};
  } catch { return {ok:false,status:401,error:"CLOUDFLARE_ACCESS_INVALID"}; }
}
async function requireAdmin(request,env) {
  const identity=await verifyCloudflareAccess(request,env);
  return identity.ok?identity:json({error:identity.error},identity.status);
}
function requireSameOrigin(request) {
  const origin=request.headers.get("origin");
  if(!origin) return false;
  try { return new URL(origin).origin===new URL(request.url).origin; } catch { return false; }
}
async function readJson(request,maximum=8192) {
  if(!(request.headers.get("content-type")||"").toLowerCase().startsWith("application/json")) return {ok:false,response:json({error:"CONTENT_TYPE_JSON_REQUIRED"},415)};
  if(Number(request.headers.get("content-length")||0)>maximum) return {ok:false,response:json({error:"BODY_TOO_LARGE"},413)};
  const raw=await request.text();
  if(new TextEncoder().encode(raw).byteLength>maximum) return {ok:false,response:json({error:"BODY_TOO_LARGE"},413)};
  try {
    const value=JSON.parse(raw);
    if(!value||typeof value!=="object"||Array.isArray(value)) throw new Error("INVALID_JSON_OBJECT");
    return {ok:true,value,raw};
  } catch { return {ok:false,response:json({error:"INVALID_JSON"},400)}; }
}
function dbFor(env) {
  if(!env.CRM_DB) throw new Error("CLOUDFLARE_D1_BINDING_MISSING");
  return env.CRM_DB;
}
function safePublicCallback(env) {
  const origin=clean(env.DTD_PUBLIC_ORIGIN||"https://demand-to-deal.pages.dev",300).replace(/\/$/,"");
  const parsed=new URL(origin);
  if(parsed.protocol!=="https:"||parsed.username||parsed.password||parsed.pathname!=="/") throw new Error("DTD_PUBLIC_ORIGIN_INVALID");
  return new URL("/api/crm/stage",parsed.origin).toString();
}
function validateDtdEvent(event,headers,expectedCallbackUrl) {
  const lead=event.lead;
  if(!lead||typeof lead!=="object"||Array.isArray(lead)) throw new Error("DTD_LEAD_REQUIRED");
  const leadId=clean(event.id,80);
  if(!UUID_RE.test(leadId)||event.event_id!==leadId||event.idempotency_key!==leadId||clean(lead.id,80)!==leadId
    ||clean(headers.get("x-dtd-event-id")||"",80)!==leadId) throw new Error("DTD_EVENT_ID_MISMATCH");
  if(event.schema!=="demand-to-deal.crm-event"||event.schema_version!=="1.1.0"||event.event!=="lead.created"
    ||event.event_type!=="lead.created"||event.source_system!=="demand-to-deal"
    ||headers.get("x-dtd-event")!=="lead.created"||headers.get("x-dtd-version")!=="1.1.0") throw new Error("DTD_EVENT_SCHEMA_UNSUPPORTED");
  const expectedStage=lead.lead_type==="discovery_call"?"discovery_requested":lead.lead_type==="diagnostic_request"?"diagnostic_requested":"";
  if(!expectedStage||event.pipeline?.initial_stage!==expectedStage) throw new Error("DTD_INITIAL_STAGE_INVALID");
  if(!clean(lead.name,100)||!clean(lead.company,200)||!clean(lead.industry,100)||!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(clean(lead.email,254))) throw new Error("DTD_REQUIRED_FIELDS_MISSING");
  if(event.consent?.granted!==true||event.consent?.marketing_opt_in!==false) throw new Error("DTD_CONSENT_INVALID");
  if(!event.attribution||typeof event.attribution!=="object"||Array.isArray(event.attribution)) throw new Error("DTD_ATTRIBUTION_REQUIRED");
  if(event.callbacks?.stage_update_url!==expectedCallbackUrl) throw new Error("DTD_CALLBACK_URL_INVALID");
}
async function findExistingEvent(db,leadId) {
  return db.prepare("SELECT event_id,lead_id,payload_sha256,account_id,person_id,deal_id,notification_status FROM corp_crm_dtd_events WHERE lead_id=?").bind(leadId).first();
}
function buildIngestBatch(db,event,payloadHash,callbackUrl,env) {
  const lead=event.lead,leadId=lead.id,name=clean(lead.name,100),email=clean(lead.email,254).toLowerCase();
  const company=clean(lead.company,200),normalizedName=normalizeName(company),industry=clean(lead.industry,100),website=safeWebsite(lead.website||"");
  const sector=/technology|software|saas|b2b tech/i.test(industry)?"technology":/professional|consult|services|agency/i.test(industry)?"professional_services":"other";
  const first=event.attribution.first_touch||{},last=event.attribution.last_non_direct_touch||{};
  const summary=[
    "Source: DEMAND TO DEAL website.","Request type: "+clean(lead.lead_type,40),"Industry: "+industry,
    "Priority: "+clean(lead.priority||"",160),"Current CRM: "+clean(lead.crm||"",100),
    "Qualified opportunities/month: "+clean(lead.opportunity_volume||"",80),
    "Indicative investment band: "+clean(lead.budget||"",80),"Context: "+clean(lead.goal||"",1200),
    "First touch: "+clean(first.utm_source||"",80)+" / "+clean(first.utm_campaign||"",120),
    "Last non-direct touch: "+clean(last.utm_source||"",80)+" / "+clean(last.utm_campaign||"",120),
    "DTD Lead ID: "+leadId
  ].join("\n").slice(0,2200);
  const now=new Date().toISOString(),accountCandidate=crypto.randomUUID(),personCandidate=crypto.randomUUID();
  const dealCandidate=crypto.randomUUID(),activityId=crypto.randomUUID();
  const offer=lead.lead_type==="diagnostic_request"?"revenue_system_diagnostic":"revenue_growth_consultation";
  const owner=clean(env.CRM_OWNER||"Noetfield Revenue",120);
  const accountSql=[
    "INSERT INTO corp_crm_accounts (id,normalized_name,name,website,kind,sector,owner,notes,created_at,updated_at)",
    "VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(normalized_name) DO UPDATE SET",
    "website=CASE WHEN corp_crm_accounts.website='' THEN excluded.website ELSE corp_crm_accounts.website END,",
    "updated_at=excluded.updated_at"
  ].join(" ");
  const personSql=[
    "INSERT INTO corp_crm_people (id,account_id,full_name,email,role,consent_marketing,source_ref,created_at)",
    "SELECT ?,a.id,?,?,'Inbound business contact',0,?,? FROM corp_crm_accounts a WHERE a.normalized_name=?",
    "ON CONFLICT(account_id,email) WHERE email<>'' DO UPDATE SET full_name=excluded.full_name,role=excluded.role,source_ref=excluded.source_ref"
  ].join(" ");
  const dealSql=[
    "INSERT INTO corp_crm_deals (id,account_id,person_id,source_intake_id,offer,stage,estimated_minor,currency,owner,next_action,source_channel,summary,created_at,updated_at)",
    "SELECT ?,a.id,p.id,?,?, 'NEW',0,'cad',?,?,'demand-to-deal',?,?,? FROM corp_crm_accounts a",
    "JOIN corp_crm_people p ON p.account_id=a.id AND lower(p.email)=? WHERE a.normalized_name=?",
    "ON CONFLICT(source_intake_id) DO UPDATE SET person_id=excluded.person_id,updated_at=excluded.updated_at"
  ].join(" ");
  const activitySql=[
    "INSERT INTO corp_crm_activities (id,deal_id,kind,actor,note,evidence_url,source_status,external_event_id,decision_data,created_at)",
    "SELECT ?,d.id,'NOTE','DEMAND TO DEAL intake',",
    "'New inbound request received. Human qualification is required before advancing the opportunity.','','SYSTEM_RECORDED',?,'{}',?",
    "FROM corp_crm_deals d WHERE d.source_intake_id=? ON CONFLICT(external_event_id) DO NOTHING"
  ].join(" ");
  const eventSql=[
    "INSERT INTO corp_crm_dtd_events (event_id,source_system,lead_id,payload_sha256,account_id,person_id,deal_id,callback_url,current_dtd_stage,notification_status,callback_status,created_at,updated_at)",
    "SELECT ?, 'demand-to-deal', ?, ?, a.id, p.id, d.id, ?, ?, 'not_configured','not_attempted',?,?",
    "FROM corp_crm_deals d JOIN corp_crm_accounts a ON a.id=d.account_id JOIN corp_crm_people p ON p.id=d.person_id",
    "WHERE d.source_intake_id=? ON CONFLICT(lead_id) DO NOTHING"
  ].join(" ");
  return [
    db.prepare(accountSql).bind(accountCandidate,normalizedName,company,website,"buyer",sector,owner,"Inbound DEMAND TO DEAL website inquiry; event "+leadId,now,now),
    db.prepare(personSql).bind(personCandidate,name,email,"https://demand-to-deal.pages.dev/",now,normalizedName),
    db.prepare(dealSql).bind(dealCandidate,leadId,offer,owner,"Review fit, assign an accountable owner, and confirm the next step",summary,now,now,email,normalizedName),
    db.prepare(activitySql).bind(activityId,leadId,now,leadId),
    db.prepare(eventSql).bind(leadId,leadId,payloadHash,callbackUrl,event.pipeline.initial_stage,now,now,leadId)
  ];
}
async function sendOpsNotification(env,details,eventId) {
  const apiKey=String(env.RESEND_API_KEY||""),sender=clean(env.RESEND_FROM||"",254),recipient=clean(env.RESEND_TO||"",254);
  if(!apiKey||!sender||!recipient) return {status:"not_configured",message_id:"",error:""};
  try {
    const response=await fetch("https://api.resend.com/emails",{
      method:"POST",headers:{authorization:"Bearer "+apiKey,"content-type":"application/json","idempotency-key":"demand-to-deal-lead-"+eventId},
      body:JSON.stringify({
        from:sender,to:[recipient],subject:"[DEMAND TO DEAL] New inbound — "+clean(details.account_name,120),
        text:[
          "New inbound request recorded in the Cloudflare D1-backed Noetfield Corporate CRM.","",
          "Company: "+clean(details.account_name,200),
          "Contact: "+clean(details.contact_name,100)+" <"+clean(details.contact_email,254)+">",
          "Offer: "+clean(details.offer,80),"Deal ID: "+clean(String(details.deal_id||""),80),
          "Initial CRM stage: NEW",
          "Next action: review fit, assign an accountable owner and confirm the next step.",
          "Internal operations notice only. No customer email was sent."
        ].join("\n")
      }),signal:AbortSignal.timeout(15000)
    });
    const result=await response.json().catch(()=>({}));
    if(!response.ok||!result.id) return {status:"failed",message_id:"",error:"RESEND_HTTP_"+response.status};
    return {status:"provider_accepted",message_id:clean(result.id,160),error:""};
  } catch { return {status:"failed",message_id:"",error:"RESEND_TRANSPORT_FAILED"}; }
}
async function handleDtdWebhook(request,env) {
  const secret=String(env.DEMAND_TO_DEAL_WEBHOOK_SECRET||"");
  if(secret.length<32) return json({error:"DTD_WEBHOOK_NOT_CONFIGURED"},503);
  const db=dbFor(env);
  if(!(request.headers.get("content-type")||"").toLowerCase().startsWith("application/json")) return json({error:"CONTENT_TYPE_JSON_REQUIRED"},415);
  if(Number(request.headers.get("content-length")||0)>MAX_BODY_BYTES) return json({error:"BODY_TOO_LARGE"},413);
  const raw=await request.text();
  if(new TextEncoder().encode(raw).byteLength>MAX_BODY_BYTES) return json({error:"BODY_TOO_LARGE"},413);
  const timestamp=clean(request.headers.get("x-dtd-timestamp")||"",20),signature=clean(request.headers.get("x-dtd-signature")||"",80).toLowerCase();
  if(!/^\d{10}$/.test(timestamp)||!/^sha256=[a-f0-9]{64}$/.test(signature)) return json({error:"DTD_SIGNATURE_ENVELOPE_INVALID"},401);
  if(Math.abs(Math.floor(Date.now()/1000)-Number(timestamp))>SIGNATURE_WINDOW_SECONDS) return json({error:"DTD_SIGNATURE_EXPIRED"},401);
  const expected="sha256="+await hmacSha256Hex(secret,timestamp+"."+raw);
  if(!constantTimeEqual(signature,expected)) return json({error:"DTD_SIGNATURE_INVALID"},401);
  let event;
  try { event=JSON.parse(raw); } catch { return json({error:"DTD_JSON_INVALID"},400); }
  let callbackUrl;
  try { callbackUrl=safePublicCallback(env); validateDtdEvent(event,request.headers,callbackUrl); }
  catch(error) { return json({error:clean(error.message||"DTD_EVENT_INVALID",100)},422); }
  try {
    const payloadHash=await sha256Hex(raw),existing=await findExistingEvent(db,event.id);
    if(existing) {
      if(existing.payload_sha256!==payloadHash) return json({error:"LEAD_ID_PAYLOAD_CONFLICT"},409);
      return json({ok:true,duplicate:true,event_id:existing.event_id,account_id:existing.account_id,
        person_id:existing.person_id,deal_id:existing.deal_id,initial_stage:"NEW",
        notification_status:existing.notification_status,customer_message_sent:false,payment_created:false,marketing_consent:false});
    }
    const sourceLead=await db.prepare("SELECT id,lead_type,name,email,company FROM leads WHERE id=?").bind(event.id).first();
    if(!sourceLead||sourceLead.lead_type!==event.lead.lead_type
      ||clean(sourceLead.email,254).toLowerCase()!==clean(event.lead.email,254).toLowerCase()
      ||clean(sourceLead.company,200)!==clean(event.lead.company,200)||clean(sourceLead.name,100)!==clean(event.lead.name,100)) {
      return json({error:"DTD_SOURCE_LEAD_NOT_FOUND_OR_MISMATCHED"},409);
    }
    await db.batch(buildIngestBatch(db,event,payloadHash,callbackUrl,env));
    const stored=await findExistingEvent(db,event.id);
    if(!stored) throw new Error("D1_CRM_TRANSACTION_READBACK_FAILED");
    if(stored.payload_sha256!==payloadHash) return json({error:"LEAD_ID_PAYLOAD_CONFLICT"},409);
    const notification=await sendOpsNotification(env,{
      account_name:event.lead.company,contact_name:event.lead.name,contact_email:event.lead.email,
      offer:event.lead.lead_type==="diagnostic_request"?"revenue_system_diagnostic":"revenue_growth_consultation",deal_id:stored.deal_id
    },stored.event_id);
    await db.prepare("UPDATE corp_crm_dtd_events SET notification_status=?,notification_message_id=?,notification_error=?,updated_at=? WHERE lead_id=?")
      .bind(notification.status,notification.message_id,notification.error,new Date().toISOString(),event.id).run();
    return json({ok:true,duplicate:false,event_id:stored.event_id,account_id:stored.account_id,
      person_id:stored.person_id,deal_id:stored.deal_id,initial_stage:"NEW",notification_status:notification.status,
      customer_message_sent:false,payment_created:false,marketing_consent:false});
  } catch(error) {
    console.error("DTD D1 CRM ingest failed:",clean(error.message||"INGEST_FAILED",120));
    return json({error:"CRM_INGEST_TEMPORARILY_UNAVAILABLE"},503);
  }
}
function isTestIntake(body) {
  const m=(body&&typeof body.metadata==="object"&&body.metadata)?body.metadata:{};
  if(m.intake_kind==="test") return true;
  if(["nf_intake_e2e","nf_probe_cron"].includes(clean(m.form_id||"",80).toLowerCase())) return true;
  if(["e2e","probe"].includes(clean(m.topic||"",40).toLowerCase())) return true;
  if(["e2e@noetfield.com","probe@noetfield.com"].includes(clean(body.contact_email||"",254).toLowerCase())) return true;
  return /^RID-(E2E|PROBE)-/.test(clean(body.request_id||"",80).toUpperCase());
}
async function wwwIntakeId(requestId) {
  return "INT-"+(await sha256Hex("noetfield-www-intake:"+requestId)).slice(0,12).toUpperCase();
}
async function findWwwIntake(db,requestId) {
  return db.prepare("SELECT a.decision_data FROM corp_crm_activities a JOIN corp_crm_deals d ON d.id=a.deal_id WHERE a.external_event_id=?")
    .bind("www-intake:"+requestId).first();
}
function canonicalWwwValue(value) {
  if(Array.isArray(value)) return value.map(canonicalWwwValue);
  if(value!==null&&typeof value==="object") return Object.fromEntries(Object.keys(value).sort().map(key=>[key,canonicalWwwValue(value[key])]));
  return value;
}
function storedWwwReceipt(row) {
  try { return JSON.parse(row.decision_data); } catch { return {}; }
}
function wwwReceipt(intakeId,requestId,kind,deduped) {
  return json({ok:true,intake_id:intakeId,request_id:requestId,deduped,intake_kind:kind,
    intake_persisted:true,submission_state:"PERSISTED",record_provenance:"cloudflare-d1-crm",
    telegram_skipped_probe:kind==="test",telegram_mode:"receipt_only"});
}
function replayWwwIntake(row,intakeId,requestId,payloadSha,kind) {
  const saved=storedWwwReceipt(row);
  // Historical receipts lack a payload hash: never authorize a changed or
  // unprovable replay. A signed operator migration may reconcile them later.
  if(saved.payload_sha256!==payloadSha || saved.intake_kind!==kind)
    return json({error:"INTAKE_REQUEST_CONFLICT",intake_persisted:false},409);
  return wwwReceipt(intakeId,requestId,kind,true);
}
// Synthetic probes are a separate, non-commercial D1 receipt contract.
const WWW_FIXTURE_CONTRACT="isolated-v1";
const WWW_FIXTURE_RETENTION_MS=30*24*60*60*1000;
function fixtureRequestId(requestId) {
  return /^RID-(E2E|PROBE)-[0-9]{10,20}$/.test(requestId) || /^RID-E2E-CNX-[A-F0-9]{16}$/.test(requestId);
}
function fixtureIdentity(body,requestId) {
  if(!fixtureRequestId(requestId)) return false;
  const m=body.metadata||{}, isE2e=requestId.startsWith("RID-E2E-");
  // Preserve the existing Connect synthetic fixture, without its old business
  // row creation. Its owner still needs to update the legacy Postgres preflight.
  if(requestId.startsWith("RID-E2E-CNX-")) return clean(body.organization,200)==="Noetfield Connect E2E Probe" &&
    clean(body.contact_name,100)==="Automated Connect E2E" &&
    ["e2e@noetfield.com","e2e@example.invalid"].includes(clean(body.contact_email,254).toLowerCase()) &&
    m.form_id==="nf_intake_e2e" && m.topic==="e2e" && m.intake_kind==="test" && m.pipeline==="nf_connect_e2e:production_verify" &&
    m.test_only===true && body.vector==="external-opportunities" && body.source==="web" && body.sku==="general";
  const expected=isE2e?["NF E2E Deploy Verify","NF E2E Bot","e2e@noetfield.com","nf_intake_e2e","e2e","nf_intake_e2e:deploy_verify"]:
    ["NF Probe Cron","NF Probe Bot","probe@noetfield.com","nf_probe_cron","probe","probe_cron:intake_e2e"];
  return clean(body.organization,200)===expected[0] && clean(body.contact_name,100)===expected[1] &&
    [expected[2],expected[2].replace("@noetfield.com","@example.invalid")].includes(clean(body.contact_email,254).toLowerCase()) &&
    m.form_id===expected[3] && m.topic===expected[4] && m.intake_kind==="test" && m.pipeline===expected[5] &&
    body.source==="api" && body.vector==="contact" && body.sku==="general";
}
async function findFixtureReceipt(db,requestId) {
  const cutoff=new Date(Date.now()-WWW_FIXTURE_RETENTION_MS).toISOString();
  return db.prepare("SELECT intake_id,payload_sha256 FROM corp_crm_www_test_receipts WHERE request_id=? AND created_at>=?").bind(requestId,cutoff).first();
}
function fixtureReceipt(intakeId,requestId,deduped) {
  return json({ok:true,request_id:requestId,intake_id:intakeId,deduped,intake_kind:"test",
    intake_persisted:true,submission_state:"PERSISTED",record_provenance:"cloudflare-d1-crm",
    receipt_scope:"synthetic-fixture",fixture_contract:WWW_FIXTURE_CONTRACT,
    telegram_delivered:false,telegram_skipped_probe:true,telegram_mode:"receipt_only",
    discord_delivered:false,email_delivered:false,email_ack:false});
}
function fixtureReplay(row,intakeId,requestId,payloadSha) {
  if(row.intake_id!==intakeId || row.payload_sha256!==payloadSha)
    return json({error:"INTAKE_REQUEST_CONFLICT",intake_persisted:false},409);
  return fixtureReceipt(intakeId,requestId,true);
}
async function handleFixtureIntake(env,body,requestId,intakeId,payloadSha) {
  if(!fixtureIdentity(body,requestId)) return json({error:"SYNTHETIC_FIXTURE_IDENTITY_REQUIRED",intake_persisted:false},422);
  let db;
  try {
    db=dbFor(env);
    const existing=await findFixtureReceipt(db,requestId);
    if(existing) return fixtureReplay(existing,intakeId,requestId,payloadSha);
    const now=new Date().toISOString();
    // Atomic per-day cap on this public, synthetic-only lane. Replays do not
    // reserve a second slot. No CRM entities, contact details, or notifications.
    const isProbe=requestId.startsWith("RID-PROBE-");
    const insert=db.prepare("INSERT INTO corp_crm_www_test_receipts(request_id,intake_id,payload_sha256,created_at) SELECT ?,?,?,? WHERE (SELECT COUNT(*) FROM corp_crm_www_test_receipts WHERE created_at>=? AND request_id LIKE ?)<?")
      .bind(requestId,intakeId,payloadSha,now,now.slice(0,10)+"T00:00:00.000Z",isProbe?"RID-PROBE-%":"RID-E2E-%",isProbe?256:32);
    // Retention is scoped only to this synthetic table, never CRM rows.
    const expire=db.prepare("DELETE FROM corp_crm_www_test_receipts WHERE created_at<?")
      .bind(new Date(Date.now()-WWW_FIXTURE_RETENTION_MS).toISOString());
    const results=await db.batch([expire,insert]);
    const stored=await findFixtureReceipt(db,requestId);
    if(!stored) return json({error:"SYNTHETIC_FIXTURE_DAILY_CAP",intake_persisted:false},429);
    if(stored.intake_id!==intakeId || stored.payload_sha256!==payloadSha)
      return json({error:"INTAKE_REQUEST_CONFLICT",intake_persisted:false},409);
    if(results?.[1]?.meta?.changes!==1) return fixtureReplay(stored,intakeId,requestId,payloadSha);
    return fixtureReceipt(intakeId,requestId,false);
  } catch(error) {
    if(db) try {
      const row=await findFixtureReceipt(db,requestId);
      if(row) return fixtureReplay(row,intakeId,requestId,payloadSha);
    } catch {}
    return json({error:"SYNTHETIC_FIXTURE_UNAVAILABLE",intake_persisted:false},503);
  }
}
async function handleWwwIntake(request,env) {
  const parsed=await readJson(request,MAX_BODY_BYTES); if(!parsed.ok) return parsed.response;
  const body=parsed.value;
  const organization=clean(body.organization,200),name=clean(body.contact_name,100);
  const email=clean(body.contact_email,254).toLowerCase(),message=clean(body.message,4000);
  if(!organization||!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)||message.length<3) {
    return json({error:"INTAKE_REQUIRED_FIELDS_MISSING",intake_persisted:false},422);
  }
  let requestId=clean(body.request_id||"",80).toUpperCase();
  if(!/^RID-[A-Z0-9-]{6,76}$/.test(requestId)) return json({error:"REQUEST_ID_INVALID",intake_persisted:false},422);
  const intakeId=await wwwIntakeId(requestId),kind=isTestIntake(body)?"test":"lead";
  const offer=clean(body.sku||"general",80)||"general",vector=clean(body.vector||"contact",80);
  const payloadSha=await sha256Hex(JSON.stringify([organization,name,email,message,offer,vector,kind,clean(body.source||"web",80),canonicalWwwValue(body.metadata||{})]));
  if(kind==="test") return handleFixtureIntake(env,body,requestId,intakeId,payloadSha);
  const owner=clean(env.CRM_OWNER||"Noetfield Revenue",120);
  let db;
  try {
    db=dbFor(env);
    const existing=await findWwwIntake(db,requestId);
    if(existing) return replayWwwIntake(existing,intakeId,requestId,payloadSha,kind);
    const now=new Date().toISOString(),normalizedName=normalizeName(organization);
    const accountId=crypto.randomUUID(),personId=crypto.randomUUID(),dealId=crypto.randomUUID(),activityId=crypto.randomUUID();
    const summary=["Source: www.noetfield.com intake.","Intake ID: "+intakeId,"Request ID: "+requestId,
      "Kind: "+kind,"Vector: "+clean(body.vector||"contact",80),"Offer/SKU: "+offer,"Message: "+message].join("\n").slice(0,2200);
    await db.batch([
      db.prepare("INSERT INTO corp_crm_accounts (id,normalized_name,name,website,kind,sector,owner,notes,created_at,updated_at) VALUES (?,?,?,'','buyer','other',?,?,?,?) ON CONFLICT(normalized_name) DO NOTHING")
        .bind(accountId,normalizedName,organization,owner,"Inbound www.noetfield.com inquiry; intake "+intakeId,now,now),
      db.prepare("INSERT INTO corp_crm_people (id,account_id,full_name,email,role,consent_marketing,source_ref,created_at) SELECT ?,a.id,?,?,'Inbound business contact',0,'https://www.noetfield.com/',? FROM corp_crm_accounts a WHERE a.normalized_name=? ON CONFLICT(account_id,email) WHERE email<>'' DO NOTHING")
        .bind(personId,name||"Name not provided",email,now,normalizedName),
      db.prepare("INSERT INTO corp_crm_deals (id,account_id,person_id,source_intake_id,offer,stage,estimated_minor,currency,owner,next_action,source_channel,summary,created_at,updated_at) SELECT ?,a.id,p.id,NULL,?,'NEW',0,'cad',?,?,'noetfield-www',?,?,? FROM corp_crm_accounts a JOIN corp_crm_people p ON p.account_id=a.id AND lower(p.email)=? WHERE a.normalized_name=?")
        .bind(dealId,offer,owner,kind==="test"?"Internal test record; no customer follow-up":"Review fit, assign an accountable owner, and confirm the next step",summary,now,now,email,normalizedName),
      db.prepare("INSERT INTO corp_crm_activities (id,deal_id,kind,actor,note,evidence_url,source_status,external_event_id,decision_data,created_at) VALUES (?,?,'NOTE','Noetfield www intake',?,'','SYSTEM_RECORDED',?,?,?)")
        .bind(activityId,dealId,(kind==="test"?"Internal test intake ":"New www inquiry ")+intakeId+" recorded in Cloudflare D1 CRM.","www-intake:"+requestId,JSON.stringify({intake_id:intakeId,request_id:requestId,intake_kind:kind,payload_sha256:payloadSha}),now)
    ]);
    const stored=await findWwwIntake(db,requestId);
    if(!stored) throw new Error("D1_WWW_INTAKE_READBACK_FAILED");
    if(storedWwwReceipt(stored).payload_sha256!==payloadSha) return json({error:"INTAKE_REQUEST_CONFLICT",intake_persisted:false},409);
    return wwwReceipt(intakeId,requestId,kind,false);
  } catch(error) {
    // D1 batch is transactional; after a racing UNIQUE collision or ambiguous
    // response, confirm the same payload won before acknowledging persistence.
    if(db) try {
      const stored=await findWwwIntake(db,requestId);
      if(stored) return replayWwwIntake(stored,intakeId,requestId,payloadSha,kind);
    } catch {}
    console.error("www intake D1 persist failed",error?.name||"Error");
    return json({error:"INTAKE_PERSIST_TEMPORARILY_UNAVAILABLE",intake_persisted:false},503);
  }
}
async function handleWwwIntakeStatus(env,url) {
  const requestId=clean(url.searchParams.get("request_id")||"",80).toUpperCase();
  if(!/^RID-[A-Z0-9-]{6,76}$/.test(requestId)) return json({error:"REQUEST_ID_INVALID"},422);
  try {
    if(fixtureRequestId(requestId)) {
      const row=await findFixtureReceipt(dbFor(env),requestId);
      if(!row) return json({found:false,request_id:requestId,intake_persisted:false},404);
      if(row.intake_id!==await wwwIntakeId(requestId)) return json({error:"INTAKE_STATUS_UNAVAILABLE"},503);
      return json({found:true,request_id:requestId,intake_id:row.intake_id,intake_persisted:true,
        submission_state:"PERSISTED",record_provenance:"cloudflare-d1-crm",receipt_scope:"synthetic-fixture",fixture_contract:WWW_FIXTURE_CONTRACT});
    }
    const stored=await findWwwIntake(dbFor(env),requestId);
    if(!stored) return json({found:false,request_id:requestId,intake_persisted:false},404);
    return json({found:true,request_id:requestId,intake_id:await wwwIntakeId(requestId),
      intake_persisted:true,submission_state:"PERSISTED",record_provenance:"cloudflare-d1-crm"});
  } catch { return json({error:"INTAKE_STATUS_UNAVAILABLE"},503); }
}

function mapNativeStage(stage,offer) {
  switch(stage) {
    case "NEW": return null;
    case "QUALIFYING": return "triage";
    case "SCOPE_SENT": return ["revenue_engine_build","growth_operating_partnership"].includes(offer)?"build_proposed":"diagnostic_proposed";
    case "SIGNED":
      if(offer==="revenue_system_diagnostic") return "diagnostic_won";
      if(offer==="revenue_engine_build") return "build_won";
      if(offer==="growth_operating_partnership") return "operating_partnership";
      return null;
    case "RETAINED": return "operating_partnership";
    case "LOST": return "closed_lost";
    default: return null;
  }
}
function safeCallbackUrl(value,env) {
  try { return new URL(value).toString()===safePublicCallback(env); } catch { return false; }
}
async function buildStageProjection(db,dealId) {
  return db.prepare("SELECT e.lead_id,e.callback_url,e.current_dtd_stage,d.stage,d.offer,d.revision FROM corp_crm_dtd_events e JOIN corp_crm_deals d ON d.id=e.deal_id WHERE d.id=?")
    .bind(dealId).first();
}
async function postStageCallback(callback,env) {
  const expectedUrl=safePublicCallback(env);
  if(!safeCallbackUrl(callback.callback_url,env)) return {status:"failed",http_status:0,stage:callback.stage};
  const secret=String(env.DEMAND_TO_DEAL_STAGE_WEBHOOK_SECRET||"");
  if(secret.length<32) return {status:"failed",http_status:0,stage:callback.stage};
  const eventId=await deterministicUuid(callback.lead_id+":"+String(callback.revision));
  const event={event_id:eventId,lead_id:callback.lead_id,previous_stage:callback.previous_stage,stage:callback.stage,
    occurred_at:callback.occurred_at||new Date().toISOString(),actor:"Noetfield Corporate CRM",source:"noetfield_corporate_crm"};
  const body=JSON.stringify(event),timestamp=String(Math.floor(Date.now()/1000));
  const signature=await hmacSha256Hex(secret,timestamp+"."+body);
  try {
    const response=await fetch(expectedUrl,{method:"POST",redirect:"manual",
      headers:{"content-type":"application/json",accept:"application/json","x-dtd-timestamp":timestamp,
        "x-dtd-signature":"sha256="+signature,"x-dtd-event-id":eventId},
      body,signal:AbortSignal.timeout(10000)});
    return {status:response.ok?"delivered":"failed",http_status:response.status,stage:callback.stage};
  } catch { return {status:"failed",http_status:0,stage:callback.stage}; }
}
async function recordCallbackResult(db,leadId,result) {
  await db.prepare("UPDATE corp_crm_dtd_events SET callback_status=?,callback_http_status=?,callback_attempted_at=?,current_dtd_stage=CASE WHEN ?='delivered' THEN ? ELSE current_dtd_stage END,updated_at=? WHERE lead_id=?")
    .bind(result.status,result.http_status||null,new Date().toISOString(),result.status,
      result.status==="delivered"?result.stage:"",new Date().toISOString(),leadId).run();
}
async function handleHealth(env) {
  try {
    const db=dbFor(env);
    await db.prepare("SELECT 1 AS ok FROM corp_crm_dtd_events LIMIT 1").first();
    let fixtureContract=null;
    try {
      await db.prepare("SELECT 1 AS ok FROM corp_crm_www_test_receipts LIMIT 1").first();
      fixtureContract=WWW_FIXTURE_CONTRACT;
    } catch {}
    return json({ok:true,service:"noetfield-dtd-crm",database:"cloudflare-d1",d1_database:"demand-to-deal-leads",www_fixture_receipt_contract:fixtureContract});
  } catch { return json({ok:false,service:"noetfield-dtd-crm",database:"unavailable"},503); }
}
async function handleSummary(db,days) {
  if(![7,30,90,180,365].includes(days)) return json({error:"INVALID_REPORTING_WINDOW"},422);
  const cutoff=new Date(Date.now()-days*86400000).toISOString();
  const metrics=await db.prepare("SELECT COUNT(*) AS inquiries,COUNT(DISTINCT account_id) AS accounts,COUNT(DISTINCT person_id) AS contacts,COUNT(DISTINCT deal_id) AS deals,SUM(CASE WHEN notification_status='provider_accepted' THEN 1 ELSE 0 END) AS internal_notifications_provider_accepted,SUM(CASE WHEN notification_status='failed' THEN 1 ELSE 0 END) AS internal_notification_failures,SUM(CASE WHEN callback_status='delivered' THEN 1 ELSE 0 END) AS stage_callbacks_delivered,SUM(CASE WHEN callback_status='failed' THEN 1 ELSE 0 END) AS stage_callback_failures FROM corp_crm_dtd_events WHERE created_at>=?")
    .bind(cutoff).first();
  const byStage=await db.prepare("SELECT d.stage,COUNT(*) AS deals,SUM(d.estimated_minor) AS estimated_pipeline_minor,d.currency FROM corp_crm_dtd_events e JOIN corp_crm_deals d ON d.id=e.deal_id WHERE e.created_at>=? GROUP BY d.stage,d.currency ORDER BY d.stage,d.currency").bind(cutoff).all();
  const byOffer=await db.prepare("SELECT d.offer,COUNT(*) AS deals FROM corp_crm_dtd_events e JOIN corp_crm_deals d ON d.id=e.deal_id WHERE e.created_at>=? GROUP BY d.offer ORDER BY deals DESC").bind(cutoff).all();
  const notifications=await db.prepare("SELECT notification_status,COUNT(*) AS events FROM corp_crm_dtd_events WHERE created_at>=? GROUP BY notification_status").bind(cutoff).all();
  const callbacks=await db.prepare("SELECT callback_status,COUNT(*) AS events FROM corp_crm_dtd_events WHERE created_at>=? GROUP BY callback_status").bind(cutoff).all();
  return json({
    schema:"noetfield.corporate-crm.demand-to-deal-summary.v1",source_system:"demand-to-deal",
    window_days:days,generated_at:new Date().toISOString(),
    metrics:Object.fromEntries(Object.entries(metrics||{}).map(([key,value])=>[key,Number(value||0)])),
    by_stage:byStage.results||[],by_offer:byOffer.results||[],
    notification_states:notifications.results||[],callback_states:callbacks.results||[],
    data_quality:{revenue_claims:"NOT_INFERRED_FROM_INQUIRY_OR_ESTIMATED_PIPELINE",
      estimated_amounts:"ZERO_UNTIL_A_HUMAN_UPDATES_THE_DEAL",customer_pii_included:false,
      source_of_truth:"NOETFIELD_CORPORATE_CRM_ON_CLOUDFLARE_D1"}
  });
}
async function handleDeals(db,limit) {
  const rows=await db.prepare("SELECT d.id,a.name AS account_name,d.offer,d.stage,d.estimated_minor,d.currency,d.owner,d.next_action,d.next_date,d.summary,d.accepted_scope_url,d.revision,d.created_at,d.updated_at,e.lead_id,e.notification_status,e.callback_status FROM corp_crm_dtd_events e JOIN corp_crm_deals d ON d.id=e.deal_id JOIN corp_crm_accounts a ON a.id=d.account_id ORDER BY d.updated_at DESC LIMIT ?")
    .bind(limit).all();
  return json(rows.results||[]);
}
async function handleDealStage(db,request,match,user,env) {
  if(!UUID_RE.test(match[1])) return json({error:"DEAL_ID_INVALID"},422);
  if(!requireSameOrigin(request)) return json({error:"SAME_ORIGIN_REQUIRED"},403);
  const parsed=await readJson(request); if(!parsed.ok) return parsed.response;
  const value=parsed.value,stage=clean(value.stage,40),owner=clean(value.owner||user.email,120);
  const nextAction=clean(value.next_action||"",400),amount=Number(value.estimated_minor||0);
  const expectedRevision=Number(value.expected_revision),nextDate=value.next_date?clean(value.next_date,10):null;
  const scopeUrl=clean(value.accepted_scope_url||"",1000);
  if(!NATIVE_STAGES.has(stage)||!owner||!nextAction||!Number.isInteger(amount)||amount<0||amount>1000000000000
    ||!Number.isInteger(expectedRevision)||expectedRevision<0||(nextDate&&!/^\d{4}-\d{2}-\d{2}$/.test(nextDate))) return json({error:"INVALID_DEAL_UPDATE"},422);
  if(["SIGNED","IN_DELIVERY","DELIVERED","RETAINED"].includes(stage)) {
    try {
      const parsedScope=new URL(scopeUrl);
      if(parsedScope.protocol!=="https:"||parsedScope.username||parsedScope.password||/localhost|127\.0\.0\.1|192\.168\.|10\./i.test(parsedScope.hostname)) throw new Error("invalid");
    } catch { return json({error:"SIGNED_SCOPE_EVIDENCE_REQUIRED"},422); }
  }
  const now=new Date().toISOString();
  const update=db.prepare("UPDATE corp_crm_deals SET stage=?,owner=?,next_action=?,next_date=?,estimated_minor=?,summary=?,accepted_scope_url=?,revision=revision+1,updated_at=? WHERE id=? AND revision=? AND source_channel='demand-to-deal'")
    .bind(stage,owner,nextAction,nextDate,amount,clean(value.summary||"",2200),scopeUrl,now,match[1],expectedRevision);
  const activity=db.prepare("INSERT INTO corp_crm_activities (id,deal_id,kind,actor,note,evidence_url,source_status,created_at) SELECT ?,id,'NOTE','Noetfield Corporate CRM',?,?, 'OPERATOR_REPORTED',? FROM corp_crm_deals WHERE id=? AND revision=?")
    .bind(crypto.randomUUID(),"Deal updated to "+stage+". Next action: "+nextAction,scopeUrl,now,match[1],expectedRevision+1);
  const results=await db.batch([update,activity]);
  if(Number(results?.[0]?.meta?.changes||0)!==1) {
    const current=await db.prepare("SELECT revision FROM corp_crm_deals WHERE id=? AND source_channel='demand-to-deal'").bind(match[1]).first();
    if(!current) return json({error:"DTD_DEAL_NOT_FOUND"},404);
    return json({error:"DEAL_REVISION_CONFLICT"},409);
  }
  const projection=await buildStageProjection(db,match[1]);
  let callbackResult={status:"no_equivalent_stage"};
  if(projection) {
    const targetStage=mapNativeStage(projection.stage,projection.offer);
    if(targetStage&&targetStage!==projection.current_dtd_stage) {
      const callback={lead_id:projection.lead_id,callback_url:projection.callback_url,
        previous_stage:projection.current_dtd_stage,stage:targetStage,revision:projection.revision,occurred_at:now};
      callbackResult=await postStageCallback(callback,env);
      await recordCallbackResult(db,callback.lead_id,callbackResult);
    }
  }
  const saved=await db.prepare("SELECT id,stage,revision,offer FROM corp_crm_deals WHERE id=?").bind(match[1]).first();
  return json({ok:true,deal:saved,callback:callbackResult});
}
async function syncDealStage(db,dealId,env) {
  const projection=await buildStageProjection(db,dealId);
  if(!projection) return {status:"no_equivalent_stage"};
  const targetStage=mapNativeStage(projection.stage,projection.offer);
  if(!targetStage||targetStage===projection.current_dtd_stage) return {status:"no_equivalent_stage"};
  const result=await postStageCallback({lead_id:projection.lead_id,callback_url:projection.callback_url,
    previous_stage:projection.current_dtd_stage,stage:targetStage,revision:projection.revision,
    occurred_at:new Date().toISOString()},env);
  await recordCallbackResult(db,projection.lead_id,result);
  return result;
}
async function retryNotification(db,leadId,env) {
  const details=await db.prepare("SELECT e.lead_id,e.event_id,a.name AS account_name,p.full_name AS contact_name,p.email AS contact_email,d.offer,d.id AS deal_id FROM corp_crm_dtd_events e JOIN corp_crm_accounts a ON a.id=e.account_id JOIN corp_crm_people p ON p.id=e.person_id JOIN corp_crm_deals d ON d.id=e.deal_id WHERE e.lead_id=?")
    .bind(leadId).first();
  if(!details) return null;
  const result=await sendOpsNotification(env,details,details.event_id);
  await db.prepare("UPDATE corp_crm_dtd_events SET notification_status=?,notification_message_id=?,notification_error=?,updated_at=? WHERE lead_id=?")
    .bind(result.status,result.message_id,result.error,new Date().toISOString(),leadId).run();
  return result;
}
async function handleAdminApi(request,env,url,user) {
  const db=dbFor(env);
  if(request.method==="GET"&&url.pathname==="/api/summary") return handleSummary(db,Number(url.searchParams.get("days")||90));
  if(request.method==="GET"&&url.pathname==="/api/deals") {
    const limit=Math.min(200,Math.max(1,Number(url.searchParams.get("limit")||100)));
    if(!Number.isInteger(limit)) return json({error:"INVALID_LIMIT"},422);
    return handleDeals(db,limit);
  }
  const stageMatch=url.pathname.match(/^\/api\/deals\/([0-9a-f-]{36})\/stage$/i);
  if(request.method==="POST"&&stageMatch) return handleDealStage(db,request,stageMatch,user,env);
  const syncMatch=url.pathname.match(/^\/api\/deals\/([0-9a-f-]{36})\/sync-stage$/i);
  if(request.method==="POST"&&syncMatch) {
    if(!UUID_RE.test(syncMatch[1])) return json({error:"DEAL_ID_INVALID"},422);
    if(!requireSameOrigin(request)) return json({error:"SAME_ORIGIN_REQUIRED"},403);
    try {
      const result=await syncDealStage(db,syncMatch[1],env);
      return json({ok:result.status==="delivered"||result.status==="no_equivalent_stage",callback:result},result.status==="failed"?502:200);
    } catch { return json({error:"STAGE_CALLBACK_RETRY_FAILED"},503); }
  }
  const noticeMatch=url.pathname.match(/^\/api\/notifications\/([0-9a-f-]{36})\/retry$/i);
  if(request.method==="POST"&&noticeMatch) {
    if(!UUID_RE.test(noticeMatch[1])) return json({error:"LEAD_ID_INVALID"},422);
    if(!requireSameOrigin(request)) return json({error:"SAME_ORIGIN_REQUIRED"},403);
    try {
      const result=await retryNotification(db,noticeMatch[1],env);
      if(!result) return json({error:"DTD_EVENT_NOT_FOUND"},404);
      return json({ok:result.status==="provider_accepted",notification:result});
    } catch { return json({error:"NOTIFICATION_RETRY_FAILED"},503); }
  }
  return json({error:"NOT_FOUND"},404);
}
async function withSecureAssetHeaders(request,env) {
  if(!env.ASSETS) return json({error:"ASSETS_NOT_CONFIGURED"},404);
  const response=await env.ASSETS.fetch(request),secured=new Response(response.body,response);
  secured.headers.set("x-content-type-options","nosniff");
  secured.headers.set("referrer-policy","no-referrer");
  secured.headers.set("x-frame-options","DENY");
  secured.headers.set("content-security-policy","default-src 'self'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'; object-src 'none'; img-src 'self' data:; style-src 'self'; script-src 'self'; connect-src 'self'; upgrade-insecure-requests");
  if(new URL(request.url).pathname==="/"||new URL(request.url).pathname.endsWith(".html")) secured.headers.set("cache-control","no-store");
  return secured;
}
export default {
  async fetch(request,env) {
    const url=new URL(request.url);
    if(request.method==="GET"&&url.pathname==="/health") return handleHealth(env);
    if(url.hostname==="crm-ingest.noetfield.com") {
      if(url.pathname==="/api/intake") {
        if(request.method!=="POST") return json({error:"METHOD_NOT_ALLOWED"},405);
        return handleWwwIntake(request,env);
      }
      if(url.pathname==="/api/intake/status") {
        if(request.method!=="GET") return json({error:"METHOD_NOT_ALLOWED"},405);
        return handleWwwIntakeStatus(env,url);
      }
      if(url.pathname==="/api/corporate-crm/integrations/demand-to-deal/webhook") {
        if(request.method!=="POST") return json({error:"METHOD_NOT_ALLOWED"},405);
        return handleDtdWebhook(request,env);
      }
      return json({error:"NOT_FOUND"},404);
    }
    if(url.hostname!=="crm.noetfield.com") return json({error:"HOST_NOT_ALLOWED"},404);
    if(url.pathname==="/api/corporate-crm/integrations/demand-to-deal/webhook") return json({error:"INGEST_HOST_REQUIRED"},404);
    if(url.pathname.startsWith("/api/")) {
      const user=await requireAdmin(request,env);
      if(user instanceof Response) return user;
      return handleAdminApi(request,env,url,user);
    }
    if(request.method!=="GET"&&request.method!=="HEAD") return json({error:"METHOD_NOT_ALLOWED"},405);
    const user=await requireAdmin(request,env);
    if(user instanceof Response) return user;
    return withSecureAssetHeaders(request,env);
  }
};
export {
  constantTimeEqual,hmacSha256Hex,verifyCloudflareAccess,validateDtdEvent,
  safePublicCallback,mapNativeStage,buildIngestBatch
};
