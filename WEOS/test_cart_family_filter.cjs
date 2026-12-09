const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'website/index.html'),'utf8');
const read=(start,end)=>source.slice(source.indexOf(start),source.indexOf(end,source.indexOf(start)));
class Select {
  replaceChildren(...options){this.options=options;this.value=options[0]?.value||'';}
  add(option){this.options.push(option);}
}
class Option { constructor(text,value){this.textContent=text;this.value=value;} }
const fields={lineProduct:new Select(),lineProductFamily:new Select(),lineSeries:new Select()};
const actual=process.argv[2] ? JSON.parse(fs.readFileSync(process.argv[2],'utf8')) : null;
const products=actual?.products || [
 {id:'35mm_gulf',productType:'sliding',sectionSeries:'35mm_gulf',category:'Windows'},
 {id:'40mm_prestige',productType:'sliding',category:'Windows'},
 {id:'40mm_casement_standard',productType:'casements',category:'Windows'},
 {id:'50mm_casement_prestige',productType:'casements',category:'Windows'},
 {id:'railings_stub',productType:'railing'},{id:'pergola_stub',productType:'pergola_stub'},
 {id:'acp_stub',productType:'acp_stub'},{id:'folding_stub',productType:'folding_stub'},
 {id:'bathroom_ventilator',productType:'bathroom_ventilator',sectionSeries:'50mm_casement_prestige'},
];
const series=actual?.series || products.slice(0,4).map(p=>({id:p.id}));
const state={products:products.concat({id:'hidden',productType:'sliding',status:'archived'}),series};
const ctx=vm.createContext({$:(id)=>fields[id],Option,state});
vm.runInContext(read('function _worldFromBits(', 'function productWorldOf(')
 +read('const cartFamilyLabels =', 'function lineLocationName(')
 +read('function ensureProductOptionFromLine(', 'function ensureLineId('),ctx);
const opts=id=>fields[id].options.map(o=>o.value);
function check(family,id,other){
 ctx.renderCartProductOptions(family,id);ctx.renderCartSeriesOptions();
 assert.equal(fields.lineProductFamily.value,family);
 assert.ok(opts('lineProduct').includes(id),opts('lineProduct'));
 assert.ok(!opts('lineProduct').includes(other),opts('lineProduct'));
 assert.ok(opts('lineProduct').every(p=>ctx.cartProductFamily(ctx.cartProductChoices().find(x=>x.id===p))===family));
}
check('sliding','35mm_gulf','40mm_casement_standard');
assert.ok(opts('lineSeries').includes('35mm_gulf'));
assert.ok(!opts('lineSeries').includes('40mm_casement_standard'));
assert.ok(!opts('lineProduct').includes('hidden'));
check('casement','40mm_casement_standard','35mm_gulf');
assert.ok(opts('lineSeries').includes('50mm_casement_prestige'));
assert.ok(!opts('lineSeries').includes('35mm_gulf'));
check('railing','railings_stub','pergola_stub');
assert.deepEqual(opts('lineSeries'),['']);
check('pergola','pergola_stub','acp_stub');
assert.deepEqual(opts('lineSeries'),['']);
check('bifold','folding_stub','35mm_gulf');
check('ventilator','bathroom_ventilator','50mm_casement_prestige');
assert.deepEqual(opts('lineSeries'),['']);
ctx.ensureProductOptionFromLine({product:'40mm_casement_standard',sectionSeries:'50mm_casement_prestige'});
assert.equal(fields.lineProductFamily.value,'casement');
assert.equal(fields.lineSeries.value,'50mm_casement_prestige');
ctx.ensureProductOptionFromLine({product:'old-series',system:'sliding',displayName:'Legacy saved line'});
assert.equal(fields.lineProductFamily.value,'sliding');
assert.equal(fields.lineProduct.value,'old-series');
check('pergola','pergola_stub','old-series');
console.log('Actual V1 family filtering, compatible section choices and saved-cart restoration verified.');
