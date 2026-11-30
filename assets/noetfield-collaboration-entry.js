/* Corporate collaboration intake. Reuses the single NFIntakeCore POST contract. */
(function () {
 "use strict";
 var roles = ["founder","specialist","agent","startup","client","technology","strategic","investor"];
 var areaForRole={founder:"build-business",specialist:"workforce",agent:"workforce",startup:"build-business",client:"transform-operations",technology:"transform-operations",strategic:"portfolio",investor:"portfolio"};
 function qs(name){try{return new URLSearchParams(location.search).get(name)||""}catch(_){return ""}}
 function event(name,props){
   // First-party analytics are opt-in. Do not emit page views or role events before consent.
   var consent=document.querySelector('#nfCorporateCollaborationForm [name="consent"]');
   if(!consent||!consent.checked)return;
   try{fetch("/api/analytics/event",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({event:name,source:"www-corporate-collaboration",page:location.pathname,properties:props||{}}),keepalive:true,credentials:"omit"}).catch(function(){})}catch(_){}
 }
 function init(){
  var form=document.getElementById("nfCorporateCollaborationForm");
  if(!form || !window.NFIntakeCore)return;
  var status=document.getElementById("nfCorporateCollaborationStatus");
  var role=form.elements.namedItem("role"),area=form.elements.namedItem("area"),buttons=document.querySelectorAll("[data-collab-role]");
  var pending=false;
  function selectRole(next,scroll){
   if(!roles.includes(next))return;
   role.value=next;
   if(!area.value)area.value=areaForRole[next];
   buttons.forEach(function(button){button.setAttribute("aria-pressed",String(button.getAttribute("data-collab-role")===next))});
   event("collaboration_role_selected",{role:next});
   if(scroll){form.scrollIntoView({behavior:window.matchMedia("(prefers-reduced-motion: reduce)").matches?"auto":"smooth",block:"start"});role.focus({preventScroll:true})}
  }
  buttons.forEach(function(button){button.setAttribute("aria-pressed","false");button.addEventListener("click",function(){selectRole(button.getAttribute("data-collab-role"),true)})});
  role.addEventListener("change",function(){selectRole(role.value,false)});
  var pre=qs("role")||qs("participant");if(roles.includes(pre))selectRole(pre,false);
  var offerIds=["white-label-sprint","agent-ready-api","agent-reliability","locale-ready","language-benchmark","locops-connect","global-ai-pilot","applied-ai-build","agent-workflow","inference-tune","model-evaluation","governance-assessment","investor-pilot","rwa-feasibility","tokenization-prototype","enterprise-ai","agentic-os","financial-infrastructure","rwa-platform","dedicated-capacity","runtime-license","marketplace-build"];
  var divisionIds=["engineering","products","agentic","runtime","assurance","rwa","finance","platforms"];
  var division=divisionIds.includes(qs("division"))?qs("division"):"";
  var engagementIds=["direct","subcontract","white-label","augmentation","managed","partner"];
  var offer=offerIds.includes(qs("offer"))?qs("offer"):"";
  var engagement=engagementIds.includes(qs("engagement"))?qs("engagement"):"";
  if(division==="rwa")area.value="onchain";
  var focusByTrack={"rwa":["private-credit","real-estate","sme","equipment","trade-finance","asset-management","issuer-investor","servicing","digital-capital"],"rwa-partner":["issuers","legal","identity","custody","servicers","integrators"],"representation":["market-entry","technology-representation","local-delivery"],"executive":["managing-director","commercial-director","technical-delivery","partnerships","rwa-engineering","cto","growth","corporate-development","ai-localization","finance-operations"],"capital":["equity","licensing","joint-venture"]};
  var track=Object.prototype.hasOwnProperty.call(focusByTrack,qs("track"))?qs("track"):"";
  var focus=track&&focusByTrack[track].includes(qs("focus"))?qs("focus"):"";
  if(track==="rwa"||track==="rwa-partner")area.value="onchain";
  if(track==="executive")area.value="workforce";
  if(offer||engagement||division||track){var selection=document.getElementById("nfSelectedEngineeringOffer");if(selection){var suffix=(engagement?" · "+engagement:"")+(focus?" · "+focus.replace(/-/g," "):"");selection.hidden=false;selection.textContent="Selected: "+(offer||division||track||"custom").replace(/-/g," ")+suffix+". Describe your project below.";if(offer){fetch("/solutions/catalog.json",{credentials:"same-origin"}).then(function(res){if(!res.ok)throw Error("catalog");return res.json()}).then(function(c){var found=Array.isArray(c.offers)&&c.offers.find(function(o){return o.id===offer});if(found){selection.textContent=found.name+(Number.isFinite(found.price)?" — from US$"+found.price.toLocaleString("en-US"):" — custom quote")+suffix+". No payment is taken here.";}}).catch(function(){})}}}
  event("collaboration_page_view",{entry:qs("utm_source")||"direct"});
  form.addEventListener("submit",function(e){
   e.preventDefault();
   if(pending||!form.reportValidity())return;
   var val=function(name){return String(form.elements.namedItem(name).value||"").trim()};
   var selected=val("role"),scope=val("area"),name=val("name"),email=val("email"),org=val("organization"),proposal=val("proposal"),evidence=val("evidence");
   if(!roles.includes(selected)||!form.elements.namedItem("consent").checked)return;
   if(proposal.length<24){form.elements.namedItem("proposal").setCustomValidity("Describe your project in at least 24 characters.");form.reportValidity();form.elements.namedItem("proposal").setCustomValidity("");return;}
   var msg="Noetfield corporate collaboration request\nCommercial track: "+(track||"general")+"\nFocus: "+(focus||"unspecified")+"\nRole: "+selected+"\nArea: "+scope+"\nCorporate division: "+(division||"unspecified")+"\nOffer: "+(offer||"custom")+"\nEngagement: "+(engagement||"unspecified")+"\nResponsible contact: "+name+" <"+email+">\nOrganization: "+org+"\nProposal: "+proposal+"\nPublic evidence URL: "+(evidence||"None")+"\nContact consent: yes";
   pending=true;event("collaboration_submit_started",{role:selected,area:scope});
   window.NFIntakeCore.submitAsync({
    organization:org,contact_name:name,contact_email:email,message:msg,vector:"work-with-us",sku:"general",
    metadata:{page:location.pathname,form_id:"nfCorporateCollaborationForm",program_lane:selected,role:selected,area:scope,engineering_offer:offer,engagement_model:engagement,corporate_division:division,commercial_track:track,commercial_focus:focus,evidence_url:evidence,consent:true,consent_purpose:"respond_to_corporate_collaboration_request",utm_source:qs("utm_source"),utm_medium:qs("utm_medium"),utm_campaign:qs("utm_campaign"),referral_code:qs("ref"),intake_status:"REVIEW_REQUESTED"},
    submitBtn:form.querySelector('button[type="submit"]'),statusEl:status,
    labels:{idle:"Send proposal",loading:"Recording request…",done:"Request recorded"},
    successCopy:{headline:"Your proposal was recorded",detail:"The existing Noetfield intake system returned a persisted reference. A responsible operator can assess the next step. This is not a contract or an automated work assignment."},
    errorCopy:{mailSubject:"Noetfield corporate collaboration: "+selected,mailBody:msg},
    onSuccess:function(data){event("collaboration_submit_persisted",{role:selected,area:scope,has_intake_id:!!data.intake_id})},
    onPending:function(){event("collaboration_submit_unpersisted",{role:selected,area:scope})},
    onError:function(){event("collaboration_submit_failed",{role:selected,area:scope})}
   }).then(function(data){if(data&&data.intake_persisted===false){pending=false;var submit=form.querySelector('button[type="submit"]');if(submit){submit.disabled=false;submit.textContent="Retry to save request"}}}).catch(function(){pending=false});
  });
 }
 function initRoi(){var root=document.getElementById("nfEngineeringRoi");if(!root)return;var result=document.getElementById("nfEngineeringRoiResult");var read=function(name){var input=root.querySelector('[name="'+name+'"]');if(!input||input.value===""||!input.checkValidity())return NaN;return Number(input.value)};var money=function(n){return n.toLocaleString("en-US",{style:"currency",currency:"USD",maximumFractionDigits:0})};function calculate(){var values=["opportunities","conversion","contribution","running","fee"].map(read);if(values.some(function(v){return !Number.isFinite(v)})){result.textContent="Enter valid nonnegative values within the displayed input limits.";return;}var net=values[0]*values[1]/100*values[2]-values[3];result.textContent=money(net)+" estimated net monthly contribution; "+(net>0?(values[4]/net).toFixed(1)+" months theoretical payback.":"no positive payback under these assumptions.");}root.addEventListener("input",calculate);calculate();}function start(){initRoi();init()}if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",start);else start();
})();
