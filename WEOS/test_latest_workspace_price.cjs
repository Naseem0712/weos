'use strict';
const assert=require('node:assert/strict'), fs=require('node:fs'), vm=require('node:vm');
const source=fs.readFileSync(__dirname+'/website/index.html','utf8');
const body=source.slice(source.indexOf('const pendingWorkspacePrices'),source.indexOf('function applySpecialLivePrice'));
const touched=[], active=[], signals=[], timers=new Map();
let seq=0, session='A', args=[];
const ctx=vm.createContext({state:{view:'cart'},$(){}, console, AbortController, savedSessionToken:()=>session,
  designerWorld:()=>'window', setAutoPriceStatus:t=>touched.push(t),
  setTimeout(fn){ const id=++seq; timers.set(id,fn); return id; },clearTimeout:id=>timers.delete(id),
  refreshLivePrice:o=>new Promise(resolve=>{args.push([session,ctx.state.livePriceRequestId,o.pricingOnly]);active.push(resolve);signals.push(o.signal);})
});
vm.runInContext(body,ctx);
const tick=async()=>{await new Promise(resolve=>setImmediate(resolve));};
async function flush(){for(const f of [...timers.values()]) f();timers.clear();await tick();}
(async()=>{
  ctx.scheduleLivePrice({pricingOnly:true}); ctx.scheduleLivePrice(); ctx.scheduleLivePrice({pricingOnly:true});
  assert.equal(timers.size,1); await flush(); assert.deepEqual(args,[['A',3,false]]);
  ctx.scheduleLivePrice(); await flush();
  ctx.scheduleLivePrice({pricingOnly:true}); await flush();
  assert.equal(args.length,1); assert.equal(signals[0].aborted,true);
  active.shift()(); await tick(); assert.deepEqual(args[1],['A',5,false]);
  ctx.scheduleLivePrice(); await flush();
  session='B'; ctx.scheduleLivePrice(); await flush();
  assert.deepEqual(args[2],['B',7,false]); assert.equal(signals[2].aborted,false);
  active.shift()();await tick(); assert.equal(args.length,3,' old session must not schedule more work');
  active.shift()(); await tick();
  ctx.state.view='dashboard'; ctx.scheduleLivePrice(); await flush(); assert.equal(args.length,3);
  console.log('PASS: latest edits coalesced, one request per session, no off-view or cross-workspace replay.');
})().catch(e=>{console.error(e);process.exitCode=1;});
