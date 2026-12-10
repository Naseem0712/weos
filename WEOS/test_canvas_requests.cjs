const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const html = fs.readFileSync(__dirname + '/website/index.html', 'utf8');
const part = (a,b) => html.slice(html.indexOf(a),html.indexOf(b,html.indexOf(a)));

(async () => {
  let auth = 'a', calls = [];
  const ctx = vm.createContext({
    savedSessionToken: () => auth, savedCompanyGst: () => 'fixture',
    pending: null, api: (path,{body}) => {
      const request = {path,body,auth};
      calls.push(request);
      return new Promise(resolve => { request.finish = resolve; });
    }
  });
  vm.runInContext(part('const pendingCanvasReads =', 'function paintRestoredCartPreview'),ctx);
  const a = ctx.readCanvasEndpoint('/api/preview',{width:1500}), duplicate = ctx.readCanvasEndpoint('/api/preview',{width:1500});
  assert.equal(a, duplicate);
  assert.equal(calls.length,1);
  const changed = ctx.readCanvasEndpoint('/api/preview',{width:1501});
  const cost = ctx.readCanvasEndpoint('/api/quote/live',{width:1500});
  auth = 'b';
  const anotherSession = ctx.readCanvasEndpoint('/api/preview',{width:1500});
  assert.equal(calls.length,4);
  for (const r of calls) r.finish(r.body.width);
  assert.deepEqual(await Promise.all([a, duplicate, changed, cost, anotherSession]),[1500,1500,1501,1500,1500]);
  const fresh = ctx.readCanvasEndpoint('/api/preview',{width:1500});
  assert.equal(calls.length,5, 'responses are not cached after completion');
  calls[4].finish(1500);
  await fresh;

  let runs = 0;
  const previewEntry = part('async function refreshPreview() {','  syncPreviewRoomy(world);');
  const gate = vm.createContext({_previewGen:0,state:{},setTimeout,designerWorld(){runs++;return 'window';}});
  vm.runInContext(previewEntry+'}',gate);
  await Promise.all(Array.from({length:10},()=>gate.refreshPreview()));
  assert.equal(runs,1,'burst of browser controls should launch one preview');
  console.log('Canvas: one draw for ten rapid changes; identical reads coalesced only while pending and scoped to the session.');
})().catch(error=>{console.error(error);process.exitCode=1;});
