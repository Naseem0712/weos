const fs = require('node:fs');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const path = require('node:path');
const app = fs.readFileSync(path.join(__dirname,'website/index.html'),'utf8');
const cut = (a,b) => app.slice(app.indexOf(a),app.indexOf(b,app.indexOf(a)));
const fields = {
  cartCopyDesignDialog:{_scope:{projectId:'PRJ-1',session:'work-1',lineId:'saved-1'},close(){}},
  cartCopyW:{value:1300}, cartCopyH:{value:1200}, cartCopyLoc:{value:'Bedroom 2'},
};
const state = {projectId:'PRJ-1', products:[],lines:[
  {lineId:'saved-1',serialIndex:4,product:'S35',system:'sliding',width:1300,height:1200,qty:2,glass:'6mm toughened',locationName:'Bedroom 1',quoteMarkupPct:26,sellingRate:1200,options:{hardware:{wheel:'steel'}}},
  {lineId:'saved-2',serialIndex:7,product:'C50',system:'casement',width:900,height:1200,qty:1},
]};
const scope = {
  assert,state,fields,structuredClone,$:id=>fields[id],toast(){},savedSessionToken:()=> 'work-1',
  renderCart(){},scheduleSave(){},invalidatePdfCache(){},productWorldOf:()=> 'window',linePreviewIsValid:ln=>!!ln.preview?.svg,
  isLineCancelled:ln=>!!ln.cancelled,designSerialLabel:(i,ln)=>'W'+((ln.serialIndex??i)+1),
  stampSerialSlot:(ln,index)=>{ln.serial='W'+(index+1);ln.serialIndex=index;},ensureLineId:ln=>(ln.lineId ||= 'copy-1',ln),
  cartLineProductLabel:ln=>ln.product,lineAreaSqft:()=>33.58,lineLiveAmount:()=>36800,lineProductAmount:()=>36800,
  money:v=>'₹ '+v,formatRateInput:String,esc:s=>String(s??'').replace(/[&<>"']/g,c=>({'<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;','&':'&amp;'}[c])),
};
vm.createContext(scope);
vm.runInContext(cut('function quoteCanvasLocked()', 'function renderCart()'),scope);
(async()=>{
 assert.equal(vm.runInContext("quoteCanvasImgHtml(state.lines[0],undefined)",scope),"");
 const src = state.lines[0];
 src.preview = {svg:'<svg viewBox="0 0 100 100"><rect width="50" height="50"/></svg>'};
 const html = vm.runInContext('quoteCanvasCardHtml(state.lines[0],0,false)',scope);
 for (const wanted of ['6mm toughened','1300 × 1200','26%','Bedroom 1','data:image/svg+xml','Duplicate']) assert.ok(html.includes(wanted),wanted);
 await vm.runInContext('submitCanvasCopy({preventDefault(){}})',scope);
 const dup = state.lines[1];
 assert.equal(state.lines.length,3); assert.equal(dup.serial,'W9');
 assert.equal(dup.locationName,'Bedroom 2'); assert.equal(src.locationName,'Bedroom 1');
 assert.equal(dup.quoteMarkupPct,26); assert.equal(dup.sellingRate,1200);
 assert.notEqual(dup.options.hardware,src.options.hardware);
 state.quoteCanvasStatus={id:'PRJ-1',status:'approved'};
 const locked = vm.runInContext('quoteCanvasCardHtml(state.lines[0],0,true)',scope);
 assert.match(locked,/data-dup="0" disabled/);
 await vm.runInContext('submitCanvasCopy({preventDefault(){}})',scope);
 assert.equal(state.lines.length,3);
 // Resizing starts a new copy in the existing editor and does not modify the quote.
 Object.assign(scope,{
    setCartLinesOpen(){},setCartInspectorCollapsed(){},beginLineEdit(i){state.editingLineId=state.lines[i].lineId;},
    restoreCartLineOntoCanvas:async()=>{},editingTargetIndex:()=>0,syncAddButton(){},refreshPreview(){},scheduleLivePrice(){},
 });
 Object.assign(fields,{
    lineW:{focus(){}},lineH:{},lineLocation:{},lineProfitPct:{},lineSellRate:{value:1200},
 });
 state.quoteCanvasStatus=null; fields.cartCopyW.value=1550; fields.cartCopyH.value=1450;
 await vm.runInContext('submitCanvasCopy({preventDefault(){}})',scope);
 assert.equal(state.lines.length,3); assert.equal(src.width,1300);
 assert.equal(fields.lineW.value,1550);assert.equal(fields.lineH.value,1450);
 assert.equal(fields.lineProfitPct.value,26);assert.equal(fields.lineSellRate.value,'');
 assert.equal(state.editingLineId,null);assert.equal(state.quoteCanvasCopyAnchor.lineId,'saved-1');
 assert.ok(app.includes('cartContextTitle')&&app.includes('cartContextArchitect'));
 console.log('Quote Canvas: real drawing cards, priced metadata, independent duplicates, resize recost workflow, approved lock and customer popup.');
})().catch(e=>{console.error(e);process.exitCode=1;});
