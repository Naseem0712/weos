// Run against a localhost WEOS, started with an empty temporary WEOS_DATA_DIR.
const {chromium}=require('playwright'),assert=require('node:assert/strict');
const base='http://127.0.0.1:8000';
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.WEOS_TEST_CHROMIUM,args:['--no-sandbox']});
 try {
  const context=await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
  const gst='36UIXQA'+String(Date.now()).slice(-4)+'F1Z9';
  const reg=await context.request.post(base+'/api/company/workspace/open',{data:{gstNo:gst,pin:'1234',create:true,companyName:'Performance demo',phone:'9870000001',email:'speed@example.com'}});
  assert.equal(reg.status(),200,await reg.text());
  const {sessionToken}=await reg.json(),headers={'X-WEOS-Session':sessionToken};
  await context.request.post(base+'/api/company/getting-started/claim',{headers});
  await context.addInitScript(([gst,sessionToken])=>{
    sessionStorage.setItem('weos.activeCompanyGst',gst);
    sessionStorage.setItem('weos.workspaceSession',sessionToken);
    if (!sessionStorage.getItem('weos.view.v1')) sessionStorage.setItem('weos.view.v1',JSON.stringify({companyGst:gst,view:'dashboard'}));
  },[gst,sessionToken]);
  const page=await context.newPage();page.setDefaultTimeout(8500);
  let errors=[],requests=[],docs=0;
  page.on('request',r=>{requests.push([r.method(),new URL(r.url()).pathname]);if(r.resourceType()==='document')docs++});
  page.on('pageerror',e=>{errors.push(e.message);console.log('PAGE',e.message)});
  await page.goto(base);
  await page.locator('#dashLive').waitFor();
  await page.waitForFunction(()=>document.querySelector('#recentBody')?.dataset.loaded);
  const count=(method,path)=>requests.filter(([m,p])=>m===method && (path instanceof RegExp ? path.test(p):p===path)).length;
  assert.equal(count('GET','/api/products'),0);
  assert.equal(count('GET','/api/sections'),0);
  assert.equal(count('GET',/-library\.js$/),0); assert.equal(count('GET',/-templates\.js$/),0);
  await page.evaluate(()=>setView('cart'));
  await page.locator('#livePreview svg').first().waitFor({state:'attached'});
  await page.waitForFunction(()=>!state.bootstrappingCartCost);
  assert.equal(count('GET','/api/products'),1);
  await page.evaluate(()=>setView('library'));
  await page.waitForFunction(()=>!!state.adminProductSession);
  assert.equal(count('GET',/-library\.js$/),1);
  assert.equal(count('GET',/-templates\.js$/),0);
  await page.evaluate(()=>setView('templates'));
  await page.waitForFunction(()=>!!state.template);
  assert.equal(count('GET',/-templates\.js$/),1);
  // Force another visit to each panel without downloading its bundle again.
  await page.evaluate(()=>{setView('library');setView('templates');});
  assert.equal(count('GET',/-library\.js$/),1); assert.equal(count('GET',/-templates\.js$/),1);
  await page.evaluate(()=>setView('cart'));
  const product=page.locator('#lineProduct');
  await product.selectOption('25mm_prestige');
  await page.waitForFunction(()=>state.livePriceResolved === state.livePriceRequestId && !!state.livePriceDraft);
  const oldPriceCount = count('POST','/api/quote/live');
  const nextPrice = page.waitForResponse(r=>new URL(r.url()).pathname==='/api/quote/live' && r.request().postDataJSON()?.width===1440);
  await page.evaluate(()=>{const w=document.querySelector('#lineW'); for(const v of ['1','14','144','1440']){w.value=v;w.dispatchEvent(new Event('input',{bubbles:true}));}});
  assert.equal((await nextPrice).status(),200);
  assert.equal(count('POST','/api/quote/live'),oldPriceCount+1);
  await page.evaluate(()=>{state.allowStarterSeed=false; markWorkspaceRefreshSaved('cart');});
  await page.locator('#livePreview svg:not([data-startup-example])').first().waitFor({state:'attached'});
  const first=await page.evaluate(()=>({w:document.querySelector('#lineW').value,h:document.querySelector('#lineH').value,count:state.lines.length}));
  const head=page.waitForResponse(r=>r.request().method()==='HEAD' && /\/weos-app\//.test(r.url()));
  assert.equal(await page.evaluate(()=>requestWorkspaceRefresh()),true);
  assert.equal((await head).status(),204);
  await page.waitForFunction(()=>!workspaceRefreshState.triggered);
  assert.deepEqual(await page.evaluate(()=>({w:document.querySelector('#lineW').value,h:document.querySelector('#lineH').value,count:state.lines.length})),first);
  assert.equal(docs,1);
  await page.waitForFunction(()=>state.livePriceResolved === state.livePriceRequestId);
  assert.deepEqual(errors,[]);
  console.log('PASS Browser: dashboard-only startup without designer requests, designer on navigation, library/templates on demand, window refresh stayed in view and preserved draft.');
 } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
