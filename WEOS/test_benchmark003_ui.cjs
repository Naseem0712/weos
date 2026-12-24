const assert=require('node:assert/strict'), fs=require('node:fs'), vm=require('node:vm');
const src=fs.readFileSync(__dirname+'/website/index.html','utf8');
const block=(a,b)=>{const i=src.indexOf(a),j=src.indexOf(b,i+a.length);assert(i>=0&&j>i);return src.slice(i,j)};
const state={view:'cart',projectId:'TEST',selectedLine:null,lines:[],draftCasementLayout:{bands:[{heightMm:1735,panels:[{widthMm:2085}]}]}};
const fields={lineW:{value:'2275'},lineH:{value:'1985'},lineSystem:{value:'casement'},btnAddLine:{},btnAddAsNew:{},gtBladeCount:{readOnly:true},gateErr:{}};
let promises=[], actualCfg={widthMm:2475,heightMm:1825,qty:2,markupPercent:30,saleUnit:'kg',finish:'wood_oak',notes:'A01'}, toast=[];
const ctx=vm.createContext({state,$:id=>fields[id],clearTimeout(){},gateUiSizeValid:()=>true,savedSessionToken:()=> 'TEST',isGateMode:()=>true,ensureGateSectionOptions:async()=>{},syncGateUiRows(){},gateCfgFromUi:()=>structuredClone(actualCfg),setAutoPriceStatus(){},toast:v=>toast.push(v),readCanvasEndpoint:(path,cfg,timeout)=>new Promise((resolve,reject)=>promises.push({path,cfg,timeout,resolve,reject})),stampLineAmount(){},stampItemSnapshot(){},ensureLineId:x=>x,stampLinePreviewSvg:(l,s)=>l.preview=s,placeCartLine:l=>{state.lines.push(l);return {updated:false}},resetDraftPlacementAfterAdd(){},invalidatePdfCache(){},persistCartSession(){},renderCart(){},scheduleSave(){},syncAddButton(){},casementBandHeightMm:()=>Number(fields.lineH.value),casementBandWidthMm:()=>Number(fields.lineW.value),ensureCasementPanels(){},isRailCartLine:()=>false});
vm.runInContext(block('function resizeCasementDraftToOpening(', 'function ensureCasementPanels('),ctx);
vm.runInContext(block('function lineBillableQty(', 'function applyQuoteLineRate('),ctx);
vm.runInContext(block('async function gateAdd(', 'let partitionGlassRules'),ctx);
vm.runInContext(block('function syncFabricatedQuoteFields(', 'function showShowerTools('),ctx);
const tick=()=>new Promise(r=>setImmediate(r));
(async()=>{
 ctx.resizeCasementDraftToOpening('height');ctx.resizeCasementDraftToOpening('width');
 assert.equal(state.draftCasementLayout.bands[0].heightMm,1985);assert.equal(state.draftCasementLayout.bands[0].panels[0].widthMm,2275);
 state.draftCasementLayout={bands:[{heightMm:1485,panels:[{widthMm:725},{widthMm:825},{widthMm:725}]},{heightMm:500,panels:[{widthMm:2275}]}]};
 fields.lineH.value='2000';ctx.resizeCasementDraftToOpening('height');
 assert.equal(state.draftCasementLayout.bands.reduce((sum,b)=>sum+b.heightMm,0),2000);
 fields.lineW.value='2400';ctx.resizeCasementDraftToOpening('width');
 for(const b of state.draftCasementLayout.bands) assert.equal(b.panels.reduce((sum,p)=>sum+p.widthMm,0),2400);
 // A01: preview changes while independent commit is outstanding; double click cannot duplicate.
 const add=ctx.gateAdd();await tick();assert.equal(promises.length,1);assert.equal(promises[0].path,'/api/gate/quote');assert.equal(promises[0].timeout,30000);assert.equal(fields.btnAddLine.disabled,true);
 await ctx.gateAdd(); actualCfg.bladeCount=32; // auto-readonly output, not user edit
 promises[0].resolve({svg:'new A01 svg',quote:{widthMm:2475,heightMm:1825,qty:2,patternFits:true,commercial:{saleUnit:'kg',sellingRate:594.718139,sellingAmount:58741.50}}});
 await add; assert.equal(state.lines.length,1);assert.equal(state.lines[0].preview,'new A01 svg');assert.equal(state.lines[0].commercialTotal,58741.50);assert.equal(fields.btnAddLine.disabled,false);
 const pending=ctx.gateAdd();await tick();actualCfg.widthMm=2500;promises[1].resolve({quote:{widthMm:2475,heightMm:1825}});await pending;assert.equal(state.lines.length,1);assert.match(toast.at(-1),/configuration changed/);
 const fail=ctx.gateAdd();await tick();promises[2].reject(new Error('Request timed out'));await fail;assert.match(toast.at(-1),/Request timed out/);assert.equal(state.lines.length,1);
 // A02: sqm is enabled, rft remains restricted, existing kg behavior preserved.
 const options=['sqft','sqm','rft','opening','kg'].map(value=>({value,hidden:false,disabled:false}));fields.lineSaleUnit={value:'sqft',options,querySelector:()=>options.at(-1)};
 ctx.syncFabricatedQuoteFields('gate');assert.equal(options[1].disabled,false);assert.equal(options[2].disabled,true);
 assert.match(src,/show\('wrapMeshRate', meshOn\)/);
 assert.match(src,/id="wrapMeshRate"[^>]*><label[^>]*>Mesh rate/);
 // Same area quantization as server live_pricing, before multiplying the stored rate.
 assert.equal(ctx.lineProductAmountFromRate({width:2950,height:2350,qty:2,saleUnit:'sqft'},1043.5),155734.03);
 assert.equal(ctx.lineProductAmountFromRate({width:2085,height:1735,qty:3,saleUnit:'sqft'},654.6),76466.44);
 console.log('PASS: B003 casement resize, independent gate add + duplicate/change/timeout guards, sqm and PDF amount parity');
})().catch(e=>{console.error(e);process.exitCode=1});
