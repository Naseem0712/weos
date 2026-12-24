const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const src = fs.readFileSync(__dirname + '/website/index.html', 'utf8');
function context() {
 const state = {lines:[{lineId:'L1',width:1000}],projectId:null};
 const calls = [], notes=[], nodes={projQuoteNo:{value:''}};
 let token='SESSION';
 let seq=0;
 let onRequest;
 const copy = data => JSON.parse(JSON.stringify(data));
 const ctx = vm.createContext({
  state, savedSessionToken:()=>token, requireCompanyLogin:()=>true,
  requireNamedQuoteSave:()=>true, ensureLineId:()=>{}, persistCartSession:()=>{},
  updatePdfLinks:()=>{}, syncProjectHeader:()=>{}, syncQuoteSaveControls:()=>{},
  refreshSetupSummary:()=>{}, adoptPackageQuotes:()=>{}, adoptQuoteDiscount:()=>{},
  toast:msg=>notes.push(msg), $:id=>nodes[id] || null,
  projectNameForPayload:()=> 'Test',
  serializeCartLines:copy, packageQuotesPayload:()=>[], emptyQuoteDiscount:()=>({}),
  ensureCartQuoteGroups:()=>['Main'], projectBillTo:()=>nodes.projQuoteNo.value ? {quotationId:nodes.projQuoteNo.value}: {},
  api:async (path,opt={})=>{
   const body=copy(opt.body || {});calls.push([path,opt.method||'GET', body,opt.timeoutMs]);
   if(onRequest) onRequest(path,opt);
   return {projectId:state.projectId || 'P1', masterJobId:'P1', quotationId:'Q1', lines:body.lines || [], updatedAt:String(++seq), version:1};
  },
 });
 vm.runInContext(src.slice(src.indexOf('function cartContextDraftKey('),src.indexOf('async function applyCartProjectPick(')),ctx);
 vm.runInContext(src.slice(src.indexOf('let pendingNamedProject = null;'),src.indexOf('function scheduleSave()')),ctx);
 ctx.syncQuoteSaveControls=()=>{};
 return {ctx,state,calls,notes,nodes,setOnRequest:fn=>onRequest=fn,setToken:x=>{token=x;}};
}
test('first explicit save posts quote once; later edit updates same ID',async()=>{
 const x=context(); x.nodes.cartCustomer={value:'Test party'};
 // quoteSavePayload reads cartCustomer, same node both calls.
 await x.ctx.saveProject(false,{issueOfflineDraft:true,timeoutMs:120000});
 assert.equal(x.state.projectId,'P1'); assert.equal(x.calls.length,1);
 assert.equal(x.calls[0][0],'/api/projects');assert.equal(x.calls[0][1],'POST');
 assert.equal(x.calls[0][3],120000);
 assert.ok(x.ctx.confirmedQuoteSaveForExport());
 x.state.lines[0].width=1100;
 await x.ctx.saveProject(false,{issueOfflineDraft:true,timeoutMs:120000});
 assert.equal(x.calls.length,2);assert.equal(x.calls[1][0],'/api/projects/P1');
 assert.equal(x.calls[1][1],'PUT');assert.equal(x.calls[1][2].lines[0].width,1100);
});
test('editing while initial POST saves only the acknowledged revision',async()=>{
 const x=context();x.nodes.cartCustomer={value:'Test party'};
 x.setOnRequest(()=>{x.state.lines[0].width=1200;});
 await x.ctx.saveProject(false,{timeoutMs:120000});
 assert.equal(x.calls.length,1);assert.equal(x.calls[0][2].lines[0].width,1000);
 assert.equal(x.ctx.confirmedQuoteSaveForExport(),null);
 assert.ok(x.notes.some(n=>n.includes('Newer edits')));
});
test('snapshot alias de-duplicates identical data only, retaining full original snapshot',()=>{
 const x=context(), snap={product_id:'P',preview_snapshot:{svg:'<svg>'+('x'.repeat(100000))+'</svg>'}};
 const body={lines:[{itemSnapshot:snap,item_snapshot:JSON.parse(JSON.stringify(snap))},{itemSnapshot:snap,item_snapshot:{product_id:'OTHER'}}]};
 const reduced=x.ctx.compactQuoteTransport(body);
 assert.ok(JSON.stringify(reduced).length < JSON.stringify(body).length-90000);
 assert.equal(reduced.lines[0].itemSnapshot.preview_snapshot.svg,snap.preview_snapshot.svg);
 assert.ok(!Object.hasOwn(reduced.lines[0],'item_snapshot'));
 assert.equal(reduced.lines[1].item_snapshot.product_id,'OTHER');
 assert.ok(Object.hasOwn(body.lines[0],'item_snapshot'));
});
