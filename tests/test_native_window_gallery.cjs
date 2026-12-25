/* UI contract: opening/searching the library never computes, template load is
   explicit, source preserves existing saved quote, dimensions remain editable. */
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const source=fs.readFileSync('WEOS/website/window-design-gallery.js','utf8');
const html=fs.readFileSync('WEOS/website/index.html','utf8');
assert(html.includes('nativeWindowLibraryToggle')&&html.includes('/static/window-design-gallery.js?v=4'));
const els={};
class El{
 constructor(id=''){this.id=id;this.hidden=id==='nativeWindowLibraryPanel';this.children=[];this.listeners={};this.value='';this.options=[];this.scrollTop=0;this.isConnected=true;}
 setAttribute(k,v){this[k]=v;}
 append(el){this.children.push(el);}
 replaceChildren(...v){this.children=v;if(this.id==='nativeWindowLibrarySeries'||this.id==='lineProduct'||this.id==='lineSeries'){this.options=v;this.value=v[0]?.value||'';}}
 addEventListener(k,f){this.listeners[k]=f;}
 focus(){this.focused=true;}
 get selectedOptions(){return this.options.filter(o=>o.value===this.value);}
}
const ids=['nativeWindowLibraryToggle','nativeWindowLibraryPanel','nativeWindowLibrarySeries','nativeWindowLibrarySearch','nativeWindowLibraryStatus','nativeWindowLibraryCards','nativeWindowLibraryPager','nativeWindowLibraryPrev','nativeWindowLibraryNext','nativeWindowLibraryPage','lineProduct','lineSeries','lineW','lineH','lineQty','lineLocation','lineDesc','lineSellRate','lineGlass','lineColour'];
ids.forEach(id=>els[id]=new El(id));
function Option(text,value){return {textContent:text,value}}
els.lineGlass.value='6mm_toughened';els.lineColour.options=[new Option('Black','black')];els.lineColour.value='black';
const product={id:'c40',sectionSeries:'c40',displayName:'C40',family:'casement'}, sliding={id:'domal',sectionSeries:'domal',displayName:'Domal',family:'sliding'};
els.lineSeries.options=[new Option('C40','c40')];els.lineSeries.value='c40';els.lineProduct.value='c40';
const records=[{id:'CA01',family:'casement',name:'Stacked fixed and top-hung',width:1600,height:1600,series:['c40'],layout:{bands:[{heightMm:500,panels:[{widthMm:1600,role:'fix'}]},{heightMm:1100,panels:[{widthMm:800,role:'openable',handleSide:'left'},{widthMm:800,role:'top_hung'}]}]}},{id:'SL01',family:'sliding',name:'Locked left with external top',width:2200,height:1800,series:['domal'],config:{trackCount:2,glassShutters:2,meshShutters:0,opening:'side',openingExplicit:true,fixShutters:[1],partitions:[{side:'top',sizeMm:400,role:'fix',profileSeries:'c40'}]}}];
let draft=null,draws=0,prices=0,confirmed=0,breakLayout=false,reset=0;
const state={selectedLine:0,editingLineId:'historical',lines:[{width:123,description:'historical'}]};
const ctx={console,JSON,Number,Math,Set,Map,document:{getElementById:id=>els[id]||null,createElement:()=>new El()},Option,URL:{createObjectURL:()=>'',revokeObjectURL(){}},Blob:class{},fetch:async()=>({ok:true,json:async()=>records}),state,window:{confirm:()=>{confirmed++;return true}},
 selectedProductMeta:()=>els.lineProduct.value==='c40'?product:sliding,cartProductChoices:()=>[product,sliding],quoteWorkTypeAllows:()=>true,cartProductFamily:p=>p.family,systemForProduct:p=>p.family,
 renderCartProductOptions:(f,id)=>{els.lineProduct.value=id},renderCartSeriesOptions:s=>{els.lineSeries.options=[new Option(s,s)];els.lineSeries.value=s;},
 applyProductWorld(){},resetWindowGeometryDraft(){reset++;},syncDraftFromLine:d=>{draft=JSON.parse(JSON.stringify(d));if(breakLayout)draft.glassShutters=9;},
 clearLineEdit(){state.editingLineId=null;},resetIndependentItemOverrides(){},clearDraftSellingPrice(){},clearSeriesDesignSelection(){},loadCartGlassOptions:async()=>{},applySystemUiRules(){},currentLineDraft:()=>draft,
 forceCanvasRebuild:()=>draws++,scheduleLivePrice:()=>prices++,validateSlidingFixedDraft:()=>({valid:true,allFixed:false})};
vm.runInNewContext(source,ctx);
(async()=>{
 await els.nativeWindowLibraryToggle.listeners.click();
 assert.equal(draws,0);assert.equal(prices,0);assert.equal(els.nativeWindowLibraryCards.children.length,1);assert.deepEqual(els.nativeWindowLibrarySeries.options.map(o=>o.value),['','c40']);
 assert.equal(state.selectedLine,0);assert.equal(state.lines[0].description,'historical');
 await els.nativeWindowLibraryCards.children[0].listeners.click();
 assert.equal(confirmed,0);assert.equal(state.editingLineId,null);assert.equal(state.selectedLine,null);assert.equal(draws,1);assert.equal(prices,1);assert.equal(els.lineW.value,1600);assert.equal(draft.casementLayout.bands[1].panels[0].handleSide,'left');assert.equal(state.lines[0].width,123);
 els.lineProduct.value='domal';els.lineSeries.value='domal';ctx.window.syncNativeWindowDesignLibrary();
 await els.nativeWindowLibraryToggle.listeners.click();
 assert.deepEqual(els.nativeWindowLibrarySeries.options.map(o=>o.value),['','domal']);
 els.nativeWindowLibrarySeries.value='domal';els.nativeWindowLibrarySeries.listeners.change();
 assert.equal(els.nativeWindowLibraryCards.children.length,1);
 await els.nativeWindowLibraryCards.children[0].listeners.click();
 assert.equal(draws,2);assert.equal(draft.fixShutters[0],1);assert.equal(draft.partitions[0].sizeMm,400);assert.equal(els.lineH.value,1800);
 await els.nativeWindowLibraryToggle.listeners.click();breakLayout=true;
 await els.nativeWindowLibraryCards.children[0].listeners.click();
 assert.equal(draws,2);assert.equal(prices,2);assert(els.nativeWindowLibraryStatus.textContent.includes('did not reproduce'));
 assert.equal(state.lines[0].description,'historical');assert.equal(reset,3);
 console.log('PASS family-scoped gallery, no confirmation, cleared edit target and no historical quote mutation');
})().catch(e=>{console.error(e);process.exit(1)});
