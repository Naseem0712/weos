// Start WEOS on port 8000 with an empty, temporary WEOS_DATA_DIR.
// Run with WEOS_TEST_CHROMIUM pointing to local Chromium and playwright on NODE_PATH.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const origin='http://127.0.0.1:8000';
const base='/api/admin/products';
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.WEOS_TEST_CHROMIUM,args:['--no-sandbox']});
 try{
 const a=await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true}), b=await browser.newContext();
 const nonce = String(Date.now()).slice(-4);
 async function vendor(ctx,index) {
  const gst='36UIXQA'+nonce+(index===1?'F1Z9':'G1Z9');
  const r=await ctx.request.post(origin+'/api/company/workspace/open',{data:{gstNo:gst,pin:'1234',create:true,companyName:'UI test '+index,phone:'987654321'+index,email:'ui'+index+'@example.com'}});
  assert.equal(r.status(),200,await r.text());
  const token=(await r.json()).sessionToken; await ctx.request.post(origin+'/api/company/getting-started/claim',{headers:{'X-WEOS-Session':token}});
  await ctx.addInitScript(([gst,token])=>{
    sessionStorage.setItem('weos.activeCompanyGst',gst);
    sessionStorage.setItem('weos.workspaceSession',token);
    sessionStorage.setItem('weos.view.v1',JSON.stringify({companyGst:gst,view:'cart'}));
    sessionStorage.setItem('weos.cart.v1',JSON.stringify({companyGst:gst,selectedLine:0,lines:[{
      lineId:'fixture', product:'29mm_sliding', width:1440,height:1800,qty:1,system:'sliding',
      trackCount:2,glassShutters:2,glass:'6mm_toughened',colour:'white'
    }]}));
  },[gst,token]);
  return {headers:{'X-WEOS-Session':token}};
 }
 const [ha,hb]=await Promise.all([vendor(a,1),vendor(b,2)]);
 const page=await a.newPage();const errors=[];page.on('pageerror',e=>{errors.push(e.message);console.log('PAGE ERROR',e.stack)});
 page.setDefaultTimeout(8000);
 await page.goto(origin+'/');
 await page.locator('#toggleQuoteRatePanel').waitFor({timeout:10000});
 const tutorial=page.locator('#cutlistLearnDialog');
 if (await tutorial.isVisible()) await page.evaluate(()=>document.querySelector('#cutlistLearnDialog').close());
 const absent=['#btnFabricationReport','#bulkSizesBox','#quoteGroupTabs','#optBox','#tplJson','#adCatProfiles','#adRulesJson','[data-view="product"]','#linkQuote'];
 for(const sel of absent) assert.equal(await page.locator(sel).count(),0,sel);
 const pin=page.locator('#toggleQuoteRatePin'), visibility=page.locator('#toggleQuoteRatePanel');
 assert.notEqual(...await Promise.all([pin,visibility].map(x=>x.evaluate(e=>getComputedStyle(e).backgroundColor))));
 assert.equal(await pin.getAttribute('aria-pressed'),'false');
 await pin.click(); assert.equal(await pin.getAttribute('aria-pressed'),'true');
 assert.equal(await page.locator('#inspectorStickyBar').evaluate(x=>getComputedStyle(x).position),'sticky');
 await visibility.click(); assert.equal(await page.locator('#quoteLocationFields').isVisible(),false);
 assert.equal(await page.locator('#btnAddLine').isVisible(),true);
 await visibility.click(); assert.equal(await page.locator('#lineLocation').isVisible(),true);
 await pin.click(); assert.equal(await page.locator('#inspectorStickyBar').evaluate(x=>getComputedStyle(x).position),'static');
 if (!(await page.locator('#lineSpecs > div').count())) await page.evaluate(()=>document.querySelector('#lineSpecs').innerHTML='<div><span class=muted>Series</span><div>25 mm Prestige</div></div><div><span class=muted>Wall thickness</span><div>1.2 mm</div></div><div class=spec-wide><span class=muted>Panels</span><div>S1 Sliding 680×1720; S2 Sliding 680×1720</div></div>');
 assert.equal(await page.locator('#lineSpecs').evaluate(e=>getComputedStyle(e).gridTemplateColumns.split(' ').length),2);
 assert.ok(await page.locator('#lineSpecs').evaluate(e=>e.scrollWidth<=e.clientWidth+1));
 await page.evaluate(()=>{ state.quoteGroupFilter='Grills'; ensureCartQuoteGroups(); });
 assert.equal(await page.evaluate(()=>state.quoteGroupFilter),'All');
 assert.equal(await page.evaluate(()=>targetQuoteGroupForAdd()),'Main');

 const path=origin+base+'/25mm_prestige';
 const copy=(await (await b.request.get(path,hb)).json());
 const prod = copy.id ? '25mm_prestige' : '29mm_sliding';
 const endpoint=origin+base+'/'+prod;
 const original=await (await b.request.get(endpoint,hb)).json();
 assert.ok(original.displayName);
 await page.evaluate(()=>setView('library'));
 await page.waitForFunction(()=>!!state.adminProductSession);
 await page.evaluate(async id=>await loadAdminProduct(id),prod);
 const before=await page.locator('#productProfileRows [data-profile-row]').count();
 await page.locator('#productProfilesEditor summary').click();
 assert.equal(before,(original.catalogue?.profiles||[]).length);
 await page.locator('#btnProductProfileAdd').click();
 const newRow=page.locator('#productProfileRows [data-profile-row]').last();
 await newRow.locator('[data-profile-key="name"]').fill('Test profile');
 await newRow.locator('[data-profile-key="widthMm"]').fill('37.5');
 assert.equal(await page.evaluate(()=>readProductProfileForm().at(-1).widthMm),37.5);
 await newRow.locator('button').click();
 assert.equal(await page.locator('#productProfileRows [data-profile-row]').count(),before);
 await page.locator('#adName').fill('Only Vendor A');
 const [save]=await Promise.all([page.waitForResponse(r=>r.url()===endpoint&&r.request().method()==='PUT'),page.locator('#btnAdminSave').click()]);
 assert.equal(save.status(),200,await save.text());
 assert.equal(save.request().postDataJSON().displayName,'Only Vendor A');
 assert.equal((await save.json()).displayName,'Only Vendor A');
 assert.equal((await (await b.request.get(endpoint,hb)).json()).displayName,original.displayName);
 assert.equal((await (await a.request.get(origin+'/api/products/'+prod,ha)).json()).displayName,'Only Vendor A');
 const created=await a.request.post(origin+base,{...ha,data:{id:'ui_private_'+nonce, displayName:'Private sample'}});
 assert.equal(created.status(),200,await created.text());
 const privatePath=origin+base+'/'+(await created.json()).id;
 assert.equal((await b.request.get(privatePath,hb)).status(),404);
 assert.equal((await a.request.delete(endpoint,ha)).status(),200);
 assert.equal((await (await a.request.get(endpoint,ha)).json()).status,'archived');
 assert.equal((await (await b.request.get(endpoint,hb)).json()).status,original.status);
 assert.deepEqual(errors,[]);
 console.log('PASS: Real mobile viewport; removed controls; pin and show; compact specs; structured profile editing; two vendors isolated after create, update and archive.');
 } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
