'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const src = fs.readFileSync(__dirname + '/website/index.html', 'utf8');
const notices = src.slice(src.indexOf('const proposalNotificationsPath'), src.indexOf("$('proposalNoticeButton').onclick"));
let token = 'scope-A', calls = [], queue = [], decision;
const elements = new Map();
const element = () => ({ open:false, dataset:{}, textContent:'', children:[], setAttribute(k,v){this[k]=v;}, replaceChildren(){this.children=[];}, contains(){return false;} });
const $ = id => { if (!elements.has(id)) elements.set(id, element()); return elements.get(id); };
const ctx = vm.createContext({
  $, savedSessionToken:() => token, isCompanyLoggedIn:() => !!token, window:{}, navigator:{}, URLSearchParams,
  location:{search:''}, setTimeout:()=>0, clearTimeout(){}, document:{hidden:false,activeElement:null,createDocumentFragment:element},
  api:(path, opts)=>{calls.push({path,opts,token});return new Promise(resolve=>queue.push(resolve));},
  openQuoteDecision:(id, context)=>{decision={id,context};},
});
vm.runInContext(notices,ctx);
const state = ()=>vm.runInContext('proposalNoticeState',ctx);
const row = {id:'idB',projectId:'projectB',quoteId:'Q-B',customer:'Owner B',amount:500,submittedAt:'2026-12-13T10:00:00Z',read:false};
(async()=>{
  ctx.syncProposalNotificationScope();
  assert.equal(calls.length,1);
  const waitA=state().pending;
  token='scope-B';
  ctx.syncProposalNotificationScope();
  const waitB=state().pending;
  assert.equal(calls.length,2);
  queue[1]({notifications:[row],unreadCount:1});await waitB;
  queue[0]({notifications:[{...row,id:'idA',customer:'Owner A'}],unreadCount:91});await waitA;
  assert.equal(state().rows[0].customer,'Owner B');
  assert.equal($('proposalNoticeButton')['aria-label'],'Notifications, 1 unread');
  $('proposalNoticeDialog').close=()=>{};
  ctx.openNotifiedProposal(row);
  assert.equal(decision.id,'projectB');
  assert.equal(decision.context.expectedProposalId,'idB');
  assert.equal(decision.context.expectedCustomer,'Owner B');
  assert.equal(decision.context.expectedQuoteId,'Q-B');
  assert.equal(calls.length,2); // Not marked until exact approval data confirms it opened.
  decision.context.proposalOpened(); assert.equal(calls.at(-1).path,'/api/notifications/customer-proposals/read');
  assert.equal(calls.at(-1).opts.body.id,'idB');
  token='';ctx.syncProposalNotificationScope();
  queue[2]({ok:true});await Promise.resolve();
  assert.equal($('proposalNoticeButton').hidden,true);
  assert.equal(state().rows.length,0);
  assert.equal(decision.context.allowed(),false);
  console.log('PASS exact proposal handoff, mark-read timing, delayed workspace response isolation, and logout cleanup.');
})().catch(error=>{console.error(error);process.exitCode=1;});
