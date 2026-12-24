const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname,'website/index.html'),'utf8');
function block(start,end) {
  const a=source.indexOf(start), b=source.indexOf(end,a+start.length);
  assert.ok(a>=0 && b>a, start);
  return source.slice(a,b);
}
const nodes = {lineFixShutters:{value:'', focus(){this.focused=true;}}, lineSeries:{value:'25mm_prestige'}};
const state={draftCasementPanels:Array.from({length:8},(_,index)=>({index,role:[0,1,2,3,4,7].includes(index)?'fix':'openable'}))};
const notices=[]; let consent=false; let ask=0;
let product={id:'25mm_prestige'};
const effects=[];
const ctx={state,$:id=>nodes[id],selectedProductMeta:()=>product,toast:s=>notices.push(s),
  renderPartChips:()=>effects.push('parts'), ensureGridUI:()=>effects.push('grid'), ensureCasementPanels:()=>effects.push('casement'),
  updateHandleLevelLabel:()=>effects.push('handleLevel'),renderSlidingHandleList:()=>effects.push('handles'),
  syncCurvedTopUi:()=>effects.push('curve'), applyPanelFillToForm:()=>effects.push('fill'),
  window:{confirm:s=>{ask++;return consent;}}};
vm.createContext(ctx);
vm.runInContext(block('function clearSlidingFixedDraft()', 'function applyProductWorld(opts)'),ctx);
// W02 fixed lites do not modify the sliding input; legacy casement roles are preserved.
assert.equal(ctx.draftFixedShutters('casement','window'),'1,2,3,4,5,8');
assert.equal(nodes.lineFixShutters.value,'');
assert.equal(ctx.draftFixedShutters('sliding','window'),null);
assert.doesNotMatch(block('function ensureCasementLayoutSkeleton()', 'function applyProductWorld(opts)').split('function clearSlidingFixedDraft')[0], /lineFixShutters'\)\) \$\('lineFixShutters'\)\.value = fixIdx/);
assert.match(block('function applyProductWorld(opts)', 'function applyProductSystem(opts)'),/sysEl\.value = sys;[\s\S]*?resetWindowGeometryDraft\(\{system:sys\}\)/);
assert.match(block('function resetDraftPlacementAfterAdd()', 'function ',),/clearSlidingFixedDraft\(\)/);
assert.match(block('function currentLineDraft(', 'function clearDraftSellingPrice('),/fixShutters: draftFixedShutters\(sys, dw\)/);
assert.match(block('function syncDraftFromLine(', 'function currentLineDraft('),/lnSys === 'sliding' \? \(ln\.fixShutters \?\? ln\.options\?\.fixShutters\)/);
const line=(fixed)=>({system:'sliding',glassShutters:2,fixShutters:fixed});
for(const raw of ['',null,'1','2','1;2','1,2']) assert.equal(ctx.validateSlidingFixedDraft(line(raw)).valid,true,String(raw));
for(const raw of ['0','3','1,2,3,4,5,8','1.5','bad','1,']) assert.equal(ctx.validateSlidingFixedDraft(line(raw)).valid,false,raw);
assert.equal(ctx.confirmSlidingFixedDraft(line('3')),false);
assert.equal(nodes.lineFixShutters.focused,true);
assert.equal(ask,0);
assert.equal(ctx.confirmSlidingFixedDraft(line('1')),true);
const c=line('1,2');
assert.equal(ctx.confirmSlidingFixedDraft(c),false);
assert.equal(c.allFixedShuttersConfirmed,undefined);
consent=true;
assert.equal(ctx.confirmSlidingFixedDraft(c),true);
assert.equal(c.allFixedShuttersConfirmed,true);
assert.equal(ask,2);
nodes.lineFixShutters.value='1';
assert.equal(ctx.draftFixedShutters('sliding','window'),'1'); // existing explicitly stored value remains
assert.equal(ctx.draftFixedShutters('sliding','gate'),null);
ctx.clearSlidingFixedDraft();
assert.equal(ctx.draftFixedShutters('sliding','window'),null);
assert.equal(ctx.draftFixedShutters('casement','window'),'1,2,3,4,5,8');
Object.assign(state,{draftPartitions:[{side:'left',sizeMm:500}],draftHandleOverrides:{0:{x:.2}},
  draftSlidingHandles:{0:'left'},draftCasementLayout:{bands:[{panels:[{role:'fix'}]}]},
  selectedCasementBand:2,selectedCasementPanel:3,draftGrid:{cols:[500,800],rows:[400,500],cells:[{role:'door'}]}});
Object.assign(nodes,{lineSystem:{value:'sliding'},lineGlassShutters:{value:'4'},lineHandleLevel:{value:'75'},
  lineW:{value:'1875'},lineH:{value:'1465'},lineColour:{value:'white'},lineGlass:{value:'5mm_clear_toughened'},
  lineFillType:{value:'louvers'},lineLouverProfiles:{},lineCurvedTop:{checked:true},lineCurveRise:{value:'400'}});
nodes.lineFixShutters.value='1,2';
ctx.resetWindowGeometryDraft({resetFill:true});
assert.equal(ctx.draftFixedShutters('sliding','window'),null);
assert.equal(JSON.stringify(state.draftPartitions),'[]');
assert.equal(JSON.stringify(state.draftHandleOverrides),'{}');
assert.equal(JSON.stringify(state.draftSlidingHandles),'{}');
assert.equal(state.draftCasementLayout,null);
assert.equal(JSON.stringify(state.draftCasementPanels),'[]');
assert.equal(JSON.stringify(state.draftGrid),'{"cols":[1,1],"rows":[1],"cells":[]}');
assert.equal(state.selectedCasementBand,0); assert.equal(state.selectedCasementPanel,null);
assert.equal(nodes.lineGlassShutters.value,'2'); assert.equal(nodes.lineHandleLevel.value,'50');
assert.equal(nodes.lineCurvedTop.checked,false); assert.equal(nodes.lineCurveRise.value,'200');
assert.equal(nodes.lineW.value,'1875'); assert.equal(nodes.lineH.value,'1465');
assert.equal(nodes.lineColour.value,'white'); assert.equal(nodes.lineGlass.value,'5mm_clear_toughened');
assert.ok(effects.includes('fill'));
assert.match(block("if ($('btnCanvasNewDesign'))", "if ($('btnCanvasCustomer'))"), /resetDraftPlacementAfterAdd\(\)/);
assert.match(block('function resetDraftPlacementAfterAdd()', 'function currentQuoteCopy()'), /resetWindowGeometryDraft/);
assert.match(block("if (id === 'lineProduct')", "if (id === 'lineFrameMaterial')"), /resetWindowGeometryDraft[\s\S]*?clearSeriesDesignSelection/);
assert.match(block("$('lineProductFamily')?.addEventListener('change'", '// Selling rate behaves'), /dispatchEvent\(new Event\('change'\)\)/);
assert.match(block('function addDraftLineToCart(', "$('btnSaveRate').onclick"),/if \(!confirmSlidingFixedDraft\(draft\)\) return;[\s\S]*?placeCartLine\(/);
console.log('PASS fixed-shutter draft isolation, invalid indices rejection, explicit all-fixed confirmation, and saved-line restoration path.');
