import test from 'node:test';import assert from 'node:assert/strict';import fs from 'node:fs';const read=p=>fs.readFileSync(new URL('../'+p,import.meta.url),'utf8');const c=JSON.parse(read('solutions/catalog.json')),a=JSON.parse(read('governance/www-public-artifact-v1.json')),i=JSON.parse(read('governance/ROUTE_INVENTORY.json'));test('each canonical offer has a published, scoped buyer journey with original price and acceptance',()=>{for(const o of c.offers){const path=new URL(o.detailUrl).pathname;const f=path.slice(1)+'index.html';const h=read(f);assert.ok(a.static_files.includes(f));assert.ok(i.routes.some(x=>x.path===path));assert.ok(read('sitemap.xml').includes(o.detailUrl));assert.ok(read('solutions/index.html').includes(path));assert.ok(h.includes('offer='+o.id));assert.ok(h.includes('An enquiry is not a purchase'));assert.ok(h.includes(o.price===null?'Custom quote':'From US$'+o.price.toLocaleString('en-US')));assert.ok(o.commercialProfile.buyer&&o.commercialProfile.inputs&&o.commercialProfile.expansion);}});test('sitemap entries include canonical metadata and intake requires real narrative',()=>{for(const o of c.offers){assert.match(read('sitemap.xml').split(o.detailUrl)[1].slice(0,160),/<changefreq>monthly<\/changefreq>/);}const js=read('assets/noetfield-collaboration-entry.js');assert.ok(!js.includes('proposalField.value="Division:'));assert.ok(js.includes('proposal.length<24'));assert.doesNotThrow(()=>new Function(js));});

test("commercial catalog routes every existing offer directly to the editable engineering buyer form",()=>{
 const catalog=JSON.parse(read('solutions/catalog.json')),home=read('index.html'),eng=read('engineering/index.html');
 assert.equal(catalog.intake.url,'/engineering/#project-enquiry');assert.equal(catalog.intake.vector,'web-intake');
 const source=read('solutions/index.html');
 for (const o of catalog.offers) {
  const detail=read(new URL(o.detailUrl).pathname.slice(1)+'index.html');
  for(const page of [source,detail]){
   const links=[...page.matchAll(/href="([^"]+)"/g)].map(m=>m[1].replaceAll('&amp;','&')).filter(h=>h.includes('offer='+o.id+'&'));
   assert.ok(links.length>0,o.id);
   for(const href of links){const url=new URL(href,'https://www.noetfield.com');assert.equal(url.pathname,'/engineering/');assert.equal(url.hash,'#project-enquiry');assert.equal(url.searchParams.get('division'),o.division);assert.ok(url.searchParams.get('practice'));assert.ok(url.searchParams.get('engagement')); }
  }
  assert.ok(eng.includes('option value="'+o.id+'"'),o.id);
 }
 assert.doesNotMatch(source,/href="\/work-with-us\/\?role=(?:client|technology)[^"]*#collab-apply"/);
 assert.match(eng,/name="consent" required/);
 assert.match(eng,/form.reportValidity\(\)/);
 assert.match(eng,/consent_purpose:"respond_to_engineering_enquiry"/);
 assert.equal((home.match(/source=solution-finder#project-enquiry/g)||[]).length,10);
 assert.match(read('assets/noetfield-solution-finder.js'),/sessionStorage.setItem\(key,JSON.stringify/);
 assert.doesNotMatch(home,/source=solution-finder[^"]*(?:brief|requirements)=/);
});

import vm from 'node:vm';
const buyerScripts=html=>[...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m=>m[1]).filter(s=>s.includes('engineering-form'));
function exerciseBuyer(search,draft,now=Date.now()){
 const optionValues=[...read('engineering/index.html').matchAll(/<option value="([^"]+)">/g)].map(m=>m[1]);
 const mkSelect=(value)=>({value,options:optionValues.map(value=>({value}))});
 const submitted=[],handlers={},fields={offer:mkSelect('custom'),engagement:mkSelect('direct'),brief:{value:''},consent:{checked:false}};
 const form={elements:fields,dataset:{},querySelector:()=>({}),addEventListener:(name,fn)=>handlers[name]=fn,reportValidity:()=>{submitted.push('validated');return false}};
 const practice={hidden:true,textContent:''},status={hidden:true};
 const nav={querySelectorAll:()=>[]},button={addEventListener:()=>{}};
 const storage=new Map(draft?[['nf:buyer-draft:v1',JSON.stringify(draft)]]:[]);
 const callbacks=[];
 const ctx={URLSearchParams,URL,Date:{now:()=>now},location:{search},window:{NFIntakeCore:{postIntake:()=>{submitted.push('sent')}}},sessionStorage:{getItem:k=>storage.get(k)||null,removeItem:k=>storage.delete(k)},document:{addEventListener:(type,fn)=>callbacks.push(fn),getElementById:id=>({'engineering-form':form,'practice-context':practice,'form-status':status,'engineering-nav':nav}[id]),querySelector:()=>button,querySelectorAll:()=>[]}};
 for(const script of buyerScripts(read('engineering/index.html')))vm.runInNewContext(script,ctx);
 callbacks.forEach(fn=>fn());
 return {fields,practice,storage,submitted,handlers};
}
test('existing engineering entry point applies exact catalog offer, practice and engagement without submitting',()=>{
 const b=exerciseBuyer('?offer=agent-ready-api&practice=agent-enablement&engagement=direct&division=runtime&source=commercial-catalog');
 assert.equal(b.fields.offer.value,'agent-ready-api');assert.equal(b.fields.engagement.value,'direct');assert.equal(b.practice.textContent,'Project focus: Agent Enablement');assert.equal(b.fields.brief.value,'');assert.equal(b.fields.consent.checked,false);assert.deepEqual(b.submitted,[]);
 const n=exerciseBuyer('?offer=rwa-platform&practice=rwa-engineering&engagement=direct&division=rwa&source=commercial-catalog');
 assert.equal(n.fields.offer.value,'rwa-platform');assert.equal(n.practice.textContent,'Project focus: RWA and onchain engineering');assert.deepEqual(n.submitted,[]);
});
test('finder draft is one-time, exact-context, expiring and never auto-consents or submits',()=>{
 const now=Date.now(),brief='Automate invoice follow-up and connect our CRM',draft={offer:'agent-workflow',practice:'agent-enablement',engagement:'direct',brief,at:now};
 const search='?offer=agent-workflow&practice=agent-enablement&engagement=direct&source=solution-finder';
 const b=exerciseBuyer(search,draft,now);
 assert.equal(b.fields.offer.value,'agent-workflow');assert.equal(b.fields.brief.value,brief);assert.equal(b.storage.size,0);assert.equal(b.fields.consent.checked,false);assert.deepEqual(b.submitted,[]);
 for(const wrong of [{...draft,offer:'other'},{...draft,at:now-600001},{...draft,at:now+1},{...draft,brief:'x'.repeat(4001)}]){
  const d=exerciseBuyer(search,wrong,now);assert.equal(d.fields.brief.value,'');assert.equal(d.storage.size,0);assert.deepEqual(d.submitted,[]);
 }
 const c=exerciseBuyer(search.replace('source=solution-finder','source=commercial-catalog'),draft,now);assert.equal(c.fields.brief.value,'');
});

test('actual finder event handler transfers only selected same-origin request to buyer prefill',()=>{
 const html=read('index.html'),rows=[...html.matchAll(/<li class="nf-gateway-row" id="(outcome-\d+)" data-area="(\d+)" data-keywords="([^"]+)"><div><h3>([^<]+)<\/h3>/g)].map(m=>({id:m[1],dataset:{area:m[2],keywords:m[3]},h3:m[4],details:{open:false},querySelector(selector){return selector==='h3'?{textContent:this.h3}:this.details},scrollIntoView(){}}));
 assert.equal(rows.length,11);const btns=Array.from({length:5},(_,i)=>({dataset:{area:String(i)},setAttribute(){},addEventListener(){}}));
 const choices=Array.from({length:11},()=>({setAttribute(){},addEventListener(){}}));
 const nav={querySelectorAll:()=>btns},opts={querySelectorAll:()=>choices},explorer={dataset:{}};
 const root={querySelector:selector=>({'.nf-solution-nav':nav,'.nf-solution-options':opts,'.nf-solution-explorer':explorer}[selector])};
 const listeners={},form={addEventListener:(name,fn)=>listeners[name]=fn},list={closest:()=>root,querySelectorAll:()=>rows,contains:()=>true,addEventListener:(name,fn)=>listeners[name]=fn},status={},input={value:''};
 const storage=new Map(),location={href:'https://www.noetfield.com/',origin:'https://www.noetfield.com',hash:''};
 const ctx={URL,location,window:{addEventListener(){}},sessionStorage:{setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},document:{getElementById:id=>({'nf-gateway-form':form,'nf-gateway-query':input,'nf-gateway-status':status,'nf-gateway-list':list}[id])}};
 vm.runInNewContext(read('assets/noetfield-solution-finder.js'),ctx);
 const brief='Automate invoice follow-up and connect our CRM';input.value=brief;listeners.submit({preventDefault(){}});
 assert.match(status.textContent,/Showing 1 of 3 matching solutions/);assert.equal(rows.find(r=>r.id==='outcome-7').hidden,false);
 const link=html.slice(html.indexOf('id="outcome-7"'),html.indexOf('id="outcome-8"')).match(/href="([^"]*source=solution-finder#project-enquiry)"/)[1].replaceAll('&amp;','&');
 const href=new URL(link,location.href).href;listeners.click({target:{closest:()=>({href})}});
 const draft=JSON.parse(storage.get('nf:buyer-draft:v1'));assert.equal(draft.brief,brief);assert.equal(draft.offer,'agent-workflow');
 assert.ok(!href.includes(encodeURIComponent(brief)));
 const prefill=exerciseBuyer(new URL(href).search,draft,draft.at);assert.equal(prefill.fields.brief.value,brief);assert.equal(prefill.fields.offer.value,'agent-workflow');assert.deepEqual(prefill.submitted,[]);
 storage.clear();listeners.click({target:{closest:()=>({href:'https://external.invalid/engineering/?source=solution-finder#project-enquiry'})}});assert.equal(storage.size,0);
});
