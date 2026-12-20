'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs'), vm = require('node:vm');
const src = fs.readFileSync(__dirname + '/website/index.html','utf8');
const js = src.slice(src.indexOf('let decisionRound = 0;'), src.indexOf('async function openProject('));
const els = new Map(), timers = new Map();
let tid=0, posted=[], res, rej;
const $ = id => {
  if (!els.has(id)) els.set(id, {
    open:false, value:'', validity:{valid:true}, style:{}, dataset:{}, attr:{},
    addEventListener(){}, querySelector(){return null;}, setAttribute(k,v){this.attr[k]=v;}, removeAttribute(k){delete this.attr[k];},
    focus(){this.focused=true;}, showModal(){this.open=true;}, close(){this.open=false;},
  });
  return els.get(id);
};
const terms = {approvedAmount: 227846.70, includedGst:34756.28};
let account = {approved:false, terms, quote:{
  projectId:'P', quotationId:'Q', customer:'Sample', updatedAt:'rev1', totalGrand:terms.approvedAmount, totalGst:terms.includedGst,
}};
const app = vm.createContext({$, state:{projectId:'P',loadedQuoteVersion:'current',companyGst:'example'},
  setTimeout:f=>{timers.set(++tid,f); return tid;}, clearTimeout:id=>timers.delete(id), money:x=>'₹'+x, confirm:()=>true, toast:()=>{},
  api: async(path,opts) => {
    if (!opts) return account;
    posted.push([path,opts]);
    return new Promise((yes,no)=>{res=yes;rej=no;});
  }
});
vm.runInContext(src.slice(src.indexOf('function isQuoteApprovedStatus('), src.indexOf('function approvedCustomerQuoteAccounts(')) + js,app);
const status=()=>$('quoteDecisionStatus').textContent;
(async()=>{
  await app.openQuoteDecision('P');
  const total=$('quoteDecisionTotal'), tax=$('quoteDecisionTax'), click=$('quoteDecisionApprove');
  total.value='185000'; total.oninput(); assert.equal(tax.value,'28220.34');
  tax.value=''; tax.oninput(); await click.onclick();
  assert.match(status(), /GST is blank/);
  assert.equal(tax.attr['aria-invalid'],'true'); assert.equal(tax.focused,true); assert.equal(posted.length,0);
  tax.value='28000'; tax.oninput();
  total.value='185001'; total.oninput(); assert.equal(tax.value,'28000');
  const first=click.onclick();
  assert.match(status(),/Approving quote/); assert.equal(click.disabled,true);
  [...timers.values()].forEach(f=>f());
  assert.match(status(),/connection or server may be slow/);
  await click.onclick(); assert.equal(posted.length,1);
  rej(Object.assign(new Error('timeout'),{name:'RequestTimeout'})); await first;
  assert.match(status(),/did not confirm/); assert.equal(click.disabled,true);
  await click.onclick(); assert.equal(posted.length,1);
  await $('quoteDecisionCheck').onclick();
  assert.match(status(),/No completed decision/);
  assert.equal(total.value,'185001'); assert.equal(tax.value,'28000'); assert.equal(click.disabled,false);
  const second=click.onclick(); const [path,opts]=posted.at(-1);
  assert.equal(path,'/api/projects/P/approve'); assert.equal(opts.body.expectedQuoteId,'Q');
  assert.equal(opts.body.expectedUpdatedAt,'rev1'); assert.equal(opts.body.orderTerms.includedGst,28000);
  res({status:'approved'}); await second;
  assert.match(status(),/approved for ₹185001/); assert.equal($('quoteDecisionClose').textContent,'Done');
  assert.equal($('quoteDecision').open,true);
  await app.openQuoteDecision('P');
  const taxMode=$('quoteDecisionTaxMode');
  taxMode.value='extra'; taxMode.onchange();
  total.value='185000';total.oninput();
  assert.equal(tax.value,'33300.00');
  assert.equal($('quoteDecisionPayable').textContent,'Final payable: ₹218300');
  taxMode.value='none'; taxMode.onchange();
  assert.equal(tax.value,'0');
  assert.equal($('quoteDecisionPayable').textContent,'Final payable: ₹185000');
  const third=click.onclick();
  assert.equal(posted.at(-1)[1].body.orderTerms.approvedAmount,185000);
  assert.equal(posted.at(-1)[1].body.orderTerms.includedGst,0);
  res({status:'approved'}); await third;
  assert.match(status(),/No GST applied/);
  account.customerProposal={id:'offer-demo',status:'pending',quoteId:'Q',quoteUpdatedAt:'rev1',amount:185000,note:'My proposed total.'};
  await app.openQuoteDecision('P');
  assert.match($('quoteProposalSummary').textContent,/Awaiting your decision/);
  $('quoteProposalReview').onclick();
  assert.equal(total.value,'185000.00');
  assert.equal(total.readOnly,true);
  assert.equal(tax.value,'28220.34');
  const accept=click.onclick();
  const [offerPath,offerOpts]=posted.at(-1);
  assert.equal(offerPath,'/api/projects/P/customer-proposal/offer-demo/decision');
  assert.equal(offerOpts.body.decision,'accepted');
  assert.equal(offerOpts.body.includedGst,28220.34);
  res({ok:true,customerProposal:{...account.customerProposal,status:'accepted'}}); await accept;
  assert.match(status(),/Proposal accepted. Order approved for ₹185000/);
  await app.openQuoteDecision('P');
  const decline=$('quoteProposalDecline').onclick();
  assert.equal(posted.at(-1)[1].body.decision,'rejected');
  assert.equal(posted.at(-1)[0],offerPath);
  res({ok:true,customerProposal:{...account.customerProposal,status:'rejected'}}); await decline;
  assert.match(status(),/original quote stays open/);
  assert.equal(click.disabled,false);
  console.log('PASS: accept exact proposed total with included GST, or decline without quote rejection.');
  console.log('PASS: revised GST, manual GST, field error, slow write, unknown outcome, refresh before retry and confirmation.');
})().catch(e=>{console.error(e);process.exitCode=1});
