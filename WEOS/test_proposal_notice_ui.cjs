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
  $, AbortController, state:{}, customerViewCurrent:()=>true,
  setView:(v,opts)=>{ctx.state.view=v; ctx.state.customerView=opts.customerLedger;}, savedSessionToken:() => token, isCompanyLoggedIn:() => !!token, window:{}, navigator:{}, URLSearchParams,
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
  $('proposalNoticeDialog').open = true;
  $('proposalNoticeDialog').close=()=>{$('proposalNoticeDialog').open=false;};
  $('cpLedgerHeading').focus=()=>{};
  $('cpLedgerHeading').scrollIntoView=()=>{};
  // Stub only DOM painting; keep actual API/handoff/session logic.
  vm.runInContext('renderProposalNoticeList = () => {}',ctx);
  const open1=ctx.openNotifiedProposal(state().rows[0]);
  assert.match(calls.at(-1).path,/projectB\/order-account\?quoteId=Q-B$/);
  queue[2]({quote:{projectId:'projectB',quotationId:'Q-B',customer:'Owner B 12345678'}});
  await open1;
  assert.equal(decision.id,'projectB');
  assert.equal(decision.context.expectedProposalId,'idB');
  assert.equal(decision.context.expectedCustomer,'Owner B 12345678');
  assert.equal(ctx.state.customerView.quoteId,'Q-B');
  assert.equal($('proposalNoticeDialog').open,false);
  assert.equal(decision.context.expectedQuoteId,'Q-B');
  assert.equal(calls.length,3); // Not marked until exact approval data confirms it opened.
  assert.equal(ctx.visibleProposalNotices().length,1); // No dismissal before opening the exact record.
  const stale = ctx.refreshProposalNotifications();
  decision.context.proposalOpened(); assert.equal(calls.at(-1).path,'/api/notifications/customer-proposals/read');
  assert.equal(calls.at(-1).opts.body.id,'idB');
  queue[4]({ok:true}); await new Promise(resolve=>setImmediate(resolve));
  assert.equal(ctx.visibleProposalNotices().length,0);
  assert.equal($('proposalNoticeCount').hidden,true);
  queue[3]({notifications:[{...row,read:false},{...row,id:'idNew',read:false}],unreadCount:2});
  await stale;
  assert.equal(ctx.visibleProposalNotices().length,1);
  assert.equal(ctx.visibleProposalNotices()[0].id,'idNew');
  assert.equal($('proposalNoticeButton')['aria-label'],'Notifications, 1 unread');
  assert.equal(state().rows.find(notice=>notice.id==='idB').read,true);
  const earlier = ctx.refreshProposalNotifications();
  ctx.refreshAfterProposalPush();
  ctx.refreshAfterProposalPush();
  assert.equal(calls.length,6); // Coalesce pushes while a poll is in flight.
  queue[5]({notifications:[{...row,id:'idNew',read:false}],unreadCount:1});
  await earlier;
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(calls.length,7); // A fresh post-push query, not the older poll.
  const after = state().pending;
  queue[6]({notifications:[{...row,id:'idNew',read:false},{...row,id:'alsoNew',read:false}],unreadCount:2});
  await after;
  assert.equal($('proposalNoticeCount').textContent,'2');
  token='';ctx.syncProposalNotificationScope();
  assert.equal($('proposalNoticeButton').hidden,true);
  assert.equal(state().rows.length,0);
  assert.equal(state().handled.size,0);
  assert.equal(decision.context.allowed(),false);
  console.log('PASS exact proposal handoff, handled-alert dismissal, stale poll isolation, and logout cleanup.');
})().catch(error=>{console.error(error);process.exitCode=1;});
