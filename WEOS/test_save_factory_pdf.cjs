const assert=require('node:assert/strict');
const vm=require('node:vm');
const source=require('node:fs').readFileSync(__dirname+'/website/index.html','utf8');
const part=(a,b)=>source.slice(source.indexOf(a),source.indexOf(b,source.indexOf(a)));
assert.ok(source.includes('id="btnSaveFactoryPdf"'));
const calls=[];
const state={lines:[{}],projectId:'saved-quote'};
let saveResult='saved-quote';
let activeToken='fixture-session';
let method, request;
const ctx=vm.createContext({
  state,AbortController,setTimeout,clearTimeout,URL:{createObjectURL:()=> 'blob:mock'},
  isLineCancelled:ln=>ln.cancelled,savedSessionToken:()=>activeToken,
  API_BASE:'http://test',
  saveQuoteManual:async()=>{calls.push('save');return saveResult;},
  fetch:async (url,args)=>{
    calls.push(url);method=args.method;request=args;
    return {ok:true,blob:async()=>({size:1024,type:'application/pdf'}),headers:{}};
  },
  showPdfMachine:()=>{},updatePdfMachineStep:()=>{},
  setButtonBusy:()=>{},pdfDownloadFilename:()=> 'Factory.pdf',
  toast:msg=>calls.push(msg),
  finishPdfMachine:(url,label,print,name)=>calls.push([url,label,print,name]),
});
vm.runInContext(part('async function fetchProjectExport(', 'async function openProjectPdf('),ctx);
(async()=>{
 await ctx.saveQuoteAndFactoryPdf({});
 assert.equal(calls[0],'save');
 assert.equal(calls[1],'http://test/api/projects/saved-quote/factory-pdf');
 assert.equal(method,'GET');
 assert.equal(request.headers['X-WEOS-Session'],'fixture-session');
 assert.ok(!Object.hasOwn(request,'body'));
 assert.equal(calls[2][3],'Factory.pdf');
 assert.equal(state._exportBusy,false);
 calls.length=0;saveResult=null;
 await ctx.saveQuoteAndFactoryPdf({});
 assert.deepEqual(calls,['save']);
 calls.length=0;saveResult='another-quote';
 await ctx.saveQuoteAndFactoryPdf({});
 assert.ok(calls[1].includes('selected quote changed'));
 assert.ok(!calls.some(v=>typeof v==='string'&&v.includes('/factory-pdf')));
 calls.length=0;state.lines=[{cancelled:true}];
 await ctx.saveQuoteAndFactoryPdf({});
 assert.match(calls[0],/Add a window/);
 console.log('Save + Factory PDF saves once, exports the saved quote without overrides, and blocks invalid/racing requests.');
})().catch(err=>{console.error(err);process.exitCode=1;});
