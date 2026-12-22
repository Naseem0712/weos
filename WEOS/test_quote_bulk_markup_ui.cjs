const assert=require('node:assert/strict'), fs=require('node:fs'), vm=require('node:vm');
const html=fs.readFileSync(__dirname+'/website/index.html','utf8');
const snippet=html.slice(html.indexOf('// Quote-level pricing is one read-only'),html.indexOf('function quoteCanvasNextSerial()'));
(async()=>{
  let saved=0, renders=0, request, response, delay, controls=0;
  const elements={quoteBulkMarkup:{value:'65'},quoteBulkMarkupStatus:{dataset:{}},quoteBulkMarkupControl:{},'view-cart':{classList:{contains:()=>true}},btnCanvasExport:{}};
  const state={view:'cart',lines:[{lineId:'a',width:100,height:100,qty:2,sellingRate:5},{lineId:'b',width:100,height:200,qty:1,sellingRate:3},{lineId:'c',cancelled:true,width:10,sellingRate:6}],selectedLine:-1};
  const base=structuredClone(state.lines), cost=new WeakMap();
  const ctx=vm.createContext({state,structuredClone,AbortController,document:{activeElement:null},setTimeout:f=>(delay=f,1),clearTimeout:()=>{},$:id=>elements[id],syncQuoteSaveControls:()=>controls++,isCompanyLoggedIn:()=>true,quoteCanvasLocked:()=>false,isLineCancelled:l=>l.cancelled,savedCompanyGst:()=>'GST',savedSessionToken:()=>'SESSION',clearLinePriceStamp:()=>{},lineBillableQty:l=>l.qty*10,meshAddonDraftAmount:()=>null,roundRate1:r=>Math.round(r*10)/10,stampLineAmount:l=>l.sellingAmount=l.sellingRate*l.qty*10,lineProductAmount:l=>l.sellingAmount,vendorQuoteLineCost:cost,vendorCostSignature:l=>l.lineId,invalidatePdfCache:()=>{},renderCart:()=>renders++,scheduleSave:()=>saved++,api:(_,opts)=>(request=opts.body,new Promise(resolve=>response=resolve))});
  vm.runInContext(snippet,ctx);
  const run=code=>vm.runInContext(code,ctx);
  const plan={ok:true,markup:65,items:[{index:0,lineId:'a',kind:'base',cost:1000},{index:1,lineId:'b',kind:'base',cost:400}]};
  run('queueQuoteBulkMarkup()');
  assert.equal(state._quoteBulkMarkupPending,true);
  delay();
  assert.equal(request.markup,65);
  response(plan); await new Promise(setImmediate);
  assert.equal(state.lines[0].sellingRate,82.5);
  assert.equal(state.lines[1].sellingRate,66);
  assert.deepEqual(state.lines[2],base[2]);
  assert.equal(state.lines[0].qty,2);
  assert.equal(state.lines[1].height,200);
  assert.equal(state.lines[0].sellingAmount,1650);
  assert.equal(state.lines[1].sellingAmount,660);
  assert.equal(saved,1); assert.equal(renders,1);
  assert.equal(state._quoteBulkMarkupPending,false);
  assert.equal(cost.get(state.lines[0]).amount,1000);
  // A changed quote while the cost request is running must never be overwritten.
  elements.quoteBulkMarkup.value='70'; run('queueQuoteBulkMarkup()'); delay();
  state.lines[0].width=500;
  response({...plan,markup:70}); await new Promise(setImmediate);
  assert.equal(state.lines[0].width,500); assert.equal(saved,1);
  // Missing cost produces no partial update.
  run('queueQuoteBulkMarkup()');delay();response({ok:false,failures:[{label:'Item B',message:'Missing rate'}],items:[]});
  await new Promise(setImmediate);assert.equal(saved,1);assert.match(elements.quoteBulkMarkupStatus.textContent,/Missing rate/);
  // The control belongs to the quote canvas, and exposes the all-quote average.
  assert.ok(html.indexOf('id="quoteBulkMarkupControl"') > html.indexOf('id="cartLinesPanel"'));
  assert.ok(html.includes('id="cartStickyAverage"')); assert.ok(html.includes('whole.afterDiscount / whole.totalAreaSqft'));
  console.log('PASS: actual bulk controller, 65% cost-based rates, cancelled lines, stale quote, atomic failure, canvas placement');
})().catch(e=>{console.error(e);process.exit(1)});
