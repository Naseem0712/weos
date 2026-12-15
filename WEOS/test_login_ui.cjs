// Run: node WEOS/test_login_ui.cjs
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const html = fs.readFileSync(__dirname + '/website/index.html', 'utf8');
for (const [, script] of html.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script>/g)) new vm.Script(script);
function source(name) {
  const match = html.match(new RegExp('(?:async )?function ' + name + '\\([^]*?\\n}', 'm'));
  assert.ok(match, name);
  return match[0];
}
const elements = new Map();
const $ = id => {
  if (!elements.has(id)) elements.set(id, {value:'old customer',textContent:'old project',hidden:false,title:'old project',dataset:{},style:{},replaceChildren(){},classList:{add(){},remove(){}},setAttribute(k,v){this[k]=v;},removeAttribute(k){delete this[k];}});
  return elements.get(id);
};
function storage(){const data=new Map();return {getItem:k=>data.get(k)||null,setItem:(k,v)=>data.set(k,v),removeItem:k=>data.delete(k)};}
let loggedIn=false, offlineCleared=0;
const state={workspaceRestored:false,projectId:null,lines:[]};
const ctx=vm.createContext({window:{CutListOffline:{clear(){offlineCleared++;}}},URLSearchParams,state,$,isCompanyLoggedIn:()=>loggedIn,isInstalledCutList:()=>false,paintCompanyAuthGreeting(){},safeAuthGreeting:x=>x,savedCompanyGst:()=> 'COMPANY_A',sessionStorage:storage(),localStorage:storage(),WEOS_CART_KEY:'weos.cart.v1',cancelScrollRestore:null,WEOS_VIEW_KEY:'view',WEOS_GST_KEY:'gst',WEOS_SESSION_KEY:'session',clearTimeout,hydrateCartLines:x=>x,clearDraftSellingPrice(){},adoptCartQuoteGroups(){},isPlaceholderProjectName:x=>!x,console});
for(const name of ['restoreCartSession','persistCartSession','projectDisplayName','refreshSetupSummary','updatePdfLinks','wipeLoggedOutUi','pingEngine','renderWorkspaceAccess','setCompanyAuthMode','syncCompanyAuthButton','syncRegistrationMode','companySignupMissingField','wantsCreateAccountLink'])vm.runInContext(source(name),ctx);
const pack={companyGst:'COMPANY_A',projectId:'P1',name:'Private project',customer:'Private customer',lines:[{lineId:'1'}]};
ctx.sessionStorage.setItem('weos.cart.v1',JSON.stringify(pack));
assert.equal(ctx.restoreCartSession(),false);
assert.equal(state.projectId,null);
assert.equal(ctx.projectDisplayName(),'');
ctx.updatePdfLinks();assert.equal($('projPill').hidden,true);assert.equal($('projPill').textContent,'');
loggedIn=true;
assert.equal(ctx.restoreCartSession(),true);assert.equal(state.projectId,'P1');
state.projectId=null;ctx.sessionStorage.setItem('weos.cart.v1',JSON.stringify({...pack,companyGst:'COMPANY_B'}));
assert.equal(ctx.restoreCartSession(),false);assert.equal(state.projectId,null);
ctx.sessionStorage.setItem('weos.cart.v1',JSON.stringify({...pack,companyGst:undefined}));
assert.equal(ctx.restoreCartSession(),false); // Unowned legacy caches must not cross accounts.
loggedIn=false;state.projectId='P1';state.lines=[{lineId:'1'}];
ctx.wipeLoggedOutUi();assert.equal(offlineCleared,1);assert.equal(state.projectId,null);assert.equal(state.lines.length,0);
for(const id of ['cartName','cartCustomer','projCustName','projMobile'])assert.equal($(id).value,'');
assert.equal($('projPill').hidden,true);assert.equal(ctx.sessionStorage.getItem('weos.cart.v1'),null);
ctx.renderWorkspaceAccess({area:'Window Cart'});
assert.equal($('side').dataset.auth,'guest');
assert.match($('coGuestNoticeText').textContent,/Window Cart/);
assert.equal($('coCompanySettings').hidden,true);
state.workspaceAccessReason='expired';ctx.renderWorkspaceAccess();
assert.equal($('coGuestNoticeTitle').textContent,'Your session ended');
assert.equal(ctx.wantsCreateAccountLink('?signup=1&utm_source=instagram'),true);
assert.equal(ctx.wantsCreateAccountLink('?signup=0'),false);
assert.equal(ctx.wantsCreateAccountLink('?utm_source=facebook','/signup'),true);
assert.equal(ctx.wantsCreateAccountLink('?scan=','/signup'),false);
assert.equal(ctx.wantsCreateAccountLink('?signup=1&scan=quote'),false);
assert.equal(ctx.wantsCreateAccountLink('?signup=1&notifications=1'),false);
assert.match(source('resumeWorkspaceAndCart'),/!isCompanyLoggedIn\(\).*?!state\.workspaceRestoreDeferred/s);
ctx.setCompanyAuthMode('create');
assert.equal($('btnCoGstAuth').textContent,'Create account');
assert.equal($('coGuestEmail').hidden,false);
assert.equal($('coInstallShortcut').hidden,false);
const registration={looksGst:true,compact:'36TESTA0000A1ZZ',regName:'Example company',regEmail:'vendor@example.test',emailValid:true};
assert.equal(ctx.companySignupMissingField({...registration,regName:''})[0],'coGstLoginName');
assert.equal(ctx.companySignupMissingField({...registration,regEmail:''})[0],'coGstLoginEmail');
assert.match(ctx.companySignupMissingField({...registration,emailValid:false})[1],/valid company email/);
assert.equal(ctx.companySignupMissingField(registration),null);

ctx.setCompanyAuthMode('login');
assert.equal($('coGuestEmail').hidden,true);
loggedIn=true;ctx.renderWorkspaceAccess();
assert.equal($('side').dataset.auth,'company');
assert.equal($('coGuestNotice').hidden,true);
assert.equal($('coCompanySettings').hidden,false);
(async()=>{
 vm.runInContext('let engineHealthPending = false; let engineHealthFailures = 0;',ctx);
 $('enginePill').style.background='#eab308';
 ctx.api=async()=>({status:'ok'});const pending=ctx.pingEngine();assert.equal($('enginePill').style.background,'#eab308');await pending;assert.equal($('enginePill').style.background,'#166534');
 ctx.api=async()=>{throw Error('offline')};await ctx.pingEngine();assert.equal($('enginePill').style.background,'#a16207');await ctx.pingEngine();assert.equal($('enginePill').style.background,'#b91c1c');
 assert.equal($('enginePill').textContent,'');
 const init=html.slice(html.indexOf('(async function init(){'));
 assert.ok(init.indexOf('await restoreCompanyWorkspace({loadCatalogue:false})')<init.indexOf('restoreCartSession()'));
 console.log('PASS: script syntax, logged-out privacy, company cache isolation, logout clearing, connection states, startup order');
})().catch(e=>{console.error(e);process.exitCode=1;});
