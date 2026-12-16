const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const code = fs.readFileSync(__dirname+'/website/index.html','utf8');
const source = code.slice(code.indexOf('async function fetchQueuedQuotePdf('), code.indexOf('async function openProjectPdf('));
const calls = [];
let posts = 0, polls = 0;
const context = vm.createContext({
  state:{}, savedSessionToken:()=> 'session', API_BASE:'', crypto:require('node:crypto').webcrypto, Uint8Array,
  AbortController, TypeError, Date, $:()=> null, pdfMachineRevision:0,
  setTimeout: (f, t) => t < 30000 ? setImmediate(f) : 0, clearTimeout:()=>{},
  fetch: async (path, opts) => {
    calls.push([path, opts.method]);
    if (opts.method === 'POST') {
      assert.equal(JSON.parse(opts.body).lines.length, 20);
      if (++posts === 1) throw new TypeError('connection lost after submit');
      return {status:202};
    }
    if (++polls === 1) throw new TypeError('connection lost while waiting');
    if (polls === 2) return {status:202};
    return {status:200, headers:{}, blob:async()=>({type:'application/pdf',size:321})};
  },
});
vm.runInContext(source,context);
(async()=>{
  const result = await context.fetchQueuedQuotePdf({lines:Array(20).fill({})}, 'same quote', 0);
  assert.equal(result.blob.size,321);
  assert.deepEqual(calls.map(c=>c[1]),['POST','POST','GET','GET','GET']);
  assert.equal(new Set(calls.map(c=>c[0])).size,1);
  assert.equal(context.state._custPdfJob,null);
  console.log('Interrupted submit and poll reconnect to the same export ID.');
})().catch(err=>{console.error(err);process.exitCode=1;});
