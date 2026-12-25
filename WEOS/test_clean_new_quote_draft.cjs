const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const html=fs.readFileSync(path.join(__dirname,'website/index.html'),'utf8');
const block=(a,b)=>{const x=html.indexOf(a),y=html.indexOf(b,x+a.length);assert.ok(x>=0&&y>x,a);return html.slice(x,y);};
const fields=['lineLocation','lineDesc','lineHandleName','lineHwBrand','lineMeshName','lineMeshW','lineMeshH','lineMeshRate','gtNotes','shHandleName','shHiddenWheelName','shFoldHardwareName','shCloserName','shHardwareLockName'];
const nodes=Object.fromEntries(fields.map(x=>[x,{value:'HK09 prior customer'}]));
Object.assign(nodes,{lineProduct:{value:'25mm_prestige'},lineQty:{value:'9'},shQty:{value:'4'},lineW:{value:'9999',defaultValue:'2050'},lineH:{value:'8888',defaultValue:'1970'},
lineGlass:{value:'5mm_clear_toughened'},lineColour:{value:'white'},lineHandleFinish:{value:'black'},lineMesh:{checked:true},lineMeshShutters:{value:'1'},quoteSupplyOnly:{checked:true},quoteInstallRate:{value:'900',disabled:true},quoteLabourRate:{value:'300'},
lineDescChips:{replaceChildren(){this.cleared=true;}},shNewExtras:{replaceChildren(){this.cleared=true;}},shNewPanel:{querySelectorAll(){return [{value:'1111'}];}},
cpName:{value:'New customer'},cpPhone:{value:'123'},cpAddress:{value:'New address'},cpEmail:{value:'new@example.invalid'},cartName:{value:'Old'},projCustName:{value:'Old'},btnCpNewQuote:{},cpErr:{}});
const historic={description:'HK09 historic quote',handleName:'Old client handle',locationName:'W01'};
const rateDefaults={labourPerSft:120,installationPerSft:40};
const state={projectId:'OLD',lines:[historic],selectedLine:0,quoteServiceRates:rateDefaults,quoteServiceFieldsEdited:true,quoteServiceEffective:{},livePrice:{old:1},_lastUnitCost:900};
const events=[];const noop=()=>{};let resolve;
const ctx={state,setDrawingFinish:value=>{state._drawingFinishExplicit=value;},$:id=>nodes[id],designerWorld:()=> 'window',resetHandleDrawingForProduct:noop,
pendingWorkspacePrices:new Map([['session',{controller:{abort(){events.push('aborted');}}}]]),savedSessionToken:()=> 'session',_previewGen:1,clearTimeout,
clearSellingCostHints:noop,renderWindowUnitWeight:noop,clearSeriesDesignSelection:noop,clearSlidingFixedDraft:noop,resetWindowGeometryDraft:()=>events.push('geometry'),
maybeSeedStarterWindow:noop,DEFAULT_CART_QUOTE_GROUPS:['Main'],clearDraftSellingPrice:noop,syncPartEntryVisibility:noop,
applyNewQuoteWorkType:noop,syncProjectCustomer:noop,refreshSetupSummary:noop,renderCart:noop,setView:noop,ensureProject:async()=>{},scheduleLivePrice:noop,
withGstQuery:()=>({toString:()=>''}),api:()=>new Promise(r=>resolve=r),renderCopyChips:()=>events.push('chips')};
vm.createContext(ctx);
vm.runInContext(block('function resetIndependentItemOverrides(', 'function currentQuoteCopy()'),ctx);
vm.runInContext(block('function resetSetupFormForNew()', "$('btnNewFromDash').onclick"),ctx);
vm.runInContext(block("if ($('btnCpNewQuote'))", '// ── Material libraries'),ctx);
vm.runInContext(block('async function refreshQuoteCopySuggestions(opts)',"if ($('btnProjDescSuggest'))"),ctx);
(async()=>{
  const pending=ctx.refreshQuoteCopySuggestions(); // old product/quote request still running
  await nodes.btnCpNewQuote.onclick(); // actual customer UI handler
  resolve({descriptions:[{text:'Old HK09 description'}]});
  assert.equal(await pending,null); assert.equal(events.includes('chips'),false);
  for(const id of fields) assert.equal(nodes[id].value,'',id);
  assert.equal(nodes.cartName.value,'New customer — Quote');assert.equal(nodes.projCustName.value,'New customer');
  assert.equal(state.projectId,null);assert.equal(state.lines.length,0);assert.equal(state.selectedLine,null);
  assert.equal(nodes.lineQty.value,'1');assert.equal(nodes.shQty.value,'1');
  assert.equal(nodes.lineW.value,'2050');assert.equal(nodes.lineH.value,'1970');
  assert.equal(state._drawingFinishExplicit,false);assert.equal(nodes.lineColour.value,'white');assert.equal(nodes.lineGlass.value,'5mm_clear_toughened');
  assert.equal(nodes.lineHandleFinish.value,'auto');assert.equal(nodes.quoteSupplyOnly.checked,false);
  assert.equal(nodes.quoteInstallRate.disabled,false);assert.equal(state.quoteServiceRates,rateDefaults);
  assert.equal(state.livePrice,null);assert.equal(state._lastUnitCost,null);assert.ok(events.includes('aborted'));assert.ok(events.includes('geometry'));
  assert.equal(historic.description,'HK09 historic quote');assert.equal(historic.handleName,'Old client handle');assert.equal(historic.locationName,'W01');
  // Independent next item retains visible common dimensions/glass/colour only.
  nodes.lineW.value='1800';nodes.lineLocation.value='Room A';nodes.lineDesc.value='Customer statement';nodes.lineHandleName.value='Bespoke';
  ctx.resetDraftPlacementAfterAdd();
  assert.equal(nodes.lineW.value,'1800');assert.equal(nodes.lineDesc.value,'');assert.equal(nodes.lineLocation.value,'');assert.equal(nodes.lineHandleName.value,'');
  assert.doesNotMatch(html,/suggestLineDescription\(/);
  assert.match(block('function renderCopyChips(', 'async function refreshQuoteCopySuggestions'),/b\.onclick =[\s\S]*?el\.value = row\.text/);
  console.log('PASS genuine Customers→New quote: clean independent fields, neutral dimensions, preserved company rates and historical line; late old description ignored; next item labels reset.');
})().catch(e=>{console.error(e);process.exitCode=1;});
