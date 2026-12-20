const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const html = fs.readFileSync(__dirname+'/website/index.html','utf8');
const from = html.indexOf('function isQuoteApprovedStatus(');
const to = html.indexOf('function renderQuotePackBlock(',from);
const normalizeAt = html.indexOf('function ledgerNormQid(');
const normalizeEnd = html.indexOf('function ledgerProjectsGrouped(',normalizeAt);
const context = vm.createContext({});
vm.runInContext(html.slice(normalizeAt,normalizeEnd)+html.slice(from,to),context);
const ledger = {projects:[
  {projectId:'old', quotationId:'Q-old', status:'approved', grandTotal:227846.70, approvedAmount:185000, totalGrand:185000},
  {projectId:'new', quotationId:'Q-new', status:'draft', totalGrand:233397.21},
],advances:[
  {projectId:'old', recordedQuoteId:'Q-old', amount:60000},
  {projectId:'old', recordedQuoteId:'Q-old', amount:-5000},
  {projectId:'new', recordedQuoteId:'Q-new', amount:20000},
  {projectId:'old', recordedQuoteId:null, quoteId:'Q-old', amount:1200},
  {projectId:'new', recordedQuoteId:'Q-old', amount:3000}
]};
const calculate = doc => JSON.parse(JSON.stringify(context.approvedCustomerQuoteAccounts(doc)));
let group = calculate(ledger);
assert.deepEqual(group, {rows:[{projectId:'old', approved:185000,total:185000,paid:55000,balance:130000}], total:185000,paid:55000,balance:130000,review:false});
Object.assign(ledger.projects[1],{status:'approved', approvedAmount:230000,totalGrand:232000});
group = calculate(ledger);
assert.deepEqual(group.rows[1],{projectId:'new',approved:230000,total:232000,paid:20000,balance:212000});
assert.equal(group.balance,342000);
ledger.projects[1].legacyBalanceReview = true;
assert.equal(calculate(ledger).review,true);
assert.equal(context.quoteCanBeDecided('approved'),false);
assert.equal(context.quoteCanBeDecided('draft'),true);
assert.equal(context.quoteCanBeDecided('cancelled'),false);
assert.match(html, /quoteCanBeDecided\(st\)\?\`<button class="btn ghost sm" data-decision-q/);
assert.match(html, /reject.hidden = !!account.approved \|\| !quoteCanBeDecided\(q.status\)/);
console.log('PASS: approved amount, net advances, independent quotes, draft exclusion, and final-status controls.');
