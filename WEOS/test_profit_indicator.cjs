const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync(__dirname+'/website/index.html','utf8');
const source=html.match(/function updateStickyProfit\([^]*?\n}/)[0];
const classes=new Set(), node={textContent:'',title:'',removeAttribute(){},setAttribute(){}}, panel={classList:{add:v=>classes.add(v),remove:(...a)=>a.forEach(v=>classes.delete(v))}};
const ctx=vm.createContext({$:id=>id==='stickyProfitStatus'?node:panel});vm.runInContext(source,ctx);
function check(cost,sell,risk,expected){ctx.updateStickyProfit(cost,sell,true,risk);assert.equal(node.textContent,expected);}
check(101488.94,182680.01,'estimate','🟢'); // user screenshot, 80% markup
check(100,125,false,'🟢');check(100,125,'estimate','🟢');check(100,124.99,'estimate','🟡');
check(100,100,false,'🔴');check(100,95,false,'🔴');check(100,180,'incomplete','🔴');check(NaN,180,false,'🔴');
ctx.updateStickyProfit(100,0,false);assert.equal(node.textContent,'');
console.log('PASS: markup threshold and separation of estimate vs incomplete material pricing');
