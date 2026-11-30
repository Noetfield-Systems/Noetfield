import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
const read=p=>fs.readFileSync(new URL('../'+p,import.meta.url),'utf8');
const catalog=JSON.parse(read('solutions/catalog.json')),manifest=JSON.parse(read('corporate.json')),html=read('solutions/index.html'),js=read('assets/noetfield-collaboration-entry.js');
test('eight divisions and 19 unique scoped services',()=>{assert.equal(catalog.divisions.length,8);assert.equal(catalog.offers.length,19);assert.equal(new Set(catalog.offers.map(o=>o.id)).size,19);assert.deepEqual(manifest.divisions,catalog.divisions);for(const o of catalog.offers){assert.ok(catalog.divisions.some(d=>d.id===o.division));assert.ok(o.scope&&o.deliverable&&o.acceptance&&o.exclusions);assert.ok(o.price===null||Number.isFinite(o.price)&&o.price>0);assert.ok(html.includes('offer='+o.id));assert.ok(js.includes('"'+o.id+'"'));}});
test('existing intake and boundaries preserved',()=>{assert.doesNotThrow(()=>new Function(js));assert.ok(js.includes('NFIntakeCore.submitAsync'));assert.ok(js.includes('corporate_division:division'));assert.ok(js.includes('sku:"general"'));assert.equal(catalog.existingGovernanceOffers.length,3);assert.ok(read('sitemap.xml').includes('/solutions/'));assert.ok(read('sitemap.xml').includes('/careers/'));assert.ok(read('llms.txt').includes('/solutions/catalog.json'));});
