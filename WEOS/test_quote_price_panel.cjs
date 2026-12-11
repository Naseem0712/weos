const fs = require('node:fs'), vm = require('node:vm');
const assert = require('node:assert/strict');
const source = fs.readFileSync(__dirname+'/website/index.html','utf8');
function section(a,b) { const start=source.indexOf(a); assert(start>=0); return source.slice(start,source.indexOf(b,start+1)); }
const scope = vm.createContext({console, setTimeout, clearTimeout});
const script = [
  `const state={lines:[],selectedLine:-1,projectId:'TEST'};
    const nodes={};
    const document={activeElement:null};
    function $(id) { return nodes[id] ||= {value:'',textContent:'',style:{},validity:{},checked:false,
      addEventListener(k,f){this[k]=f}, classList:{remove(){}, add(){}}}; }
    const savedCompanyGst=()=> 'TEST';
    const editingTargetIndex=()=>-1;
    const money=n=> Number(n).toFixed(2);
    const rateMoney=money;
    const currencyPrefix=()=> '₹';
    const roundRate1=n=>Math.round(n*10)/10;
    const formatRateInput=String;
    const isRailingMode=()=>false,isShowerMode=()=>false,isVentMode=()=>false;
    const applyHardwareClarityUi=()=>{throw Error('fixture: stale hardware DOM')};
    let responseFails=false;
    const lineBillableQty=draft=>draft.saleUnit==='opening'?draft.qty:20*draft.qty;
    const lineLiveAmount=draft=>lineBillableQty(draft)*draft.sellingRate;
    const updateLiveCartTotal=()=>{};
    let systemUiWrites=0, hardwareUiWrites=0, weightDomWrites=0;
    const originalWeight=$('windowUnitWeight'); let weightText='';
    Object.defineProperty(originalWeight,'textContent',{get(){return weightText},set(v){weightDomWrites++;weightText=v}});
    const fillWheelSelect=()=>{hardwareUiWrites++};
    const currentLineDraft=(options={})=>{if(!options.pricingOnly)systemUiWrites++; return ({width:1000,height:2000,product:'25mm_prestige',qty:2,
      system:'sliding',saleUnit:$('lineSaleUnit').value||'sqft',sellingRate:$('lineSellRate').value===''?null:Number($('lineSellRate').value),
      windowServiceRates: quoteDraftWindowServiceRates('sliding','window',false)});};
    async function readCanvasEndpoint(path,body){
      if(responseFails) throw Error('fixture offline');
      if(body.lookupSavedRate !== false) throw Error('customer history must never auto-fill');
      const {labourPerSft,installationPerSft}=body.windowServiceRates||{labourPerSft:80,installationPerSft:30};
      return {cost:{total:10000+(labourPerSft+installationPerSft)*40},designCost:{
        labourPerSft,installationPerSft,labourAmount:labourPerSft*40,installationAmount:installationPerSft*40,
        // Backend suggested selling rate is already marked up. It must never be used as base cost.
        suggestedSellRate:999,wheelOptions:[{id:'test'}],windowUnitWeight:{totalKg:22.35,aluminiumKg:1.6,glassKg:18.75,hardwareKg:2}
      }};
    }`,
  section('function setSellDisplay(', '/** Company / project currency'),
  section('function applyProfitPercentToSellRate(', 'function isRailCartLine('),
  section('function windowServiceRateSystem(', 'function drawingHandleStyle('),
  section('function setAutoPriceStatus(', 'function renderLibrary('),
  `async function run(){
    await refreshLivePrice();
    const costOnly=$('lineSellRate').value==='' && $('stickySell').textContent==='₹ —'
      && $('liveCost').textContent==='14400.00' && $('liveProfitAmt').textContent==='₹ —';
    $('lineProfitPct').value='50';
    document.activeElement=$('lineSellRate');
    await refreshLivePrice();
    document.activeElement=null;
    const initial=$('stickySell').textContent;
    const initialRate=$('lineSellRate').value;
    $('quoteLabourRate').value='100';
    $('quoteInstallRate').value='';
    $('quoteLabourRate').input();
    clearTimeout(state.liveTimer); state.liveTimer=null;
    await refreshLivePrice();
    const updated=$('stickySell').textContent, updatedRate=$('lineSellRate').value;
    const beforeToggle=[systemUiWrites,hardwareUiWrites,weightDomWrites];
    $('quoteSupplyOnly').checked=true; $('quoteSupplyOnly').change();
    await new Promise(done=>setTimeout(done,300));
    const drawingUnchanged=beforeToggle.join(',')===[systemUiWrites,hardwareUiWrites,weightDomWrites].join(',');
    const supply={sell:$('stickySell').textContent, parts:$('liveCostParts').textContent,
      override:currentLineDraft().windowServiceRates.installationPerSft,
      normal:windowRateBase()?.installationPerSft ?? state.quoteServiceEffective.installationPerSft};
    $('quoteSupplyOnly').checked=false; $('quoteSupplyOnly').change(); clearTimeout(state.liveTimer); state.liveTimer=null;
    await refreshLivePrice();
    const restored=$('stickySell').textContent;
    $('lineProfitPct').value='';
    handleQuoteMarkupInput();
    const clearedImmediately=$('lineSellRate').value==='' && $('stickySell').textContent==='₹ —';
    await new Promise(done=>setTimeout(done,300));
    const clearedPersisted=$('lineSellRate').value==='' && $('liveProfitAmt').textContent==='₹ —'
      && $('stickySell').textContent==='₹ —';
    $('lineSellRate').value='350';
    $('quoteLabourRate').value='120'; $('quoteLabourRate').input();clearTimeout(state.liveTimer); state.liveTimer=null;
    await refreshLivePrice();
    const manual=$('stickySell').textContent, weight=$('windowUnitWeight').textContent;
    $('lineProfitPct').value='50'; responseFails=true; await refreshLivePrice();
    const retry=$('quoteAutoPriceRetry').hidden === false && $('lineSellRate').value === '';
    return {initial,initialRate,updated,updatedRate,supply,restored,retry,manual, weight,costOnly,clearedImmediately,clearedPersisted,drawingUnchanged};
  }`
].join('\n');
vm.runInContext(script,scope);
vm.runInContext('run()',scope).then(r=>{
  assert.equal(r.costOnly,true);
  assert.equal(r.clearedImmediately,true);
  assert.equal(r.clearedPersisted,true);
  assert.equal(r.drawingUnchanged,true);
  assert.equal(r.initial,'21600.00');
  assert.equal(r.initialRate,'540');
  assert.equal(r.updated,'22800.00'); // +20/sq ft * 40 sq ft * 1.5
  assert.equal(r.updatedRate,'570');
  assert.equal(r.supply.sell,'21000.00');
  assert.equal(r.supply.override,0);
  assert.equal(r.supply.normal,30);
  assert.match(r.supply.parts,/Install 0.00 @ 0.00/);
  assert.equal(r.restored,r.updated);
  assert.equal(r.manual,'14000.00');
  assert.equal(r.retry,true);
  assert.match(r.weight,/22.35 kg.*Hardware allowance 2.00 kg/);
  console.log('WEOS panel: live cost, markup, one rate edit, supply-only, manual sale rate and unit weight OK');
}).catch(e=>{console.error(e);process.exitCode=1;});
