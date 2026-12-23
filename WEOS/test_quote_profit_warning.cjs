'use strict';
const vm=require('vm'),assert=require('node:assert/strict'),fs=require('fs');
const source=fs.readFileSync(__dirname+'/website/index.html','utf8');
const attrs=new Map();const node={textContent:'',title:'',setAttribute:(k,v)=>attrs.set(k,v),removeAttribute:k=>attrs.delete(k)};
const panel={classList:{remove(){},add(){}}};
const context=vm.createContext({$:id=>id==='stickyProfitStatus'?node:panel});
vm.runInContext(source.slice(source.indexOf('function updateStickyProfit('),source.indexOf('/** Company / project currency')),context);
for(const [cost,sell,rate,risk,expected] of [[1000,1300,true,false,'🟢'],[1000,1200,true,false,'🟢'],[1000,1100,true,false,'🟡'],[1000,1000,true,false,'🔴'],[1000,900,true,false,'🔴'],[1000,0,true,false,'🔴'],[1000,1500,true,'incomplete','🔴'],[1000,1500,true,'estimate','🟡'],[0,1500,true,false,'🔴'],[1000,0,false,false,'']]){
 context.updateStickyProfit(cost,sell,rate,risk);assert.equal(node.textContent,expected);
}
console.log('PASS: symbol-only price risk indicator, 20% advisory never blocks sale');
