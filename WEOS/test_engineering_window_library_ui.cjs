const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const html=fs.readFileSync(path.join(__dirname,'website/index.html'),'utf8');
const presets=require('./website/engineering-window-presets.js');
const nodes={};
const el=()=>({value:'',textContent:'',options:[],style:{},dataset:{},children:[],get childElementCount(){return this.children.length},append(...c){this.children.push(...c)}});
const $=id=>nodes[id]??=el();
$('lineColour').options=['matt_black','wood_oak','black_texture'].map(value=>({value,textContent:value}));
$('lineGlass').options=presets.filter(p=>p.entry).map(p=>({value:p.entry.glass}));
const effects=[],state={selectedLine:42};
let world='window',applied,cleared=0;
const ctx={$,document:{createElement:el},window:{WEOS_ENGINEERING_WINDOW_PRESETS:presets,confirm:()=>true},
 designerWorld:()=>world,cartProductChoices:()=>presets.filter(p=>p.entry).map(p=>({id:p.entry.product})),
 quoteWorkTypeAllows:()=>true,state,resetDraftPlacementAfterAdd:()=>effects.push('reset'),setDrawingFinish:v=>effects.push(v),
 renderCartProductOptions:()=>effects.push('product'),cartProductFamily:()=>'window',applyProductWorld:()=>effects.push('world'),
 loadCartGlassOptions:async()=>{},applySeriesDesignToForm:(entry,opts)=>{applied=entry;assert.equal(opts.keepDims,false)},
 clearDraftSellingPrice:()=>cleared++,renderPartChips:()=>{},syncAddButton:()=>{},forceCanvasRebuild:()=>{},scheduleLivePrice:()=>{}};
vm.runInNewContext(html.slice(html.indexOf('function syncEngineeringWindowLibrary()'),html.indexOf('function syncSlidingWindowGallery()')),ctx);
(async()=>{
 ctx.syncEngineeringWindowLibrary();
 assert.equal($('engineeringWindowCards').childElementCount,7);
 const cards=$('engineeringWindowCards').children;
 await cards[1].onclick();
 assert.equal(applied.casementLayout.bands[0].panels[1].subdivision.firstRatio,1075/1575);
 assert.equal(state.selectedLine,null);assert.equal($('lineQty').value,'1');assert.equal(cleared,1);
 await cards[3].onclick();
 assert.equal(applied.partitions[0].connector.depthMm,50);
 const prev=applied;
 await cards[4].onclick();assert.notEqual(applied,prev);assert.equal(applied.colour,undefined);assert.equal(effects.at(-1),false);
 const current=applied;await cards[5].onclick();assert.match($('engineeringWindowStatus').textContent,/HOLD/);assert.equal(applied,current);
 world='gate';ctx.syncEngineeringWindowLibrary();assert.equal($('engineeringWindowLibrary').hidden,true);
 console.log('PASS engineering library: 7 cards, native draft inputs, no saved-line replacement, exact finish / unsupported HOLD');
})().catch(e=>{console.error(e);process.exitCode=1});
