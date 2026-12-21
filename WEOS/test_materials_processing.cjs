const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const page=fs.readFileSync(path.join(__dirname,'website/index.html'),'utf8');
const loading=fs.readFileSync(path.join(__dirname,'website/materials-export.html'),'utf8');
const from=page.indexOf('function materialsProcessingTarget(');
const until=page.indexOf("if ($('btnStockViewer')) {",from);
assert.ok(from>=0 && until>from);

function scenario(options={}) {
  const origin='https://weos.allukraft.com';
  const url=origin+'/static/materials-export.html';
  const calls={urls:[],api:[],toast:[],busy:[],writes:[],error:[],waits:0};
  const nodes={'h1':{},'p':{},'small':{}};
  const status={setAttribute:(k,v)=>calls.error.push([k,v]),querySelector:n=>nodes[n]};
  const doc={getElementById:()=>status,body:{classList:{add:()=>{}}},open:()=>{},write:x=>calls.writes.push(x),close:()=>{}};
  const tab={closed:false,location:{href:options.slow?'about:blank':url},document:doc};
  const button={};
  const state={lines:options.empty?[]:[{qty:2},{cancelled:true}],projectId:'sample-project'};
  const $=id=>id==='btnMaterialsList'?button:id==='projQuoteNo'?{value:' Q-101 '}:null;
  const win={location:{origin},open:(...x)=>{calls.urls.push(x);return options.blocked?null:tab;}};
  const timer=(cb)=>{calls.waits++;tab.location.href=url;queueMicrotask(cb);};
  const api=async(endpoint,payload)=>{
    calls.api.push([endpoint,payload]);
    if (options.error) throw new Error('Timed out');
    if (options.close) tab.closed=true;
    return {text:async()=>'<title>Materials</title><p>Report ready</p>'};
  };
  const fn=new Function('window','$','state','serializeCartLines','isLineCancelled','toast','setButtonBusy','exportPartyName','projectNameForPayload','api','setTimeout',page.slice(from,until));
  fn(win,$,state,x=>x,x=>x.cancelled,x=>calls.toast.push(x),(...x)=>calls.busy.push(x),()=> 'Test party',()=> 'Test project',api,timer);
  return {button,state,tab,calls,nodes,url};
}

test('uses a real CutList processing page before the existing materials request',async()=>{
 assert.match(loading,/<title>Processing materials list \| CutList<\/title>/);
 assert.match(loading,/<h1>Processing…<\/h1>/);
 assert.match(loading,/noindex/);
 const x=scenario({slow:true});
 const active=x.button.onclick();
 await x.button.onclick(); // double tap must not start another request
 await active;
 assert.deepEqual(x.calls.urls,[[x.url,'_blank']]);
 assert.equal(x.tab.opener,null);
 assert.equal(x.calls.waits,1);
 assert.deepEqual(x.calls.api,[['/api/quote/materials-list',{method:'POST',timeoutMs:60000,body:{customer:'Test party',projectName:'Test project',projectId:'sample-project',quotationId:'Q-101',lines:[{qty:2}]}}]]);
 assert.deepEqual(x.calls.writes,['<title>Materials</title><p>Report ready</p>']);
 assert.equal(x.state._materialsExportBusy,false);
 assert.equal(x.calls.busy.at(-1)[1],false);
});

test('shows a clear error in the new page even when the request fails before it loads',async()=>{
 const x=scenario({slow:true,error:true});
 await x.button.onclick();
 assert.match(x.nodes.h1.textContent,/Could not prepare/);
 assert.match(x.nodes.p.textContent,/Timed out/);
 assert.match(x.nodes.small.textContent,/try again/);
 assert.deepEqual(x.calls.writes,[]);
 assert.equal(x.state._materialsExportBusy,false);
});

test('an empty quote, blocked popup and closed tab do not write a report',async()=>{
 for(const options of [{empty:true},{blocked:true},{close:true}]) {
   const x=scenario(options);await x.button.onclick();
   assert.deepEqual(x.calls.writes,[]);
   assert.equal(x.calls.api.length,options.close?1:0);
 }
});
