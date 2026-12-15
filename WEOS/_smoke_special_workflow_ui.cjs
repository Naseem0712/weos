/* Run against localhost:8000 with a temporary standalone WEOS database. */
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const base='http://127.0.0.1:8000';
(async()=>{
 const b=await chromium.launch({executablePath:process.env.WEOS_TEST_CHROMIUM,args:['--no-sandbox']});
 try {
  const context=await b.newContext({viewport:{width:390,height:844},hasTouch:true,isMobile:true});
  const gst='36UIXQA'+String(Date.now()).slice(-4)+'F1Z9';
  const reg=await context.request.post(base+'/api/company/workspace/open',{data:{gstNo:gst,pin:'1234',create:true,companyName:'Synthetic special UI',phone:'9870000001',email:'gate@example.com'}});
  assert.equal(reg.status(),200,await reg.text());
  const {sessionToken}=await reg.json(),headers={'X-WEOS-Session':sessionToken};
  await context.request.post(base+'/api/company/getting-started/claim',{headers});
  await context.addInitScript(([gst,sessionToken])=>{
    sessionStorage.setItem('weos.activeCompanyGst',gst);
    sessionStorage.setItem('weos.workspaceSession',sessionToken);
  },[gst,sessionToken]);
  const page=await context.newPage();page.setDefaultTimeout(10000);
  const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.goto(base);await page.locator('#view-cart').waitFor();
  await page.waitForFunction(()=>!state.bootstrappingCart && !state.bootstrappingCartCost && state.products.length>0);
  await page.selectOption('#lineProductFamily','gate');
  await page.locator('#gateTools').waitFor();
  assert.equal(await page.locator('#lineFrameMaterial').isVisible(),false);
  await page.selectOption('#gtBayType','sliding_gate');
  assert.equal(await page.locator('#gtFoldRight').isVisible(),false);
  await page.selectOption('#lineSaleUnit','opening');
  await page.fill('#lineSellRate','5000');
  await page.waitForFunction(()=>state._gateQuote?.commercial?.saleUnit==='opening' && state._gateQuote?.commercial?.sellingAmount===5000);
  assert.match(await page.locator('#stickySell').textContent(),/5,000/);
  assert.equal(await page.evaluate(()=>gateCfgFromUi().foldRight),0);
  let cfg = await page.evaluate(()=>gateCfgFromUi());
  assert.equal(cfg.louverSpacingMode,'pattern_fit');
  await page.selectOption('#gtPatternType','mixed');
  await page.locator('#gtPatternBlock').waitFor();
  assert.equal(await page.locator('#gtLouverSec').isVisible(),false);
  assert.equal(await page.locator('#gtPatternRows [data-pat-gap]').count(),1);
  await page.selectOption('#gtPatternType','custom');
  await page.locator('#gtCustomBlock').waitFor();
  assert.equal(await page.locator('#gtDirection').isVisible(),false);
  assert.equal(await page.locator('#gtCustomMembers [data-custom-axis]').count(),1);
  await page.click('#gtCustomAdd');
  const customRows=page.locator('#gtCustomMembers .gate-custom-member');
  assert.equal(await customRows.count(),2);
  await customRows.last().locator('[data-custom-axis]').selectOption('horizontal');
  assert.equal(await customRows.last().locator('[data-custom-axis]').inputValue(),'horizontal');
  await page.evaluate(()=>{
    const select = document.querySelector('#gtFrameSec');
    const section=select.value;
    const rows=[...document.querySelectorAll('#gtCustomMembers .gate-custom-member')];
    rows.forEach((row,i)=>{
      const profile=row.querySelector('[data-custom-section]');
      profile.add(new Option(section,section,true,true));
      row.querySelector('[data-custom-offset]').value = i ? 240 : 70;
      row.querySelector('[data-custom-start]').value = i ? 350 : 10;
      row.querySelector('[data-custom-end]').value = i ? 850 : 580;
    });
  });
  await page.click('#btnGateCalc');
  await page.waitForFunction(()=>state._gateQuote?.louverSpacingMode==='custom_members' && state._gateQuote.patternFits===true);
  assert.deepEqual(await page.evaluate(()=>state._gateQuote.fillMetas[0].layout.blades.map(b=>b.axis)),['vertical','horizontal']);
  await customRows.last().locator('[data-custom-start]').fill('80');
  await page.click('#btnGateCalc');
  await page.waitForFunction(()=>state._gateQuote?.louverSpacingMode==='custom_members' && state._gateQuote.patternFits===false);
  assert.ok((await page.locator('#gateErr').textContent()).length>0);

  await page.selectOption('#lineProductFamily','shower');
  await page.locator('#showerTools').waitFor();
  assert.equal(await page.locator('#sharedMaterialRow').isVisible(),false);
  assert.equal(await page.locator('#shLegacySell').isVisible(),false);
  await page.selectOption('#shPartition','');
  await page.selectOption('#lineSaleUnit','opening');
  await page.fill('#lineSellRate','12000');
  await page.waitForFunction(()=>state.shower?.quote?.commercial?.saleUnit==='opening' && state.shower.quote.commercial.inputRate===12000);
  assert.match(await page.locator('#stickySell').textContent(),/12,000/);
  assert.equal(await page.locator('#lineSaleUnit option[value=kg]').isDisabled(),true);
  assert.deepEqual(errors,[]);
  console.log('PASS: mobile specialty controls, authoritative gate/shower prices, mixed/custom designer fields and unavailable weight guard.');
 } finally {await b.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
