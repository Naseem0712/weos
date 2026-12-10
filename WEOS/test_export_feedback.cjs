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
 let attemptedPdf=0;
 const project={projectId:'demo',_custPdfCache:{}};
 const exp=vm.createContext({
   $:()=>null,state:project,_exportFingerprint:()=> 'key',
   showPdfMachine(){},toast(){},updatePdfMachineStep(){},captureBillToForm:()=>({}),
   updatePdfLinks(){},_liveExportBody:()=>({lines:[]}),URL:{createObjectURL:()=> 'blob:test'},
   finishPdfMachine(){},showQuoteProfileWarnings(){},
   saveProject:async()=>null,fetchProjectExport:async()=>{attemptedPdf++;return {headers:{get:()=>null},blob:{}};}
 });
 vm.runInContext(slice('async function openProjectPdf(', "['linkCust','linkCustPrint','linkFact']"),exp);
 await assert.rejects(exp.openProjectPdf('customer'),/PDF generation did not start/);
 assert.equal(attemptedPdf,0);
 exp.saveProject=async(silent,opts)=>{assert.equal(opts.timeoutMs,60000);return {projectId:'demo'};};
 assert.equal(await exp.openProjectPdf('customer'),'blob:test');
 assert.equal(attemptedPdf,1);
 console.log('Engine health does not flicker while checking. Quote PDF distinguishes save failure from render.');
})().catch(e=>{console.error(e);process.exitCode=1;});
