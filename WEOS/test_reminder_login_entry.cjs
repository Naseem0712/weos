// Cold email login must work before deferred bundles and network restoration.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync(__dirname+'/website/index.html','utf8');
for(const [,script] of html.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script>/g))new vm.Script(script);
function source(name){
 const m=html.match(new RegExp('(?:async )?function '+name+'\\([^]*?\\n}','m'));assert.ok(m,name);return m[0];
}
const init=html.slice(html.indexOf('(async function init(){'),html.indexOf('async function restoreUnloadedQuote'));
async function scenario(path,search,token='',scan=false){
 const calls=[];const context=vm.createContext({
  URLSearchParams,location:{pathname:path,search},window:{WEOS_SCAN_TOKEN:scan,addEventListener(){}},navigator:{},document:{addEventListener(){}},
  savedSessionToken:()=>token,takeSignupLink:()=>'',showDirectSignup:()=>calls.push('signup'),
  setCompanyAuthMode:v=>calls.push('mode:'+v),setView:(v,o)=>calls.push('view:'+v+':'+o.skipCompanyInit),
  showWorkspaceStartup:()=>{},saveViewPosition:()=>{},viewPersistenceReady:false,
  resumeWorkspaceAndCart:async o=>calls.push('restore:'+Boolean(o.loginEntry)),prepareCutListOfflineShell(){},
  $:()=>null,checkEngineInForeground(){},setInterval(){},updatePdfLinks(){},bindWorkspacePullRefresh(){}
 });
 for(const fn of ['wantsCreateAccountLink','wantsExistingAccountLink','wantsGuestSignup','showDirectLogin'])vm.runInContext(source(fn),context);
 await vm.runInContext(init,context);
 return calls;
}
(async()=>{
 assert.deepEqual(await scenario('/login','?utm_source=reminder'),['mode:login','view:company:true']);
 assert.deepEqual(await scenario('/login','','stored-session'),['restore:true']);
 assert.deepEqual(await scenario('/signup',''),['signup']);
 assert.deepEqual(await scenario('/',''),['signup']);
 assert.deepEqual(await scenario('/','?install=1'),['mode:login','view:company:true']);
 assert.deepEqual(await scenario('/login','?scan=x','',true),['restore:false']);
 // This cleanup must not assume the lazily loaded Product Library exists.
 assert.match(source('wipeLoggedOutUi'),/if \(typeof clearAdminBrand === 'function'\) clearAdminBrand\(\)/);
 console.log('PASS: cold reminder login, stored session restore, signup, install, scan and deferred-library guard');
})().catch(e=>{console.error(e);process.exitCode=1;});
