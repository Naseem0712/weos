const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const html=fs.readFileSync(path.join(__dirname,'website/index.html'),'utf8');
const seed=JSON.parse(fs.readFileSync(path.join(__dirname,'seed_data/fixed_glazing_profiles.json'),'utf8')).profiles;
const a=html.indexOf('function seriesSelectOptions('),b=html.indexOf('function flattenCasementLayout(',a);
assert.ok(a>=0&&b>a);
const hint={hidden:true,textContent:''};
const select={value:seed[1].id,options:[],set innerHTML(s){this.options=[...s.matchAll(/value="([^"]*)"/g)].map(x=>({value:x[1]}));}};
const ctx={state:{products:[{id:'50mm_casement_prestige',displayName:'C50'}],fixedGlazingProfiles:seed},
  $:id=>id==='partProfileSeries'?select:id==='partFixedGlazingHint'?hint:null,esc:x=>x};
vm.createContext(ctx);vm.runInContext(html.slice(a,b),ctx);
assert.doesNotMatch(ctx.seriesSelectOptions(''),/fixed_glazing_25x50/); // isolated from other panel selector
assert.match(ctx.seriesSelectOptions('',{fixedGlazing:true}),/fixed_glazing_25x50_indian/);
assert.match(ctx.seriesSelectOptions('',{fixedGlazing:true}),/fixed_glazing_25x50_imported/);
ctx.syncFixSeriesSelect();
assert.equal(select.value,seed[1].id);
assert.equal(hint.hidden,false);assert.match(hint.textContent,/HOLD.*12 mm glass.*no separate profile connector hardware/);
select.value='50mm_casement_prestige';ctx.syncFixedGlazingHint();assert.equal(hint.hidden,true);
assert.match(html,/25 × 50 hollow tube/);
assert.match(html,/separate hollow rectangular aluminium member/);
console.log('PASS dedicated Indian/imported glazing profile choices are external fixed only, independent of hollow tube selector, with explicit HOLD.');
