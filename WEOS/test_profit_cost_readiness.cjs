const assert=require('node:assert/strict'), fs=require('node:fs'), vm=require('node:vm'),path=require('node:path');
const src=fs.readFileSync(path.join(__dirname,'website/index.html'),'utf8');
const code=src.slice(src.indexOf('function updateStickyProfit('), src.indexOf('/** Company / project currency'));
const node={textContent:'',title:'',attrs:{},setAttribute(k,v){this.attrs[k]=v},removeAttribute(k){delete this.attrs[k]}};
const panel={classList:{values:new Set(), remove(...xs){xs.forEach(x=>this.values.delete(x))},add(x){this.values.add(x)}}};
const ctx=vm.createContext({$:id=>id==='stickyProfitStatus'?node:panel});
vm.runInContext(code,ctx);
function check(c,s,r,dot,reason){
 ctx.updateStickyProfit(c,s,true,r);
 assert.equal(node.textContent,dot);
 assert.match(node.title,reason);
}
check(100,200,'incomplete','🟡',/100.0% markup on known costs/);
check(100,125,false,'🟢',/25% markup target met/);
check(100,180,'estimate','🟢',/estimated cost/);
check(100,120,false,'🟡',/Below 25%/);
check(100,100,'incomplete','🔴',/No profit or loss/);
check(53972.30,53972.36,'incomplete','🔴',/No profit or loss/);
check(100,90,false,'🔴',/No profit or loss/);
check(0,100,'incomplete','🔴',/Cost not verified/);
assert.match(src,/design\.costIssues \|\| \[\]\), \.\.\.\(design\.pricingIssues \|\| \[\]\)/);
console.log('PASS: positive incomplete amber; real loss/unknown red; complete 25%+ green; actual pricing issues visible.');
