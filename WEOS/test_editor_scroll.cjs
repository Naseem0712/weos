'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const html = fs.readFileSync(process.argv[2] || path.join(__dirname,'website/index.html'),'utf8');
const code = html.slice(html.indexOf('function holdEditorViewport()'),html.indexOf('function setAutoPriceStatus('));
function fixture({mobile=false,focus=true,initial=140,modal=false}={}) {
  const view={offsetTop:0,height:700};
  let contentY=400, layoutShift=0, fallbackShift=0, override=null;
  function scroller(overflow,top=0) {
    return {scrollTop:0,scrollHeight:1800,clientHeight:700,isConnected:true,
      overflowY:overflow,getBoundingClientRect:()=>({top,bottom:top+700})};
  }
  const page=scroller('auto'), panel=scroller(mobile?'visible':'auto',30);
  const body={}; panel.parentElement=body;
  const scroll=mobile?page:panel;
  scroll.scrollTop=initial;
  const node=(id,offset=0)=>({id,isConnected:true,parentElement:panel,
    matches:()=>true,closest:()=>null,getClientRects:()=>[1],
    getBoundingClientRect:()=>({top:contentY+offset+layoutShift+(id==='backup'?fallbackShift:0)-scroll.scrollTop,
      bottom:contentY+offset+layoutShift+(id==='backup'?fallbackShift:0)-scroll.scrollTop+36,height:36})});
  const field=node('field'), backup=node('backup',42);
  panel.getClientRects=()=>[1]; panel.querySelectorAll=()=>[field,backup];
  panel.contains=n=>n===field || n===backup || n===override;
  if(mobile){panel.scrollHeight=panel.clientHeight=1800;}
  const document={body,scrollingElement:page,activeElement:focus?field:body,
    querySelector:s=>s.startsWith('dialog')?(modal?{}:null):panel};
  const state={view:'cart'};
  const context={state,document,window:{visualViewport:view,innerHeight:700},getComputedStyle:n=>({overflowY:n.overflowY}),$:id=>override?.id===id?override:id==='field'?field:backup};
  vm.createContext(context);vm.runInContext(code,context);
  return {hold:context.holdEditorViewport,field,backup,page,panel,scroll,state,view,
    change:n=>layoutShift+=n,anchorPosition:()=>field.getBoundingClientRect().top,
    replace:()=>{field.isConnected=false;override=node('field');return override;},
    setModal:n=>{modal=n;}};
}
for (const mobile of [false,true]) {
  for (const change of [150,-66]) {
    const f=fixture({mobile}), before=f.anchorPosition(), restore=f.hold();
    f.change(change);restore();assert.equal(f.anchorPosition(),before);
    restore();assert.equal(f.anchorPosition(),before,'one-shot restoration');
    assert.equal(f.scroll.scrollTop,140+change);
  }
  const f=fixture({mobile});f.scroll.scrollTop=245; const top=f.anchorPosition(), restore=f.hold();
  f.change(73);restore();assert.equal(f.anchorPosition(),top,'capture current scroll at response, not request');
  const g=fixture({mobile});const r=g.hold();g.change(30);g.view.height=350;r();
  assert.equal(g.scroll.scrollTop,140,'keyboard resize handled by browser');
  const h=fixture({mobile,focus:false});const r2=h.hold();h.change(55);r2();assert.equal(h.scroll.scrollTop,195);
  const j=fixture({mobile,focus:false,initial:0});const r3=j.hold();j.change(55);r3();assert.equal(j.scroll.scrollTop,0);
  const k=fixture({mobile});const original=k.anchorPosition(), r4=k.hold();const newNode=k.replace();k.change(75);r4();assert.equal(newNode.getBoundingClientRect().top,original);
  const l=fixture({mobile});const r5=l.hold();l.change(75);l.setModal(true);r5();assert.equal(l.scroll.scrollTop,140);
  const m=fixture({mobile});const r6=m.hold();m.change(75);m.state.view='customers';r6();assert.equal(m.scroll.scrollTop,140);
  const n=fixture({mobile});const r7=n.hold();n.change(75);n.scroll.scrollTop+=75;r7();assert.equal(n.scroll.scrollTop,215,'do not double-correct browser-native anchor');
}
for (const name of ['refreshLivePrice','refreshPreview','railingCalc','showerCalc','ventCalc','gateCalc']){
  const start=html.indexOf('async function '+name+'(');
  const end=html.indexOf('\n}',start)+2;
  const fn=html.slice(start,end);
  assert.ok(fn.includes('restoreViewport = holdEditorViewport()'),name+' captures response paint');
  assert.ok(/finally\s*\{ restoreViewport\(\); \}/.test(fn),name+' always restores');
}
console.log('Editor viewport regression: 24 geometry and integration checks passed (mobile page scroll, desktop nested scroll, focus, modal, keyboard, replaced inputs and stale view).');
