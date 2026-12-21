'use strict';
const assert=require('node:assert/strict'), fs=require('node:fs'), vm=require('node:vm');
const source=fs.readFileSync(__dirname+'/website/index.html','utf8');
const body=source.slice(source.indexOf('const WINDOW_QUOTE_RESPONSE_MS'),source.indexOf('async function refreshLivePrice'));
const timers=new Map(), requests=[];
let seq=0;
const ctx=vm.createContext({
  api(path,options) { return new Promise(resolve=>requests.push({path,options,resolve})); },
  readCanvasEndpoint(path,body,timeoutMs) {
    return new Promise(resolve=>requests.push({path,options:{body,timeoutMs},resolve}));
  },
  setTimeout(fn,ms){ timers.set(++seq,{fn,ms}); return seq; },
  clearTimeout(id){timers.delete(id);}
});
vm.runInContext(body,ctx);
(async()=>{
  let current=true, notices=0; const ctrl=new AbortController();
  const old=ctx.requestEditorWindowCost({system:'sliding'},ctrl.signal,()=>current,()=>notices++);
  assert.equal(requests[0].options.timeoutMs,30000);
  assert.equal(requests[0].options.signal,ctrl.signal);
  current=false; ctrl.abort();
  timers.get(1).fn(); assert.equal(notices,0,'stale series cannot show a loading message');
  requests[0].resolve('old'); await old;
  current=true;
  const next=ctx.requestEditorWindowCost({system:'casement'},undefined,()=>current,()=>notices++);
  assert.equal(requests[1].options.timeoutMs,30000);
  assert.equal(timers.get(2).ms,5000); timers.get(2).fn(); assert.equal(notices,1);
  requests[1].resolve('current result');
  assert.equal(await next,'current result'); assert.equal(timers.size,0);
  console.log('PASS: slow quote request preserved, stale updates hidden, loading timer cleared');
})().catch(error=>{console.error(error);process.exitCode=1;});
