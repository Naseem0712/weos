// Run: node WEOS/test_auth_panel_design.cjs
const fs = require('node:fs'), vm = require('node:vm'), assert = require('node:assert/strict');
const html = fs.readFileSync(__dirname + '/website/index.html', 'utf8');
for (const [, script] of html.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script>/g)) new vm.Script(script);
function code(name) {
  const m=html.match(new RegExp('function '+name+'\\([^]*?\\n}','m'));
  assert.ok(m,name);return m[0];
}
const nodes=new Map();
const el=id=>{
  if (!nodes.has(id)) nodes.set(id,{value:'',textContent:'',hidden:false,dataset:{},input:{},
    append(child){this.child=child;}, removeAttribute(){},setAttribute(name,value){this[name]=value;},
    focus(options){this.focusDetails=options;}, querySelector(){return this.input;}});
  return nodes.get(id);
};
let authenticated=false;
const storage=new Map();
const ctx=vm.createContext({state:{workspaceAuthMode:'login'},$:el,isCompanyLoggedIn:()=>authenticated,
   isInstalledCutList:()=>false, sessionStorage:{getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v)}});
vm.runInContext("const COMPANY_GREETING_KEY='cutlist.verifiedCompanyGreeting'",ctx);
for (const fn of ['safeAuthGreeting','paintCompanyAuthGreeting','renderWorkspaceAccess',
  'setCompanyAuthMode','syncRegistrationMode','syncCompanyAuthButton']) vm.runInContext(code(fn),ctx);
ctx.renderWorkspaceAccess();
assert.equal(el('coLoginFold').hidden,false);
assert.equal(el('coSignedIn').hidden,true);
assert.match(el('coAuthGreeting').textContent,/Welcome to CutList/);
ctx.sessionStorage.setItem('cutlist.verifiedCompanyGreeting','Verified Fabricators');
ctx.paintCompanyAuthGreeting();
assert.equal(el('coAuthGreeting').textContent,'Welcome back, Verified Fabricators');
ctx.setCompanyAuthMode('create',true);
assert.equal(el('coAuthGreeting').textContent,'Start with CutList');
assert.equal(el('coLoginFold').dataset.mode,'create');
assert.deepEqual({...el('coAuthTitle').focusDetails},{preventScroll:true});
el('coGstLoginName').value='Test Windows';
ctx.paintCompanyAuthGreeting();
assert.equal(el('coAuthGreeting').textContent,'Welcome, Test Windows');
el('coNoGst').checked=true;
ctx.syncRegistrationMode();
assert.equal(el('coGstPinField').hidden,true);
assert.match(el("coLoginInstructions").textContent,/4-digit PIN, 6-digit PIN, or password/);
assert.equal(el('btnCoGstAuth').textContent,'Send activation link');
ctx.setCompanyAuthMode('login',true);
assert.equal(el('coLoginFold').dataset.motion,'1');
assert.equal(el('coGstPinField').hidden,false);
assert.equal(el('coGuestName').hidden,true);
ctx.state.workspace={company:{companyName:'My Test Workshop'}};
authenticated=true;
ctx.renderWorkspaceAccess();
assert.equal(el('coLoginFold').hidden,true);
assert.equal(el('coSignedIn').hidden,false);
assert.equal(el('coSignedInName').textContent,'My Test Workshop');
assert.equal((html.match(/id="btnHubLogout"/g)||[]).length,1);
authenticated=false;
ctx.renderWorkspaceAccess();
assert.equal(el('coLoginFold').hidden,false);
assert.equal(el('coSignedIn').hidden,true);
assert.match(html,/#coPinReset::backdrop/);
assert.match(html,/@media\(prefers-reduced-motion:reduce\)[^]*?transition:none!important;animation:none!important/);
console.log('PASS: live signup name, verified vendor greeting, mirrored modes, optional GST, and login hidden after authentication.');
