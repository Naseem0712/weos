(()=>{
  const fs = require('node:fs');
  const vm = require('node:vm');
  const assert = require('node:assert/strict');
  const html = fs.readFileSync(__dirname+'/website/index.html','utf8');
  const body=html.slice(html.indexOf('function installLabourAccounts()'),html.indexOf('let orderAccountLoad'));
  assert.match(html, /id="btnLabourAccounts"/);
  assert.match(html, /"api\/advance-costs\/labour-receipts\/"|\/api\/advance-costs\/labour-receipts\//);
  const els=new Map(), fields=new Map();
  const el=()=>({value:'',children:[],handlers:{},classList:{toggle(){}},open:false,
    replaceChildren(){this.innerHTML='';this.textContent='';}, querySelectorAll(){return [];},
    get childElementCount(){return this.children.length;}, addEventListener(k,cb){this.handlers[k]=cb;}, scrollIntoView(){}, focus(){}});
  const $=id=>{if(!els.has(id))els.set(id,el());return els.get(id);};
  const field=(group,n)=>{
    const key=group+':'+n;if(!fields.has(key))fields.set(key,el());return fields.get(key);
  };
  const forms=['labourAccountForm','cpCostForm'];
  for(const f of forms) {
    $(f).elements={namedItem:n=>field(f,n)};
    $(f).reset=()=>{ for(const [k,v] of fields)if(k.startsWith(f+':'))v.value=''; if(f==='cpCostForm')field(f,'kind').value='expense'; };
  }
  const account=(k,v)=>field(forms[0],k).value=v;
  const cost=(k,v)=>field(forms[1],k).value=v;
  const scope={gst:'workspace-A'}, state={view:'customers',companyGst:scope.gst};
  let target=null, listing=[], calls=[], networkFail=true, stageNetwork=false, id=0;
  const entries={P1:[],P2:[]};
  const q=(pid, qid)=>({scope,pid,qid,version:1});
  const amount=(opts)=>Number(opts.body.amount);
  const api=async(path,opts)=>{
    if(path==='/api/advance-costs/labour-accounts') {
      if(!opts)return {accounts:listing};
      calls.push(opts.body);
      if(networkFail){networkFail=false;throw new Error('timeout');}
      const newAccount={...opts.body,id:'worker-A'};listing=[newAccount];return {account:newAccount};
    }
    if(path==='/api/advance-costs/workers')return {workers:[]};
    const pid=path.includes('/P1/')?'P1':'P2';
    const quoteId=pid==='P1'?'Q1':'Q2';
    if(opts){
      calls.push(opts.body);
      if(stageNetwork){stageNetwork=false;throw new Error('timeout');}
      const pay=opts.body.kind==='labour-payment';
      entries[pid].push({...opts.body,id: pay ? 'payment-'+id : 'agreement-'+pid,
        worker:'Fixture Worker',amount:amount(opts)});
    }
    return {projectId:pid,quoteId,currency:'INR',approved:true,entries:entries[pid],workers:[]};
  };
  const ctx=vm.createContext({$,state,api,esc:x=>String(x??''),money:x=>'INR '+x,
    savedCompanyGst:()=>scope.gst,selectedCustomerLedgerQuote:()=>target,
    crypto:{randomUUID:()=>`fixture-${++id}`}});
  vm.runInContext(body+';this.costRefresh=refreshCustomerAdvanceCosts;',ctx);
  (async()=>{
    const evt={preventDefault(){}};
    $('weosLabourAccounts').open=true;
    $('weosLabourAccounts').handlers.toggle();
    account('name','Fixture Worker'); account('phone','+919000000000');account('email','worker@example.test');
    await $(forms[0]).onsubmit(evt);
    assert.match($('labourAccountSave').textContent,/Retry same account/);
    account('name','Edited after uncertain result');
    await $(forms[0]).onsubmit(evt);
    assert.equal(calls[0],calls[1]);
    assert.equal(listing[0].name,'Fixture Worker');
    assert.equal(listing[0].email,'worker@example.test');
    assert.equal(target,null,'account creation did not need a selected quote');
    assert.match($('labourAccountList').innerHTML,/Fixture Worker/);
    $('cpCostAdvance').open=true;
    for(const [pid,quote] of [['P1','Q1'],['P2','Q2']]) {
      target=q(pid,quote);
      await ctx.costRefresh();
      cost('kind','labour-deal'); cost('workerId','worker-A'); cost('work','Installation');cost('scope','installation');cost('amount','1200');
      $(forms[1]).handlers.input();
      await $(forms[1]).onsubmit(evt);
      assert.equal(calls.at(-1).workerId,'worker-A');
      assert.equal(calls.at(-1).quoteId,quote);
    }
    target=q('P1','Q1');
    await ctx.costRefresh();
    for(const stage of ['advance','running','final']) {
      cost('kind','labour-payment');cost('dealId','agreement-P1');cost('paymentStage',stage);cost('amount','300');cost('date','2026-12-20');
      $(forms[1]).handlers.input();
      if(stage==='running'){
        stageNetwork=true;
        await $(forms[1]).onsubmit(evt);
        cost('amount','900');
      }
      await $(forms[1]).onsubmit(evt);
      assert.equal(calls.at(-1).paymentStage,stage);
      assert.equal(calls.at(-1).dealId,'agreement-P1');
      assert.equal(calls.at(-1).quoteId,'Q1');
      assert.equal(calls.at(-1).amount,'300');
      assert.equal(calls.at(-1).date,'2026-12-20');
    }
    assert.equal(calls[5],calls[6],'running payment retry is the same body and ID');
    assert.match($('cpCostEntries').innerHTML,/20.*Final/);
    assert.match($('cpCostEntries').innerHTML,/Print payment receipt/);
    assert.equal(entries.P2.length,1,'payments did not leak to second project');
    console.log('PASS: standalone account + retry, repeat assignment, dated stages, payment retry and receipt entry point.');
  })().catch(e=>{console.error(e);process.exitCode=1;});
})();
