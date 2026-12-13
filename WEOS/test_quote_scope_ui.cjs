'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const src = fs.readFileSync(__dirname + '/website/index.html','utf8');
const ui = src.slice(src.indexOf('let decisionRound = 0;'), src.indexOf('async function openProject('));
const els = {};
const $ = id => els[id] ||= {open:false, value:'', validity:{valid:true}, style:{}, dataset:{}, addEventListener(){}, querySelector(){return null;}, removeAttribute(){}, setAttribute(){}, focus(){}, showModal(){this.open=true;}, close(){this.open=false;}};
const state = {projectId:'A',loadedQuoteVersion:'current',companyGst:'demo'};
let calls = [];
const waits = {};
const env = vm.createContext({$,state,setTimeout,clearTimeout, api:(path,opts) => {
  calls.push([path,opts]);
  if (!opts) return new Promise(resolve => { waits[path.split('/')[3]] = resolve; });
  return Promise.resolve({});
}, money:x => 'Rs '+x, confirm:()=>true, toast:()=>{}});
vm.runInContext(ui, env);
const account = id => ({approved:false, terms:{}, quote:{projectId:id,quotationId:'Q-'+id,
  customer:'Owner '+id, updatedAt:'r2', totalGrand:id==='A'?300:1450, totalGst:50}});
(async() => {
  const a = env.openQuoteDecision('A');
  state.projectId = 'B';
  const b = env.openQuoteDecision('B');
  waits.B(account('B')); await b;
  waits.A(account('A')); await a;
  assert.match($('quoteDecisionIdentity').textContent,/Owner B.*Q-B/);
  assert.equal($('quoteDecisionTotal').value,1450);
  $('quoteDecisionTotal').value = '1400';
  await $('quoteDecisionApprove').onclick();
  const [path, opts] = calls.at(-1);
  assert.equal(path,'/api/projects/B/approve');
  assert.equal(opts.body.expectedCustomer,'Owner B');
  assert.equal(opts.body.expectedQuoteId,'Q-B');
  assert.equal(opts.body.orderTerms.approvedAmount,1400);
  assert.match($('quoteDecisionStatus').textContent,/approved for Rs 1400/);
  assert.ok(!src.includes('Mark quote approved'));
  assert.match(src,/const acc = await api[^;]+;\s+if \(!customerViewCurrent\(scope\)\) return;/);
  console.log('PASS: delayed customer quote cannot overwrite the active amount or approval target.');
})().catch(e => {console.error(e); process.exitCode = 1;});
