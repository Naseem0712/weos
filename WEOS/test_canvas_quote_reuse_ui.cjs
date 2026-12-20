'use strict';
const assert=require('node:assert/strict'), fs=require('node:fs'), vm=require('node:vm');
const {randomUUID}=require('node:crypto');
const html=fs.readFileSync(__dirname+'/website/index.html','utf8');
for(const [,script] of html.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script>/g)) new vm.Script(script);
const start=html.indexOf("{\n  const dialog = $('cartContextDialog'), select");
const end=html.indexOf("if ($('btnSetupLoadList'))",start);
assert.ok(start>0 && end>start);
async function scenario(newCustomer){
  const elements=new Map(), calls=[], opens=[], pending=new Map();
  const $=id=>{
    if(!elements.has(id)) elements.set(id,{value:'',textContent:'',events:{},style:{},dataset:{},open:false,
      addEventListener(k,fn){this.events[k]=fn;},replaceChildren(){this.value='';},focus(){},
      reportValidity(){return true;},showModal(){this.open=true;},close(){this.open=false;this.events.close?.();},
      classList:{contains(){return false;}}});
    return elements.get(id);
  };
  $('projCustName').value='Original customer';$('cartName').value='Apartment showers';
  $('projQuoteNo').value='OLD-NUMBER';
  $('projCustAddress').value='Old private address';$('projCustEmail').value='old@example.test';
  const state={projectId:'PRJ-OLD',lines:[{lineId:'unsaved',width:950},{lineId:'skip',cancelled:true}]};
  let first=true;
  const ctx=vm.createContext({$,state,structuredClone,crypto:{randomUUID},Option:class{},
    refreshCartProjectPick:async()=>true,savedSessionToken:()=> 'tenant-session',
    api:async(path,opts)=>{if(path!=='/api/projects/reuse-canvas'){
        return new Promise(resolve=>pending.set(path,resolve));
      } calls.push({path,opts});if(first&&newCustomer===true){first=false;throw Error('timeout');}
      return {projectId:'PRJ-NEW',quotationId:'NEW-NUMBER'};},
    openProject:async id=>{opens.push(id);state.projectId=id;},
    isLineCancelled:l=>l.cancelled, ensureCartQuoteGroups:()=>['Main'],serializeCartLines:l=>l,
    quoteCanvasLocked:()=>true,toast(){}});
  vm.runInContext(html.slice(start,end),ctx);
  await $('btnCartContext').onclick();
  assert.equal($('cartContextBillTo').hidden,true);
  assert.equal($('btnCartApplyBillTo').disabled,true);
  $('btnCartNewFromItems').onclick();
  assert.equal($('cartContextBillTo').hidden,false);
  assert.equal($('btnCartApplyBillTo').textContent,'Create new quote');
  if(newCustomer===true){
    $('btnCartNewCustomer').onclick();
    assert.equal($('cartContextAddress').value,'');
    $('cartContextName').value='Different customer';
  }
  if(newCustomer==='saved'){
    const picker=$('cartVersionPick');
    picker.value='first';
    const a=picker.onchange();
    assert.equal($('cartContextName').value,'');
    assert.equal($('cartContextAddress').value,'');
    assert.equal($('btnCartApplyBillTo').disabled,true);
    await $('btnCartApplyBillTo').onclick();
    assert.equal(calls.length,0);
    picker.value='second';
    const b=picker.onchange();
    pending.get('/api/projects/second')({customer:'Selected customer',customerMobile:'9000000000',
      customerAddress:'Selected address',customerGst:'G123'});
    await b;
    pending.get('/api/projects/first')({customer:'First choice',customerAddress:'Wrong address',customerEmail:'wrong@example.test'});
    await a;
    assert.equal($('cartContextName').value,'Selected customer');
    assert.equal($('cartContextMobile').value,'9000000000');
    assert.equal($('cartContextAddress').value,'Selected address');
    assert.equal($('cartContextEmail').value,'');
    assert.equal($('cartContextGst').value,'G123');
  }
  await $('btnCartApplyBillTo').onclick();
  if(newCustomer===true){
    assert.equal(state.projectId,'PRJ-OLD');
    assert.match($('cartContextMessage').textContent,/could not be confirmed/);
    await $('btnCartApplyBillTo').onclick();
    assert.equal(calls[0].opts.body.requestId,calls[1].opts.body.requestId);
  }
  assert.ok(calls.every(c=>c.path==='/api/projects/reuse-canvas'&&c.opts.method==='POST'));
  assert.deepEqual(opens,['PRJ-NEW']);
  const {body}=calls.at(-1).opts;
  assert.equal(body.customer,newCustomer==='saved'?'Selected customer':newCustomer?'Different customer':'Original customer');
  assert.equal(body.customerAddress,newCustomer==='saved'?'Selected address':newCustomer?'':'Old private address');
  assert.equal(body.lines.length,1);
  assert.equal(body.lines[0].width,950);
  assert.equal(body.sourceProjectId,'PRJ-OLD');
  assert.ok(!('quotationId' in body));
}
(async()=>{await scenario(false);await scenario(true);await scenario('saved');console.log('PASS: same/new/saved customer, all details switched, stale response ignored, no original write, idempotent retry.');})()
  .catch(e=>{console.error(e);process.exitCode=1;});
