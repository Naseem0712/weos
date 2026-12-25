const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const html=fs.readFileSync(path.join(__dirname,'website/index.html'),'utf8');
const presets=require('./website/engineering-window-presets.js');
const nodes={};
const el=()=>({value:'',textContent:'',options:[],style:{},dataset:{},children:[],get childElementCount(){return this.children.length},append(...c){this.children.push(...c)},replaceChildren(){this.children=[]},querySelectorAll(){return []},querySelector(){return {textContent:''}}});
const $=id=>nodes[id]??=el();
$('lineColour').options=['matt_black','wood_oak','black_texture'].map(value=>({value,textContent:value}));
$('lineGlass').options=presets.filter(p=>p.entry).map(p=>({value:p.entry.glass}));
const effects=[],state={selectedLine:42,editingLineId:'original'};
let world='window',family='casement',chosen='40mm_casement_standard',applied,cleared=0,confirmations=0;
const ctx={$,document:{createElement:el},window:{WEOS_ENGINEERING_WINDOW_PRESETS:presets,confirm:()=>{confirmations++;return false}},
 designerWorld:()=>world,selectedProductMeta:()=>({id:chosen,system:family}),systemForProduct:p=>p.system,cartProductChoices:()=>presets.filter(p=>p.entry).map(p=>({id:p.entry.product,system:p.entry.system})),
 quoteWorkTypeAllows:()=>true,state,resetDraftPlacementAfterAdd:()=>effects.push('reset'),setDrawingFinish:v=>effects.push(v),
 renderCartProductOptions:(f,id)=>{chosen=id;effects.push('product')},cartProductFamily:p=>p.system,clearLineEdit:()=>{state.editingLineId=null;},applyProductWorld:()=>effects.push('world'),
 loadCartGlassOptions:async()=>{},applySeriesDesignToForm:(entry,opts)=>{applied=entry;assert.equal(opts.keepDims,false)},
 clearDraftSellingPrice:()=>cleared++,renderPartChips:()=>{},syncAddButton:()=>{},forceCanvasRebuild:()=>{},scheduleLivePrice:()=>{}};
vm.runInNewContext(html.slice(html.indexOf('function windowLibraryFamily()'),html.indexOf('function syncSlidingWindowGallery()')),ctx);
(async()=>{
 ctx.syncEngineeringWindowLibrary();
 assert.equal($('engineeringWindowCards').childElementCount,3);
 const casement=$('engineeringWindowCards').children;
 assert.deepEqual(casement.map(x=>x.dataset.engineeringPreset),['W01','W02','W07']);
 await casement[1].onclick();
 assert.equal(applied.casementLayout.bands[0].panels[1].subdivision.firstRatio,1075/1575);
 assert.equal(state.selectedLine,null);assert.equal(state.editingLineId,null);assert.equal(confirmations,0);assert.equal($('lineQty').value,'1');assert.equal(cleared,1);
 family='sliding';chosen='27mm_domal';ctx.syncEngineeringWindowLibrary();
 const sliding=$('engineeringWindowCards').children;
 assert.deepEqual(sliding.map(x=>x.dataset.engineeringPreset),['W03','W04','W05','W06']);
 await sliding[1].onclick();assert.equal(applied.partitions[0].connector.depthMm,50);
 const prev=applied;await sliding[2].onclick();assert.notEqual(applied,prev);assert.equal(applied.colour,undefined);
 const current=applied;await sliding[3].onclick();assert.match($('engineeringWindowStatus').textContent,/HOLD/);assert.equal(applied,current);
 await casement[0].onclick();assert.equal(applied,current);assert.equal(confirmations,0);
 world='gate';ctx.syncEngineeringWindowLibrary();assert.equal($('engineeringWindowLibrary').hidden,true);
 console.log('PASS engineering library: 3 casement / 4 sliding, one-click draft, saved edit cleared, HOLD preserved');
})().catch(e=>{console.error(e);process.exitCode=1});
