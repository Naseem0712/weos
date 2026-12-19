const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const code = fs.readFileSync(__dirname + '/website/index.html', 'utf8');
const nodes = new Map();
function $(id) {
  if (!nodes.has(id)) nodes.set(id, {
    dataset:{}, textContent:'', disabled:false, attrs:{},
    querySelector:()=>null, setAttribute(k,v){this.attrs[k]=v;},
    removeAttribute(k){delete this.attrs[k];},
  });
  return nodes.get(id);
}
const state = {lines:[]};
let token = 'A', payload = {name:'Quote', lines:[{width:1085, qty:1}]}, locked = false;
const context = vm.createContext({
  $, state, quoteCanvasLocked:()=>locked, savedSessionToken:()=>token,
  quoteSavePayload:()=>payload, packageQuotesPayload:()=>[],
});
vm.runInContext(code.slice(code.indexOf('function cartContextDraftKey('),code.indexOf('async function applyCartProjectPick(')),context);
vm.runInContext(code.slice(code.indexOf('function confirmedQuoteSaveForExport('),code.indexOf('async function saveProject(')),context);
function check(phase, enabled) {
  context.syncQuoteSaveControls();
  for (const id of ['btnSaveQuote','btnAutosave','btnCanvasSave','btnPdfSaveQuote']) {
    assert.equal($(id).dataset.quoteSaveState,phase,id);
    assert.equal($(id).disabled,!enabled,id);
  }
}
check('empty',false);
state.lines = payload.lines;
check('new',true);
state._saving=true;
check('saving',false);
assert.equal($('pdfUnitContinue').disabled,true);
state._saving=false;
state.projectId='Q';
check('changed',true);
state._cartContextBaseline={projectId:'Q',session:token,updatedAt:'rev',payload:context.cartContextDraftKey()};
check('saved',false);
payload={lines:[{qty:1,preview:{svg:'redrawn'},width:1085,changeFlag:'new'}],name:'Quote'};
check('saved',false);
const baseline=state._cartContextBaseline;
baseline.payloadKey=context.quoteDraftDigest(baseline.payload);
delete baseline.payload;
check('saved',false);
payload={...payload,quoteCharges:{transport:{mode:'flat',amount:500}}};
check('changed',true);
payload={name:'Quote',lines:[{width:1085,qty:1}]};
check('saved',false);
assert.equal($('btnPdfSaveQuote').hidden,true);
assert.equal($('pdfIncludeQuoteQr').disabled,false);
$('pdfIncludeQuoteQr').checked=false;
check('saved',false); // print preference never dirties a quote
assert.equal($('pdfIncludeQuoteQr').checked,false);
payload={...payload,cartQuoteGroups:['Main','Budget'],activeQuoteGroup:'Main'};
const legacy=JSON.stringify({activeQuoteGroup:'Main',cartQuoteGroups:['Main','Budget'],lines:[{qty:1,width:1085}],name:'Quote'});
baseline.payloadKey=context.quoteDraftDigest(legacy);
check('saved',false);
payload.activeQuoteGroup='Budget'; // selecting another saved design doesn't change the quote
check('saved',false);
payload={...payload,terms:'new terms'};
check('changed',true);
assert.equal($('btnPdfSaveQuote').hidden,false);
assert.equal($('pdfIncludeQuoteQr').disabled,true);
state.loadedQuoteVersion='older';
check('locked',false);
state.loadedQuoteVersion='current';
locked = true;
check('locked',false);
console.log('Save buttons agree for new, changed, saved, restored, legacy baseline, busy and locked quotes.');
