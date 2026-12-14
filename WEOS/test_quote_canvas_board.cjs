const fs = require('node:fs');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const path = require('node:path');
const app = fs.readFileSync(path.join(__dirname,'website/index.html'),'utf8');
const cut = (a,b) => app.slice(app.indexOf(a),app.indexOf(b,app.indexOf(a)));
const fields = {
  cartCopyDesignDialog:{open:true,_scope:{projectId:'PRJ-1',session:'work-1',lineId:'saved-1'},close(){this.open=false;}},
  cartCopyConfirm:{}, cartCopyStatus:{}, cartCopyUnpriced:{id:'cartCopyUnpriced'}, 'view-cart':{classList:{contains:k=>k==='lines-open'}},
  cartCopyW:{value:1300}, cartCopyH:{value:1200}, cartCopyQty:{value:2}, cartCopyLoc:{value:'Bedroom 2'},
};
const state = {view:'cart',projectId:'PRJ-1', products:[],lines:[
  {lineId:'saved-1',serialIndex:4,product:'S35',system:'sliding',width:1300,height:1200,qty:2,glass:'6mm toughened',locationName:'Bedroom 1',quoteMarkupPct:26,sellingRate:1200,options:{hardware:{wheel:'steel'}}},
  {lineId:'saved-2',serialIndex:7,product:'C50',system:'casement',width:900,height:1200,qty:1},
]};
let newId=0;
const scope = {
  assert,state,fields,structuredClone,$:id=>fields[id],toast(){},savedSessionToken:()=> 'work-1',
  renderCart(){},scheduleSave(){},invalidatePdfCache(){},productWorldOf:()=> 'window',linePreviewIsValid:ln=>!!ln.preview?.svg,
  setButtonBusy(){},stampLineAmount(ln){ln.sellingAmount=ln.sellingRate*ln.qty;},
  isLineCancelled:ln=>!!ln.cancelled,designSerialLabel:(i,ln)=>'W'+((ln.serialIndex??i)+1),
  stampSerialSlot:(ln,index)=>{ln.serial='W'+(index+1);ln.serialIndex=index;},ensureLineId:ln=>(ln.lineId ||= 'copy-'+(++newId),ln),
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
 // Resize and price directly from Quote Canvas, without touching the editor.
 const requests=[];
 Object.assign(scope,{
    previewRequestForLine:line=>({width:line.width,height:line.height}),
    stampLinePreviewSvg:(line,svg)=>line.preview={svg},
    roundRate1:n=>Math.round(n*10)/10, lineBillableQty:ln=>ln.qty,
    blockedWindowPriceStatus:()=> 'Configuration blocked',
    readCanvasEndpoint:async(path,line)=>{
       requests.push({path,line});
       if (path==='/api/preview') return {svg:'<svg>new dimensions</svg>'};
       return {width:line.width,height:line.height,qty:line.qty,cost:{total:2400},
          designCost:{ok:true,costComplete:true},windowUnitWeight:{totalKg:45}};
    },
 });
 state.quoteCanvasStatus=null;
 fields.cartCopyDesignDialog.open=true;
 fields.cartCopyW.value=1550; fields.cartCopyH.value=1450;
 fields.cartCopyLoc.value='Bedroom 3';
 src.designCost={total:999}; src.windowUnitWeight={totalKg:25};
 await vm.runInContext('submitCanvasCopy({preventDefault(){}})',scope);
 const resized = state.lines[1];
 assert.equal(resized.width,1550); assert.equal(resized.height,1450);
 assert.equal(resized.locationName,'Bedroom 3'); assert.equal(resized.quoteMarkupPct,26);
 assert.equal(resized.sellingRate,1512); assert.equal(resized.windowUnitWeight.totalKg,45);
 assert.match(resized.preview.svg,/new dimensions/);
 assert.equal(src.sellingRate,1200); assert.equal(src.width,1300);
 assert.equal(requests[0].line.lookupSavedRate,false);
 assert.equal(requests[0].line.designCost,undefined);
 assert.equal(requests[0].line.quoteMarkupPct,undefined);
 assert.equal(requests.length,2);
 assert.ok(!fields.cartCopyDesignDialog.open);
 // No automatic markup is invented from a manually priced window.
 src.quoteMarkupPct='';
 fields.cartCopyDesignDialog.open=true;
 fields.cartCopyW.value=1650;
 await vm.runInContext('submitCanvasCopy({preventDefault(){}})',scope);
 assert.equal(state.lines[1].sellingRate,1200);
 assert.equal(state.lines[1].width,1650);
 assert.equal(state.lines[1].quoteMarkupPct,'');
 // Cost failure keeps the modal open and doesn't add an incorrectly priced item.
 const previousCount=state.lines.length;
 fields.cartCopyDesignDialog.open=true;
 scope.readCanvasEndpoint=async (path,line)=>({width:line.width,height:line.height,qty:line.qty,cost:{blockedFinalCost:true,total:0}});
 await vm.runInContext('submitCanvasCopy({preventDefault(){}})',scope);
 assert.equal(state.lines.length,previousCount);
 assert.equal(fields.cartCopyStatus.textContent,'Configuration blocked');
 assert.ok(fields.cartCopyDesignDialog.open);
 // Cancelled in-flight copies also must not mutate the quote later.
 let finish;
 scope.readCanvasEndpoint=async (path,line)=>path==='/api/preview'?{}:
   await new Promise(resolve=>finish=()=>resolve({width:line.width,height:line.height,qty:line.qty,cost:{total:2400}}));
 const pending=vm.runInContext('submitCanvasCopy({preventDefault(){}})',scope);
 fields.cartCopyDesignDialog.close();
 finish();
 await pending;
 assert.equal(state.lines.length,previousCount);
 // Regress the reported large sliding case: advisory cut checks do not block a valid estimate.
 const gulf=response=>({width:2900,height:3350,qty:2,cost:{total:120116.2},
    designCost:{ok:true,costComplete:false,costIssues:[response]}});
 src.product='35mm_gulf'; src.quoteMarkupPct=30;
 fields.cartCopyDesignDialog.open=true;
 fields.cartCopyW.value=2900;
 fields.cartCopyH.value=3350;
 scope.readCanvasEndpoint=async (path)=>path==='/api/preview'?{svg:'<svg>2900 × 3350</svg>'}:
    gulf('Confirm reinforced interlock dimensions and glass bite for S35 Gulf at 5 ft or taller.');
 await vm.runInContext('submitCanvasCopy({preventDefault(){}})',scope);
 assert.equal(state.lines[1].sellingRate,78075.5);
 assert.equal(state.lines[1].copyPricingReview.kind,'estimate');
 assert.match(vm.runInContext('quoteCanvasCardHtml(state.lines[1],1,false)',scope), /verify before fabrication/);
 // Genuinely missing reducer rate: preserve manual sale if present; never mark up a partial BOM.
 scope.readCanvasEndpoint=async (path)=>path==='/api/preview'?{svg:'<svg>2900 × 3350</svg>'}:
    gulf('Missing profile rate: Glass reducer');
 src.quoteMarkupPct='';
 fields.cartCopyDesignDialog.open=true;
 await vm.runInContext('submitCanvasCopy({preventDefault(){}})',scope);
 assert.equal(state.lines[1].sellingRate,1200);
 assert.equal(state.lines[1].copyPricingReview.kind,'manual');
 src.quoteMarkupPct=25;
 fields.cartCopyDesignDialog.open=true;
 const before=state.lines.length;
 await vm.runInContext('submitCanvasCopy({preventDefault(){}})',scope);
 assert.equal(state.lines.length,before);
 assert.equal(fields.cartCopyUnpriced.hidden,false);
 assert.match(fields.cartCopyStatus.textContent,/Missing profile rate: Glass reducer/);
 await vm.runInContext("submitCanvasCopy({preventDefault(){},submitter:fields.cartCopyUnpriced})",scope);
 assert.equal(state.lines.length,before+1);
 assert.equal(state.lines[1].sellingRate,null);
 assert.equal(state.lines[1].quoteMarkupPct,25);
 assert.equal(state.lines[1].copyPricingReview.kind,'unpriced');
 // Same dimensions, a newly chosen Qty: price request and line total use
 // that Qty, but the original weight/drawing remain independent.
 fields.cartCopyDesignDialog.open=true;
 fields.cartCopyW.value=src.width; fields.cartCopyH.value=src.height;
 fields.cartCopyQty.value=3; src.quoteMarkupPct=25;
 scope.readCanvasEndpoint=async(path,line)=>{
   assert.equal(path,'/api/quote/live'); // No second elevation for a qty-only copy.
   assert.equal(line.qty,3);
   return {width:line.width,height:line.height,qty:3,cost:{total:3000},
     designCost:{ok:true,costComplete:true},windowUnitWeight:{totalKg:22}};
 };
 await vm.runInContext('submitCanvasCopy({preventDefault(){}})',scope);
 assert.equal(state.lines[1].qty,3);
 assert.equal(state.lines[1].sellingRate,1250);
 assert.equal(state.lines[1].sellingAmount,3750);
 assert.equal(state.lines[1].windowUnitWeight.totalKg,22);
 assert.equal(src.qty,2);
 fields.cartCopyDesignDialog.open=true;
 fields.cartCopyQty.value=1.5;
 const validCount=state.lines.length;
 await vm.runInContext('submitCanvasCopy({preventDefault(){}})',scope);
 assert.equal(state.lines.length,validCount);
 assert.match(fields.cartCopyStatus.textContent,/whole quantity/);
 assert.ok(app.includes('cartContextTitle')&&app.includes('cartContextArchitect'));
 console.log('Quote Canvas: real drawing cards, priced metadata, independent duplicates, resize recost workflow, approved lock and customer popup.');
})().catch(e=>{console.error(e);process.exitCode=1;});
