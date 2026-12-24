const assert=require('node:assert/strict'),fs=require('fs'),vm=require('vm');
const html=fs.readFileSync(__dirname+'/website/index.html','utf8');
const snippet=html.slice(html.indexOf('// Historical markup is private'),html.indexOf('function fabricatedRateInputs()'));
function element(value=''){return {value,children:[],style:{},append(...xs){this.children.push(...xs)},replaceChildren(){this.children=[]},dispatchEvent(){this.applied=(this.applied||0)+1}}}
const fields=Object.fromEntries(['projCustName','projMobile','projCustGst','lineProduct','lineSeries','lineSellRate','lineProfitPct','customerMarkupHistory','customerMarkupHistoryRows','rManual','rMarkup','vtSellRate','vtMarkup','partMarkup','partSell','gtBayType','gtFrameSec','shPartition'].map(id=>[id,element()]));
fields.projCustName.value='A';fields.lineProduct.value='p';fields.lineSeries.value='s';
let world='window',session='one',locked=false,handler,resolve,requests=0,rail=0,vent=0;
const state={view:'cart',projectId:'draft'};
const ctx=vm.createContext({state,$:id=>fields[id],URLSearchParams,document:{createElement:()=>element()},Event:class{},designerWorld:()=>world,selectedProductMeta:()=>({}),savedSessionToken:()=>session,savedCompanyGst:()=>'company',isCompanyLoggedIn:()=>true,quoteCanvasLocked:()=>locked,money:(v,c)=>c+' '+v,fabricatedSaleUnitLabel:x=>x,railingCalc:()=>rail++,ventCalc:()=>vent++,setTimeout:f=>(handler=f,1),clearTimeout:()=>{},api:()=>{requests++;return new Promise(r=>resolve=r)}});
vm.runInContext(snippet,ctx);
const run=code=>vm.runInContext(code,ctx);
const tick=()=>new Promise(setImmediate);
(async()=>{
 run('queueCustomerMarkupHistory()'); handler();
 const r={product:'p',series:'s',variant:'',markup:0,rate:100,currency:'INR',saleUnit:'sqft',quoteId:'Q1',date:'2026-01-01'};
 resolve({items:[r]}); await tick();
 assert.equal(fields.lineProfitPct.value,''); // never auto apply
 let btn=fields.customerMarkupHistoryRows.children[0].children[1];
 assert.equal(btn.textContent,'Use 0%'); btn.onclick(); assert.equal(fields.lineProfitPct.value,'0');assert.equal(fields.lineSellRate.value,'');
 run('queueCustomerMarkupHistory()');assert.equal(requests,1);
 fields.lineSeries.value='other'; run('queueCustomerMarkupHistory()');assert.equal(fields.customerMarkupHistoryRows.children.length,0);
 fields.lineProfitPct.value='';btn.onclick();assert.equal(fields.lineProfitPct.value,''); // stale product
 fields.lineSeries.value='s';fields.projCustName.value='B';run('queueCustomerMarkupHistory()');handler();
 fields.projCustName.value='C';run('queueCustomerMarkupHistory()');resolve({items:[r]});await tick();
 assert.equal(fields.customerMarkupHistoryRows.children.length,0); // stale customer
 handler();resolve({items:[{...r,markup:30}]});await tick();
 btn=fields.customerMarkupHistoryRows.children[0].children[1]; locked=true;btn.onclick();
 assert.equal(fields.lineProfitPct.value,'');
 locked=false;session='two';btn.onclick();assert.equal(fields.lineProfitPct.value,'');
 console.log('PASS: exact series, 0% markup, explicit click, historical rate never copied, stale customer/session/series and approved lock protections.');
})().catch(e=>{console.error(e);process.exit(1)});
