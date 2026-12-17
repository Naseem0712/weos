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
let session = 'test-A', busy = false, reloaded = 0, refetched = 0;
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
  clearTimeout,setTimeout:()=>0, refreshCartProjectPick:async()=>{refetched++;return true;},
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
assert.equal(ctx.requestWorkspaceRefresh({fromPull:true}),true);
assert.equal(refetched,1);
assert.equal(reloaded,0);
assert.equal(state.selectedLine,1);
assert.deepEqual(state.lines,[{lineId:'W1'},{lineId:'W2'}]);
assert.match(nodes.get('workspacePullStatus').textContent,/Refreshing saved quotes/);
vm.runInContext('workspaceRefreshState.triggered=false',ctx);
ctx.markWorkspaceRefreshSaved('cart');
ctx.navigator.onLine=false;
assert.equal(ctx.requestWorkspaceRefresh(),false);
ctx.navigator.onLine=true;session='';
assert.equal(ctx.requestWorkspaceRefresh(),false);assert.equal(reloaded,0);
session='test-A';
assert.equal(ctx.requestWorkspaceRefresh(),true);
assert.equal(reloaded,1);
console.log('PASS nested cart position and drawer restore, chosen item unaffected, write/dialog/dirty/offline/guest guards, valid refresh.');

// Run the actual touch handlers with distinct browser and installed inputs.
const bindStart = source.indexOf('function bindWorkspacePullRefresh');
const bindSource = source.slice(bindStart, source.indexOf('const proposalNotificationsPath', bindStart));
for (const standalone of [false, true]) {
  class TestElement {
    constructor({blocked=false, nested=false}={}) {
      this.blocked = blocked; this.nested = nested; this.parentElement = null;
      this.scrollHeight = nested ? 801 : 100; this.clientHeight = 100;
    }
    closest(selector) {
      if (selector === '.main') return this;
      return this.blocked && selector.includes('input,textarea') ? this : null;
    }
  }
  const eventMap = {};
  const win = {scrollY:0, addEventListener() {}};
  let reload = 0, message = '', modal = false, loggedIn = true, timer = 0, reduced = false;
  const classes = new Set(), style = new Map(), scheduled = new Map();
  win.matchMedia = () => ({matches:reduced});
  const rubber = {
    classList: {
      add:cls=>classes.add(cls), contains:cls=>classes.has(cls),
      remove:(...names)=>names.forEach(name=>classes.delete(name)),
      replace:(old,now)=>{ classes.delete(old); classes.add(now); },
    },
    style:{setProperty:(key,value)=>style.set(key,value),removeProperty:key=>style.delete(key)},
  };
  const finishAnimation = () => { for (const run of [...scheduled.values()]) run(); };
  const handlerCtx = vm.createContext({
    Element:TestElement, window:win, navigator:{standalone}, state:{view:'cart'},
    document:{
      body:{}, scrollingElement:{scrollTop:0},
      querySelector:() => modal ? {} : null,
      addEventListener:(type,fn) => eventMap[type]=fn,
      removeEventListener:(type,fn) => { if(eventMap[type]===fn) delete eventMap[type]; },
    },
    $:id => id === 'workspacePullSurface' ? rubber : id.startsWith('workspacePullBrand') ? null : {}, getComputedStyle:node=>({overflowY:node.nested?'auto':'visible'}),
    setTimeout:(fn,ms)=>{assert.equal(ms,250); scheduled.set(++timer,fn); return timer;},
    clearTimeout:id=>scheduled.delete(id),
    requestWorkspaceRefresh:()=>reload++,
    workspaceRefreshStatus:value=>{message=value;},
    isCompanyLoggedIn:()=>loggedIn,
  });
  vm.runInContext(bindSource + '\nbindWorkspacePullRefresh();',handlerCtx);
  const f = (x,y,id=1)=>({clientX:x,clientY:y,identifier:id});
  const fire = (type,target,touches,changedTouches=touches) => {
    let prevented = false;
    eventMap[type]?.({target,touches,changedTouches,cancelable:true,preventDefault:()=>{prevented=true;}});
    return prevented;
  };
  const plain = new TestElement();
  const touch = (x,y,id)=>[f(x,y,id)];
  const start = (target=plain)=>{ finishAnimation(); return fire('touchstart',target,touch(44,20)); };
  const move = (x,y)=>fire('touchmove',plain,touch(x,y));
  const end = (x,y,id=1)=>fire('touchend',plain,[],touch(x,y,id));
  start(); assert.equal(move(44,29),true); assert.match(message,/Pull down/);
  move(44,120); assert.match(message,/Release/);
  assert.equal(parseFloat(style.get('--cutlist-rubber-y')).toFixed(1),'76.0');
  assert(classes.has('cutlist-rubber-pull'));
  move(44,230); assert(parseFloat(style.get('--cutlist-rubber-y')) < 93);
  end(44,130);
  assert.equal(reload,0);
  assert(classes.has('cutlist-rubber-return'));
  assert.equal(style.get('--cutlist-rubber-y'),'0px');
  finishAnimation();
  assert.equal(reload,1);
  assert.equal(classes.size,0);
  assert(!style.has('--cutlist-rubber-y'));
  start(); move(44,130); move(44,25); end(44,25); assert.equal(reload,1);
  start(); move(44,130); end(44,40); assert.equal(reload,1);
  start(); assert.equal(move(97,27),false); move(44,135); end(44,135); assert.equal(reload,1);
  start(); move(44,130); end(44,130,2); assert.equal(reload,1);
  start(); move(44,130); fire('touchcancel',plain,[],touch(44,130)); assert.equal(reload,1);
  start(); move(44,130); fire('touchstart',plain,[f(44,130),f(54,110,2)]); end(44,130); assert.equal(reload,1);
  start(new TestElement({nested:true})); assert.equal(move(44,125),false); end(44,125);
  start(new TestElement({blocked:true})); assert.equal(move(44,125),false); end(44,125);
  win.scrollY=42; start(); assert.equal(move(44,125),false); end(44,125); win.scrollY=0;
  modal=true; start(); assert.equal(move(44,125),false); end(44,125); modal=false;
  loggedIn=false; start(); assert.equal(move(44,125),false); end(44,125);
  assert.equal(reload,1);
  loggedIn=true; reduced=true;
  start(); move(44,130); end(44,130);
  assert.equal(reload,2);
  assert.equal(classes.size,0);
  assert.equal(scheduled.size,0);
}
console.log('PASS mobile browser and installed refresh gesture: tap/short/retracted/sideways/canceled/multitouch/nested/dialog/scrolled/guest gestures are ignored.');
