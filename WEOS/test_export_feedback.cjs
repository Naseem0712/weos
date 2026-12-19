const vm=require('node:vm');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const code=fs.readFileSync(__dirname+'/website/index.html','utf8');
const slice=(x,y)=>code.slice(code.indexOf(x),code.indexOf(y,code.indexOf(x)));
let healthy=true, pending=null, calls=0;
const pill={style:{},setAttribute(){}};
const ctx=vm.createContext({$:()=>pill,api:async()=>{calls++; if(pending) return pending;if(!healthy)throw Error('miss');return {status:'ok'};}});
vm.runInContext(slice('let engineHealthPending', 'const workspacePanelScrollTargets'),ctx);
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
 let attemptedPdf=0, receipt=null, lastBody;
 const project={projectId:null,lines:[{product:'29mm_sliding'}],_custPdfCache:{}};
 const exp=vm.createContext({
   $:()=>null,quotePdfUnitMap:()=>({}),state:project,savedSessionToken:()=> 'fixture-session',isLineCancelled:ln=>!!ln.cancelled,
   showPdfMachine(){},toast(){},updatePdfMachineStep(){},
   _liveExportBody:(brand,opts)=>({lines:project.lines,persist:opts.persist}),
   URL:{createObjectURL:()=> 'blob:test',revokeObjectURL(){}},
   finishPdfMachine(){},showQuoteProfileWarnings(){},confirmedQuoteSaveForExport:()=>receipt,
   saveProject:async()=>{throw Error('PDF cannot call saveProject');},
   ensureProject:async()=>{throw Error('PDF cannot create a project');},
   fetchProjectExport:async(path,body)=>{
     assert.match(path,/^\/api\/quote\/cart-pdf\/(customer|factory)$/);
     lastBody=body;
     attemptedPdf++;return {headers:{get:()=>null},blob:{}};
   }
 });
 vm.runInContext(slice('function safeExportNamePart(', 'function finishPdfMachine('),exp);
 assert.equal(exp.serverDownloadFilename({get:()=>"attachment; filename*=UTF-8''Sameer%20Ji%20-%20AK-26-00042-A1.pdf"}, 'fallback'), 'Sameer Ji - AK-26-00042-A1.pdf');
 vm.runInContext(slice('function currentQuotePdfBody(', "['linkCust','linkCustPrint','linkFact']"),exp);
 assert.equal(await exp.openProjectPdf('customer'),'blob:test');
 assert.equal(attemptedPdf,1);
 assert.equal(lastBody.persist,false);
 assert.equal(lastBody.sourceProjectId,undefined);
 assert.equal(project.projectId,null);
 assert.equal(await exp.openProjectPdf('factory'),'blob:test');
 assert.equal(attemptedPdf,2);
 receipt={projectId:'demo',updatedAt:'saved-revision'};
 project.projectId='demo';
 assert.equal(await exp.openProjectPdf('customer'),'blob:test');
 assert.equal(attemptedPdf,3);
 assert.equal(lastBody.sourceProjectId,'demo');
 assert.equal(lastBody.sourceProjectRevision,'saved-revision');
 assert.equal(lastBody.persist,false);
 assert.equal(await exp.openProjectPdf('customer',{includeQuoteQr:false}),'blob:test');
 assert.equal(attemptedPdf,4);
 assert.equal(lastBody.sourceProjectId,'demo');
 assert.equal(lastBody.sourceProjectRevision,'saved-revision');
 assert.equal(lastBody.includeQuoteQr,false);
 receipt=null;
 assert.equal(await exp.openProjectPdf('customer',{savedProjectId:'demo'}),'blob:test');
 assert.equal(attemptedPdf,5);
 assert.equal(lastBody.sourceProjectId,undefined); // old shortcut cannot bypass current draft
 assert.equal(lastBody.sourceProjectRevision,undefined);
 assert.equal(lastBody.persist,false);
 assert.ok(!code.includes('Open saved PDF with QR'));
 // Preview / persistence must agree on the active editor, including intentional blanks.
 const copyNodes=Object.fromEntries(['printDescription','projDescription','printTerms','projTerms'].map(id=>[id,{value:''}]));
 const copyState={_quoteCopySource:'print'};
 const copy=vm.createContext({$:id=>copyNodes[id], state:copyState});
 vm.runInContext(slice('function currentQuoteCopy(', 'function syncPrintCopyTwins('),copy);
 copyNodes.printTerms.value='';
 copyNodes.projTerms.value='Older terms';
 assert.equal(copy.currentQuoteCopy().terms,'');
 copy.restoreQuoteCopy({description:'Custom description',terms:'Custom terms'});
 assert.equal(copy.currentQuoteCopy().terms,'Custom terms');
 assert.equal(copyNodes.printDescription.value,'Custom description');

 let token='token-a', payload={name:'before'};
 const checkState={projectId:'demo',_cartContextBaseline:{projectId:'demo',updatedAt:'revision',session:token,payload:JSON.stringify(payload)}};
 const confirm=vm.createContext({state:checkState,savedSessionToken:()=>token,cartContextDraftKey:()=>JSON.stringify(payload),quoteBaselineMatches:(b,k)=>b.payload===k});
 vm.runInContext(slice('function confirmedQuoteSaveForExport()', 'async function saveProject('),confirm);
 assert.ok(confirm.confirmedQuoteSaveForExport());
 checkState.loadedQuoteVersion='excel:old';
 assert.equal(confirm.confirmedQuoteSaveForExport(),null);
 checkState.loadedQuoteVersion='current';
 payload={name:'edit during or after save'};
 assert.equal(confirm.confirmedQuoteSaveForExport(),null);
 payload={name:'before'}; token='token-b';
 assert.equal(confirm.confirmedQuoteSaveForExport(),null);
 console.log('Engine health does not flicker while checking. Quote and Factory PDF render the current cart without creating or saving a project.');
})().catch(e=>{console.error(e);process.exitCode=1;});
