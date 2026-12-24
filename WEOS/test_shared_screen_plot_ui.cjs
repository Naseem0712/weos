const assert = require('node:assert/strict');
const fs = require('node:fs');
const {chromium} = require('playwright');
const source=fs.readFileSync(__dirname+'/website/index.html','utf8');
const region=source.slice(source.indexOf('function screenPlotRow('),source.indexOf('function syncGateUiRows('));
const cfgStart=source.indexOf('function gateCfgFromUi()');
const cfgCode=source.slice(cfgStart,source.indexOf('function renderGateDraftDetails(',cfgStart));
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM||'/usr/bin/chromium',args:['--no-sandbox']});
 try{
  const page=await browser.newPage();
  await page.setContent(source.replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi,'').replace(/<link\b[^>]*>/gi,''));
  await page.evaluate(({region,cfgCode})=>{
   window.$=id=>document.getElementById(id);
   window.esc=v=>String(v??'').replace(/&/g,'&amp;').replace(/"/g,'&quot;').replace(/</g,'&lt;');
   window.state={_gateSecs:[{sectionId:'L1',name:'Exact louver',material:'aluminium',shape:'hollow_rect'}]};
   window.gateSizeUnit=()=> 'mm';window.gateToMm=n=>+n;window.fabricatedRateInputs=()=>({markupPercent:80,saleUnit:'sqft'});
   // Executes the actual website source's plot UI helpers and quote input function.
   new Function(region+'\n'+cfgCode+'\nObject.assign(window,{addScreenPlotRun,addScreenPlotPanel,addScreenPlotItem,restoreScreenPlot,readScreenPlot,gateCfgFromUi});')();
  },{region,cfgCode});
  const result=await page.evaluate(()=>{
   const scr={runs:[{lengthMm:3000,turnDeg:90,panels:[{widthMm:1350,heightMm:1200,gapMm:50,louverSectionId:'L1'},{heightMm:1000,gapMm:45,type:'sliding',slidingScopeConfirmed:true,includeRails:false,hardware:[{name:'Track package',qty:1,rate:2000}],charges:[{name:'Handling',qty:1,rate:200}]}]}],plotCharges:[{name:'Transport',qty:1,rate:1000}]};
   $('gtBayType').value='shared_privacy';
   $('gtScreenLabour').value='120';$('gtScreenInstall').value='40';
   restoreScreenPlot(scr);
   const read=readScreenPlot();
   const c=gateCfgFromUi();
   // New straight design clears plot rows and omits runs in outgoing configuration.
   restoreScreenPlot({});
   const straight=gateCfgFromUi();
   return {read,c,straight};
  });
  assert.equal(result.read.runs[0].turnDeg,90);
  assert.equal(result.c.sharedPrivacyScreen.runs[0].panels[0].louverSectionId,'L1');
  assert.equal(result.c.sharedPrivacyScreen.runs[0].panels[1].hardware[0].rate,2000);
  assert.equal(result.c.sharedPrivacyScreen.plotCharges[0].name,'Transport');
  assert.equal(result.c.sharedPrivacyScreen.runs[0].panels[1].includeRails,false);
  assert.equal(result.straight.sharedPrivacyScreen.runs,undefined);
  console.log('PASS real HTML + native plot DOM helpers + gateCfgFromUi and new-straight reset');
 } finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
