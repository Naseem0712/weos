'use strict';
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const source = fs.readFileSync(__dirname + '/website/index.html', 'utf8');
const body = source.slice(source.indexOf('const workspacePanelScrollTargets'), source.indexOf('function bindWorkspacePullRefresh'));
const cart = { classList:{contains:name => name === 'lines-open'}, contains:() => true };
const nodes = new Map([['view-cart',cart]]);
const inspector = {scrollTop:82};
const state = {view:'cart',projectId:'fixture',lines:[{lineId:'W1'},{lineId:'W2'}],selectedLine:1,cartQuoteGroups:['Main','Premium'],activeQuoteGroup:'Premium'};
let session = 'test-A', busy = false, reloaded = 0;
const store = new Map();
const ctx = vm.createContext({
  $:id => nodes.get(id),
  document:{querySelector:sel=>sel.includes('cart-inspector') ? inspector : busy ? {} : null},
  state, navigator:{onLine:true}, savedCompanyGst:()=> 'company-A', savedSessionToken:()=>session,
  isCompanyLoggedIn:()=>!!session, viewPersistenceReady:true, cancelScrollRestore:null,
  setCartInspectorCollapsed:v=>{cart.inspector=v;}, setCartLinesOpen:v=>{cart.drawer=v;},renderCart(){},
  location:{reload:()=>{reloaded++;}}, sessionStorage:{getItem:key=>store.get(key) ?? null},
  WEOS_VIEW_KEY:'view', WEOS_CART_KEY:'cart', requestAnimationFrame:fn=>fn(),
  saveViewPosition:()=>store.set('view',JSON.stringify({companyGst:'company-A'})),
  persistCartSession:()=>store.set('cart',JSON.stringify({companyGst:'company-A',projectId:'fixture',lines:state.lines})),
  clearTimeout,setTimeout:()=>0,
});
vm.runInContext("const workspaceRefreshState = {writes:0,dirty:new Map(),revision:0,navTimer:0,triggered:false,session:''};\n"+body,ctx);
nodes.set('workspacePullStatus',{});
const panel = ctx.captureWorkspacePanel();
assert.equal(panel.linesOpen,true);
assert.equal(panel.scrolls.inspector,82);
state.activeQuoteGroup='Main';inspector.scrollTop=12;
ctx.restoreWorkspacePanel(panel);ctx.restoreWorkspaceNestedScroll(panel);
assert.equal(cart.drawer,true);assert.equal(state.activeQuoteGroup,'Premium');assert.equal(inspector.scrollTop,82);
assert.equal(state.selectedLine,1);
const catalogue = {scrollTop:236};
nodes.set('view-library', {contains:() => false}); // catalogue editor is a separate section
const originalQuery = ctx.document.querySelector;
ctx.document.querySelector = sel => sel === '#adminProdList' ? catalogue : originalQuery(sel);
state.view = 'library';
const libraryPosition = ctx.captureWorkspacePanel();
assert.equal(libraryPosition.scrolls.catalogue,236);
catalogue.scrollTop = 0;
ctx.restoreWorkspaceNestedScroll(libraryPosition);
assert.equal(catalogue.scrollTop,236);
state.view = 'cart';
busy=true;
assert.equal(ctx.requestWorkspaceRefresh(),false);assert.equal(reloaded,0);
busy=false;
const release=ctx.workspaceRefreshNetworkStart('/api/projects/p/approve',{method:'POST'});
assert.equal(ctx.requestWorkspaceRefresh(),false);release();
ctx.workspaceRefreshBlock();
vm.runInContext("workspaceRefreshState.dirty.set('cart',1)",ctx);
assert.equal(ctx.requestWorkspaceRefresh(),false);
assert.match(nodes.get('workspacePullStatus').textContent,/Add or update/);
ctx.markWorkspaceRefreshSaved('cart');
ctx.navigator.onLine=false;
assert.equal(ctx.requestWorkspaceRefresh(),false);
ctx.navigator.onLine=true;session='';
assert.equal(ctx.requestWorkspaceRefresh(),false);assert.equal(reloaded,0);
session='test-A';
assert.equal(ctx.requestWorkspaceRefresh(),true);
assert.equal(reloaded,1);
console.log('PASS nested cart position and drawer restore, chosen item unaffected, write/dialog/dirty/offline/guest guards, valid refresh.');
