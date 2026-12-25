const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const html=fs.readFileSync(path.join(__dirname,'website/index.html'),'utf8');
function block(a,b) {const x=html.indexOf(a),y=html.indexOf(b,x+a.length);assert.ok(x>=0&&y>x,a);return html.slice(x,y);}
const nodes={lineSystem:{value:'sliding'},lineFixShutters:{value:'1,2',focus(){}},lineGlassShutters:{value:'2'},
lineSeries:{value:'25mm_prestige'},lineProduct:{value:'25mm_prestige'},lineColour:{value:'white'},
lineGlass:{value:'5mm_clear_toughened'},lineSavedDesignName:{value:''},lineSavedDesign:{
value:'',options:[],set innerHTML(s){this.options=[...s.matchAll(/value="([^"]*)"/g)].map(m=>({value:m[1]}));}}};
let product={id:'25mm_prestige',system:'sliding'}, consent=false, loaded=[], writes=0;
const state={draftPartitions:[{side:'left',sizeMm:800}],draftSlidingHandles:{0:'left'},draftCasementPanels:[]};
const bucket='25mm_prestige|sliding|25mm_prestige',key=bucket+'::last',namedKey=bucket+'::customer preset';
const legacy={name:'last',product:'25mm_prestige',system:'sliding',sectionSeries:'25mm_prestige',fixShutters:'1,2',glassShutters:2,partitions:[{side:'left'}]};
const named={...legacy,name:'Customer preset',fixShutters:'1',explicitSave:true};
let persisted=JSON.stringify({[key]:legacy,[namedKey]:named});
const original=persisted;
const get=id=>nodes[id];
const noop=()=>{};
const ctx={state,$:get,selectedProductMeta:()=>product,systemForProduct:p=>p?.system,windowLibraryFamily:()=>product.system,cartProductChoices:()=>[product],clearLineEdit:()=>{state.editingLineId=null;},setDrawingFinish:noop,
savedCompanyGst:()=> 'synthetic-company',localStorage:{getItem:k=>persisted,setItem:(k,v)=>{assert.match(k,/synthetic-company$/);persisted=v;writes++;}},
currentLineDraft:()=>({product:product.id,productId:product.id,system:product.system,sectionSeries:nodes.lineSeries.value,
  glassShutters:+nodes.lineGlassShutters.value,fixShutters:nodes.lineFixShutters.value||null,partitions:state.draftPartitions,
  colour:nodes.lineColour.value,glass:nodes.lineGlass.value,mesh:false,handleOverrides:state.draftSlidingHandles}),
normalizeMeshTypeUi:v=>v,esc:x=>x,window:{confirm:()=>consent},toast:noop,renderPartChips:noop,ensureGridUI:noop,
ensureCasementPanels:noop,updateHandleLevelLabel:noop,renderSlidingHandleList:noop,syncCurvedTopUi:noop,
applyPanelFillToForm:noop,applyProductSystem:()=>{nodes.lineSystem.value=product.system;nodes.lineSeries.value=product.id;},
resetHandleDrawingForProduct:noop,loadTrackRailChoice:noop,loadCartGlassOptions:noop,loadCartColourOptions:noop,
deselectCartIfSeriesChanged:noop,invalidatePdfCache:noop,forceCanvasRebuild:noop,
fillLineTrackOptions:noop,applyProductWorld:noop,scheduleLivePrice:noop,
paletteRecord:()=>null,renderCartProductOptions:family=>{product=family==='casement'?{id:'40mm_casement_standard',system:'casement'}:{id:'25mm_prestige',system:'sliding'};nodes.lineProduct.value=product.id;},
Event:class {constructor(type){this.type=type;}}};
vm.createContext(ctx);
vm.runInContext(block("const WEOS_SERIES_DESIGNS_KEY", "function syncCurvedTopUi()"),ctx);
// Test native selection/storage and decision code; mock only layout renderer for explicit Load.
ctx.applySeriesDesignToForm=(entry)=>{loaded.push(entry);nodes.lineFixShutters.value=entry.fixShutters;};
vm.runInContext(block('function clearSlidingFixedDraft()', 'function applyProductWorld(opts)'),ctx);
const productHandler=block("    if (id === 'lineProduct') {\n      setDrawingFinish(false);", "    if (id === 'lineSeries') {");
vm.runInContext('function switchProduct(){const id="lineProduct";'+productHandler+'}',ctx);
nodes.lineProduct.dispatchEvent=()=>ctx.switchProduct();
nodes.lineProductFamily={addEventListener:(type,fn)=>{if(type==='change')ctx.familyChange=fn;}};
vm.runInContext(block("$('lineProductFamily')?.addEventListener('change'",'// Selling rate behaves'),ctx);
// Actual confirm cancellation; current draft stays until user changes product.
assert.equal(ctx.confirmSlidingFixedDraft(ctx.currentLineDraft()),false);
assert.equal(nodes.lineFixShutters.value,'1,2');
ctx.familyChange({target:{value:'casement'}});
ctx.familyChange({target:{value:'sliding'}});
assert.equal(nodes.lineFixShutters.value,'');
assert.equal(nodes.lineGlassShutters.value,'2');
assert.equal(JSON.stringify(state.draftPartitions),'[]');
assert.equal(JSON.stringify(state.draftSlidingHandles),'{}');
assert.equal(nodes.lineSavedDesign.value,'');
assert.equal(writes,0);assert.equal(persisted,original);assert.equal(loaded.length,0);
// Explicit dropdown choice is only a selection, no autoload.
nodes.lineSavedDesign.value=namedKey;
assert.equal(loaded.length,0);
assert.equal(ctx.loadSelectedSeriesDesign({keepDims:true}),true);
assert.equal(nodes.lineFixShutters.value,'1');
assert.equal(loaded.length,1);
assert.equal(writes,0);
// Implicit caller cannot persist despite loaded legacy/named entries.
assert.equal(ctx.saveCurrentSeriesDesign({silent:true,name:'last'}),null);
assert.equal(writes,0);
// Explicit Save only; invalid fixed indexes or declined all-FIX cannot create a preset.
nodes.lineSavedDesignName.value='New intentional preset';
nodes.lineFixShutters.value='3';assert.equal(ctx.saveCurrentSeriesDesign({explicit:true}),null);
nodes.lineFixShutters.value='1,2';assert.equal(ctx.saveCurrentSeriesDesign({explicit:true}),null);
assert.equal(writes,0);
consent=true;nodes.lineFixShutters.value='1';assert.ok(ctx.saveCurrentSeriesDesign({explicit:true}));
assert.equal(writes,1);
const final=JSON.parse(persisted);
assert.deepEqual(final[key],legacy);assert.deepEqual(final[namedKey],named);
assert.equal(final[bucket+'::new intentional preset'].fixShutters,'1');
assert.equal(final[bucket+'::new intentional preset'].explicitSave,true);
assert.equal(nodes.lineColour.value,'white');assert.equal(nodes.lineGlass.value,'5mm_clear_toughened');
// Prevent reintroducing any silent path: only explicit button calls Save or Load.
assert.doesNotMatch(html,/autosnapSeriesDesignForBucket|maybeAutoloadSeriesDesign/);
assert.doesNotMatch(block('function addDraftLineToCart(', "$('btnSaveRate').onclick"),/saveCurrentSeriesDesign/);
assert.doesNotMatch(html,/lineSavedDesign'\)\) \$\('lineSavedDesign'\)\.addEventListener\('change'/);
assert.match(html,/btnSaveSeriesDesign'\)\) \$\('btnSaveSeriesDesign'\)\.onclick = \(\) => saveCurrentSeriesDesign\(\{explicit:true\}\)/);
console.log('PASS: cancelled all-FIX draft → casement → sliding remains clean; legacy/named presets untouched; Load and Save explicit only; invalid/cancelled preset not stored.');
