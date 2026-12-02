/* Local-only, self-reported discussion guide. No network or persistence. */
(function(){
"use strict";
var q={
"cybersecurity":["Do you have a current inventory of critical systems and their owners?","Have privileged access and MFA enforcement been reviewed?","Have backups been restored and tested recently?","Is there a documented incident response plan with assigned owners?","Are endpoint and SaaS security settings reviewed regularly?"],
"technology-assessment":["Do you maintain an application and cost inventory?","Are critical workflows and handoffs documented?","Do software owners review adoption and duplicate subscriptions?","Are integration failures detected and assigned to an owner?","Is there a prioritized technology investment roadmap?"],
"applied-ai":["Is there an inventory of AI applications and agent tools?","Are agent identities and tool permissions scoped?","Are approved data boundaries and retention rules documented?","Are AI workflows tested for unsafe behavior and failure cases?","Is there an accountable human owner for changes and incidents?"]};
var form=document.getElementById("clinicDiagnostic"),focus=document.getElementById("cv-type"),questions=document.getElementById("cv-questions"),result=document.getElementById("cv-result");
if(!form||!focus||!questions||!result)return;
function node(tag,value){var e=document.createElement(tag);if(value)e.textContent=value;return e}
function render(){questions.replaceChildren();result.hidden=true;var items=q[focus.value];items.forEach(function(question,i){var fs=node("fieldset");fs.className="cv-question";fs.append(node("legend",question));["yes","no","unsure"].forEach(function(v){var label=node("label");var input=node("input");input.type="radio";input.name="q"+i;input.value=v;input.required=true;label.append(input,document.createTextNode(v==="yes"?"Yes":v==="no"?"No":"Unsure"));fs.append(label)});questions.append(fs)})}
focus.addEventListener("change",render);
form.addEventListener("submit",function(e){e.preventDefault();var values=new FormData(form),pending=[];q[focus.value].forEach(function(question,i){if(values.get("q"+i)!=="yes")pending.push(question)});result.replaceChildren();result.append(node("h3",pending.length?"Areas worth discussing":"No gaps reported in these five questions"));result.append(node("p",pending.length+" of 5 answers need further evidence or review. This is not a security score."));if(pending.length){var ul=node("ul");ul.className="cv-result-list";pending.forEach(function(s){ul.append(node("li",s))});result.append(ul)}result.append(node("p","Even affirmative answers are self-reported and have not been verified."));var a=node("a","Discuss this focus with Noetfield");a.className="cv-link";a.href="/clinic/contact/?topic="+encodeURIComponent(focus.value);result.append(a);result.hidden=false;result.focus({preventScroll:true});result.scrollIntoView({block:"nearest",behavior:"auto"})});render();form.querySelector('button[type="submit"]').disabled=false;
})();

/* Select only known Clinic offers, no personal data in URL. */
(function(){var f=document.getElementById("nfClinicIntake");if(!f)return;var s=f.querySelector('[name="topic"]'),t=new URLSearchParams(location.search).get("topic");if(s&&t&&Array.from(s.options).some(function(o){return o.value===t}))s.value=t})();
