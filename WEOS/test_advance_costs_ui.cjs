(() => {
  const fs = require('node:fs');
  const assert = require('node:assert/strict');
  const vm = require('node:vm');
  const html = fs.readFileSync(__dirname + '/website/index.html','utf8');
  const body = html.slice(html.indexOf("function labourPriceDescription("),html.indexOf("function installLabourAccounts()")) + html.slice(html.indexOf('function installAdvanceCosts('),html.indexOf('const refreshCustomerAdvanceCosts ='));
  const element = (id = '') => ({
    id, value:'', style:{}, dataset:{}, children:[], handlers:{}, classList:{toggle(){}},
    get childElementCount() { return this.children.length; },
    addEventListener(k,cb) { this.handlers[k]=cb; }, scrollIntoView(){}, focus(){},
    replaceChildren(){ this.children=[]; this.innerHTML=''; this.textContent=''; },
    querySelectorAll(){ return []; }
  });
  const els = new Map(), inputs = new Map();
  const $ = id => {
    if (!els.has(id)) els.set(id,element(id));
    return els.get(id);
  };
  const input = n => {
    if (!inputs.has(n)) inputs.set(n,element(n));
    return inputs.get(n);
  };
  const form = $('cpCostForm'), panel = $('cpCostAdvance');
  form.elements = {namedItem:input};
  form.reset = () => {
    for (const el of inputs.values()) el.value = '';
    input('kind').value='expense';
    input('category').value='glass';
  };
  panel.open = true;
  const tScope = {gst:'fixture'}, a = {scope:tScope,pid:'A',qid:'old',version:1}, b = {scope:tScope,pid:'B',qid:'new',version:1};
  let target = a;
  const queued = [], written = [];
  let count = 0, saveAction = 'accept';
  const data = (t, entries = []) => ({projectId:t.pid,quoteId:t.qid,currency:'INR',approved:true,baseRevenue:185000,expenses:100,profit:184900,margin:99.942,entries,workers:[]});
  const api = (path,opts) => {
    if (!opts) return new Promise(resolve => queued.push({path,resolve}));
    written.push({path,body:opts.body});
    if (saveAction === 'network') return Promise.reject(new Error('timeout'));
    return Promise.resolve(data(target));
  };
  const context = vm.createContext({
    $, state:{view:'customers',customerView:tScope},
    selectedCustomerLedgerQuote:()=>target, customerViewCurrent:s=>s===tScope,
    api,money:(x,c)=>`${c||'INR'} ${x}`, esc:x=>String(x??'').replace(/</g,'&lt;'),
    crypto:{randomUUID:()=>`test-${++count}`},
  });
  vm.runInContext(body+';this.refresh=installAdvanceCosts();',context);
  (async () => {
    const loadA = context.refresh();
    target=b;
    const loadB = context.refresh();
    assert.deepEqual(queued.map(q=>q.path), ['/api/projects/A/advance-costs?quoteId=old','/api/projects/B/advance-costs?quoteId=new']);
    queued[1].resolve(data(b));
    await loadB;
    queued[0].resolve(data(a,[{kind:'expense',name:'Do not display A',amount:1}]));
    await loadA;
    assert.match($('cpCostStatus').textContent,/Quote new/);
    assert.doesNotMatch($('cpCostEntries').innerHTML,/Do not display A/);
    input('name').value='Toughened glass';
    input('amount').value='850.50';
    saveAction='network';
    await form.onsubmit({preventDefault(){}});
    assert.match($('cpCostStatus').textContent,/Retry same save/);
    input('amount').value='999'; // UI is disabled; uncertain retry still reuses prior body.
    saveAction='accept';
    await form.onsubmit({preventDefault(){}});
    assert.equal(written.length,2);
    assert.equal(written[0].body,written[1].body);
    assert.equal(written[1].body.amount,'850.50');
    assert.equal(written[1].body.quoteId,'new');
    assert.match($('cpCostStatus').textContent,/saved against new/);
    target=null;
    await context.refresh();
    await form.onsubmit({preventDefault(){}});
    assert.equal(written.length,2);
    assert.equal($('cpCostSubmit').disabled,true);
    console.log('PASS: stale quote response ignored, no unselected writes, stable retry payload.');
  })().catch(e=>{console.error(e);process.exitCode=1;});
})();
