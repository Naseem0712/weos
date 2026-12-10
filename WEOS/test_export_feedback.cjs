const vm=require('node:vm');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const code=fs.readFileSync(__dirname+'/website/index.html','utf8');
const slice=(x,y)=>code.slice(code.indexOf(x),code.indexOf(y,code.indexOf(x)));
let healthy=true, pending=null, calls=0;
const pill={style:{},setAttribute(){}};
const ctx=vm.createContext({$:()=>pill,api:async()=>{calls++; if(pending) return pending;if(!healthy)throw Error('miss');return {status:'ok'};}});
vm.runInContext(slice('let engineHealthPending', '(async function init(){'),ctx);
(async()=>{
 await ctx.pingEngine();assert.equal(pill.style.background,'#166534');
 let resolve;
 pending=new Promise(r=>resolve=r);
 const wait=ctx.pingEngine();await ctx.pingEngine();
 assert.equal(calls,2);assert.equal(pill.style.background,'#166534');
 resolve({status:'ok'});await wait;pending=null;healthy=false;
 await ctx.pingEngine();assert.equal(pill.style.background,'#a16207');
 await ctx.pingEngine();assert.equal(pill.style.background,'#b91c1c');
 healthy=true;await ctx.pingEngine();assert.equal(pill.style.background,'#166534');
 let attemptedPdf=0, saveCalls=0, receipt=null;
 const project={projectId:'demo',_custPdfCache:{}};
 const exp=vm.createContext({
   $:()=>null,state:project,_exportFingerprint:()=> 'key',
   showPdfMachine(){},toast(){},updatePdfMachineStep(){},captureBillToForm:()=>({}),
   updatePdfLinks(){},_liveExportBody:()=>({lines:[]}),URL:{createObjectURL:()=> 'blob:test'},
   finishPdfMachine(){},showQuoteProfileWarnings(){},
   quoteSavePayload:()=>({lines:[]}),confirmedQuoteSaveForExport:()=>receipt,
   saveProject:async()=>null,fetchProjectExport:async()=>{attemptedPdf++;return {headers:{get:()=>null},blob:{}};}
 });
 vm.runInContext(slice('async function openProjectPdf(', "['linkCust','linkCustPrint','linkFact']"),exp);
 await assert.rejects(exp.openProjectPdf('customer'),/PDF generation did not start/);
 assert.equal(attemptedPdf,0);
 exp.saveProject=async()=>{throw new TypeError('Failed to fetch');};
 await assert.rejects(exp.openProjectPdf('customer'),/draft is still in this tab/);
 assert.equal(attemptedPdf,0);
 exp.saveProject=async(silent,opts)=>{saveCalls++;assert.equal(opts.timeoutMs,60000);return {projectId:'demo'};};
 assert.equal(await exp.openProjectPdf('customer'),'blob:test');
 assert.equal(attemptedPdf,1);
 assert.equal(saveCalls,1);
 project._custPdfCache={};
 receipt={projectId:'demo'};
 assert.equal(await exp.openProjectPdf('customer'),'blob:test');
 assert.equal(attemptedPdf,2);
 assert.equal(saveCalls,1);
 let token='token-a', payload={name:'before'};
 const checkState={projectId:'demo',_confirmedQuoteSave:{projectId:'demo',session:token,payload:JSON.stringify(payload)}};
 const confirm=vm.createContext({state:checkState,savedSessionToken:()=>token,quoteSavePayload:()=>payload});
 vm.runInContext(slice('function confirmedQuoteSaveForExport()', 'async function saveProject('),confirm);
 assert.ok(confirm.confirmedQuoteSaveForExport());
 payload={name:'edit during or after save'};
 assert.equal(confirm.confirmedQuoteSaveForExport(),null);
 payload={name:'before'}; token='token-b';
 assert.equal(confirm.confirmedQuoteSaveForExport(),null);
 console.log('Engine health does not flicker while checking. Quote PDF distinguishes save failure from render.');
})().catch(e=>{console.error(e);process.exitCode=1;});
