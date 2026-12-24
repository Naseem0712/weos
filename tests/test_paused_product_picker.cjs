const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('WEOS/website/index.html','utf8');
const fn=source.slice(source.indexOf('function renderCartProductOptions('),source.indexOf('function configurePartitionWorkType('));
class Option { constructor(text,value){this.text=text;this.value=value;} }
function select(){return {value:'',options:[],replaceChildren(...x){this.options=x;this.value=x[0]?.value||''},add(o){this.options.push(o)},disabled:false}}
const fields={lineProduct:select(),lineProductFamily:select(),lineProductFamilyField:{}};
const data=[{id:'s25',family:'sliding'},{id:'acp_stub',family:'surface'}];
const ctx={Option,$:id=>fields[id],quoteWorkType:()=> 'all',cartProductChoices:()=>data,quoteWorkTypeAllows:()=>true,cartProductFamily:p=>p.family,cartFamilyLabels:{sliding:'Sliding',surface:'Cladding'}};
vm.createContext(ctx);vm.runInContext(fn,ctx);
ctx.renderCartProductOptions('surface','acp_stub');
assert.deepEqual(fields.lineProductFamily.options.map(x=>x.value),['sliding']);
assert.equal(fields.lineProduct.value,'s25');
ctx.renderCartProductOptions('surface','acp_stub',{existing:true});
assert.equal(fields.lineProduct.value,'acp_stub');
assert(source.includes('<option value="upvc" hidden disabled>'));
assert(source.includes('<option value="surface" hidden disabled>'));
assert(source.includes("sys === 'bifold' && $('lineFoldPreset')?.value === 'auto' ? null"));
console.log('PASS: paused product hidden from new picker, existing saved cladding selection retained, uPVC hidden, folding auto option mapped');
