const fs = require('node:fs'), vm = require('node:vm'), test = require('node:test'), a = require('node:assert/strict');
const src = fs.readFileSync(__dirname + '/website/index.html','utf8');
const snippet = src.slice(src.indexOf('let workspaceRestoreInFlight'),src.indexOf('/** Same-origin when UI'));
function mock(handler, gst='GST-A', token='token-A') {
  const state = {}, shown = [];
  let ended = 0, accepted = 0;
  const context = vm.createContext({
    state, window:{}, readWorkspaceStorage:()=>'', savedCompanyGst:()=>gst, savedSessionToken:()=>token,
    showWorkspaceStartup:(...args)=>shown.push(args), isInstalledCutList:()=>true, cutListDeviceClass:()=>'phone',
    api:handler, clearWorkspaceSession:()=>{ended++}, applyWorkspacePayload:()=>{accepted++},
    rememberWorkspaceLogout:()=>{state.workspaceExplicitlySignedOut=true},
    $:()=>null, WEOS_SIGNED_OUT_KEY:'logout',
  });
  vm.runInContext(snippet,context);
  return {call:()=>context.restoreCompanyWorkspace({loadCatalogue:false}), state, shown, counts:()=>[ended,accepted]};
}
test('plain 401, 404 or 503 does not clear login or offline drafts',async()=>{
  for(const httpStatus of [401,404,503]){
    const t=mock(async()=>{throw {httpStatus};});
    await t.call();
    a.deepEqual(t.counts(),[0,0]);
    a.equal(t.state.workspaceRestoreDeferred,true);
  }
});
test('confirmed revocation clears login without silently reopening cookie',async()=>{
  let calls=0;
  const t=mock(async()=>{calls++;throw {httpStatus:401,workspaceSessionEnded:true};});
  await t.call(); await t.call();
  a.deepEqual(t.counts(),[1,0]);
  a.equal(calls,1);
});
test('same-origin cookie can restore after storage loss and concurrent restores coalesce',async()=>{
  let calls=0;
  const t=mock(async(path,opt)=>{
    calls++; a.equal(opt.credentials,'same-origin');a.equal(opt.body.restoreSession,true);
    a.equal(opt.body.sessionToken,undefined);
    return {gstNo:'GST-A',sessionToken:'token-A'};
  },'','');
  await Promise.all([t.call(),t.call()]);
  a.equal(calls,1);a.deepEqual(t.counts(),[0,1]);
});
