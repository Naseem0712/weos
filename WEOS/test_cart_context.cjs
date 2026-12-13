'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const src = fs.readFileSync(__dirname + '/website/index.html', 'utf8');
const pick = src.slice(src.indexOf('function cartContextDraftKey('), src.indexOf('function beginQuoteHydrate()'));
const save = src.slice(src.indexOf('async function saveQuoteManual()'), src.indexOf('async function openFabricationDesigner('));
const elements = {cartCustomer:{value:'A'},projMobile:{value:'12345'}};
let writes=0, opened=0, notice='', approve=false, lateEdit=false;
let latest={projectId:'a',customer:'A',customerMobile:'12345',status:'draft',version:2,updatedAt:'today'};
const state={lines:[{lineId:'new item'}],projectId:null};
const vmEnv=vm.createContext({
  state, $:id=>elements[id], quoteSavePayload:()=>({lines:state.lines}),
  importedCartRows:()=>[], window:{confirm:()=>approve}, setView(){},
  savedSessionToken:()=>'scope-a', _mobileDigits:value=>String(value||'').replace(/\D/g,''),
  syncProjectCustomer(){}, toast:x=>{notice=x;},
  api:async()=>latest, saveProject:async()=>{writes++;return {projectId:'a'};},
  openProject:async(id,check)=>{
    if(lateEdit) state.lines.push({lineId:'edit during fetch'});
    check(); opened++; state.projectId=id; state.lines=[{lineId:'saved item'}];
    return {...latest,projectId:id};
  }
});
vm.runInContext(pick+'\n'+save,vmEnv);
(async()=>{
  assert.equal((src.match(/id="cartVersionPick"/g)||[]).length,1);
  assert.ok(!src.includes('exportSetupSelect'));
  assert.ok(!src.includes("'/sync-cart'"));
  assert.equal(await vmEnv.applyCartProjectPick('a'),false);
  assert.equal(opened,0);assert.equal(state.lines[0].lineId,'new item');
  approve=true;lateEdit=true;
  await assert.rejects(vmEnv.applyCartProjectPick('a'),/cart changed/);
  assert.equal(opened,0);assert.equal(state.lines[1].lineId,'edit during fetch');
  lateEdit=false;
  assert.equal(await vmEnv.applyCartProjectPick('a'),true);
  assert.equal(state.lines[0].lineId,'saved item');
  latest={...latest,status:'approved'};
  assert.equal(await vmEnv.saveQuoteManual(),null);assert.match(notice,/locked/);
  latest={...latest,status:'draft',version:3};
  assert.equal(await vmEnv.saveQuoteManual(),null);assert.match(notice,/changed elsewhere/);
  latest={...latest,version:2};elements.cartCustomer.value='B';
  assert.equal(await vmEnv.saveQuoteManual(),null);assert.match(notice,/another bill-to/);
  assert.equal(writes,0);
  elements.cartCustomer.value='A';
  assert.equal(await vmEnv.saveQuoteManual(),'a');assert.equal(writes,1);
  console.log('PASS: single picker, safe cancel, race protection when opening, and lock/version/customer checks before Save.');
})().catch(e=>{console.error(e);process.exitCode=1;});
