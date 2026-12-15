'use strict';
const fs = require('node:fs'), vm = require('node:vm'), assert = require('node:assert/strict');
const src = fs.readFileSync(__dirname + '/website/index.html', 'utf8');
const slice = (a,b) => src.slice(src.indexOf(a),src.indexOf(b,src.indexOf(a)+1));
const drawing = slice('async function startVerifiedWindowDrawing()', 'let _previewGen');
const refresh = slice('async function refreshWindowInPlace(', 'function requestWorkspaceRefresh()');
async function run() {
  let session = 'verified-A', workspace = 'workspace-A', busy = '', notice = '', known = true;
  let drawCalls = 0, costs = 0, queue = [], waiting = null, fit = 0, requests = [];
  const svg = {setAttribute:(k,v)=>{ svg[k]=v; }};
  const prev = {innerHTML:'',textContent:'',querySelector:()=>prev.innerHTML.includes('<svg') ? svg : null};
  const el = {livePreview:prev, previewLabel:{}, lineW:{value:'2050'}, lineH:{value:'1970'},
    lineProduct:{value:''}, lineSystem:{value:'sliding'}, lineGlass:{value:'8mm_toughened'}};
  const state = {bootstrappingCart:true, view:'cart', selectedLine:0, lines:[], projectId:null};
  let headerFailure = null;
  const ctx = vm.createContext({
    $:id=>el[id], state, workspaceRefreshState:{triggered:true},
    isCompanyLoggedIn:()=>known, savedCompanyGst:()=>workspace, savedSessionToken:()=>session,
    setTimeout:fn=>{queue.push(fn);},
    productWorldOf:(_p,line)=>line.category || 'window',
    api:async (path,opts)=>{
      requests.push({path,opts});
      if (opts.method === 'HEAD') { if (headerFailure) throw headerFailure; return {}; }
      if (waiting) return waiting;
      return {svg:'<svg data-real-engine="1"></svg>'};
    },
    previewRequestForLine:line=>({...line}),
    readCanvasEndpoint:async (path,body,timeoutMs)=>ctx.api(path,{method:'POST',body,timeoutMs}),
    fitPreviewToStage:()=>fit++,
    workspaceRefreshStatus:value=>notice=value, workspaceRefreshBlock:()=>busy,
    refreshPreview:async opts=>{assert.equal(opts.immediate,true);assert.equal(opts.timeoutMs,7500);drawCalls++;return true;},
    scheduleLivePrice:()=>costs++,
  });
  vm.runInContext(drawing+refresh,ctx);
  let task = ctx.startVerifiedWindowDrawing();
  assert.equal(prev.textContent,'Loading detailed drawing…');
  assert.equal(requests.length,0);
  queue.shift()();
  await task;
  assert.equal(requests[0].opts.body.product,'25mm_prestige');
  assert.equal(svg['data-startup-example'],'true');
  assert.match(prev.innerHTML,/data-real-engine/);
  assert.equal(fit,1);
  assert.equal(state.lines.length,0);

  prev.innerHTML='';delete svg['data-startup-example'];
  const cartLine={product:'35mm_gulf',system:'sliding',width:1600,height:1200,trackCount:3};
  state.lines=[cartLine];state.projectId='saved-quote';
  task=ctx.startVerifiedWindowDrawing(); queue.shift()(); await task;
  assert.equal(requests.at(-1).opts.body.trackCount,3);
  assert.equal(requests.at(-1).opts.body.width,1600);
  assert(!svg['data-startup-example']);
  prev.innerHTML='';let resolve;
  waiting=new Promise(r=>resolve=r);
  task=ctx.startVerifiedWindowDrawing(); queue.shift()();
  await Promise.resolve();
  session='verified-B';workspace='workspace-B';
  resolve({svg:'<svg data-foreign="1"></svg>'});
  await task;
  assert.equal(prev.innerHTML,'');

  const revision = 'a'.repeat(64);
  assert.equal(await ctx.refreshWindowInPlace(revision,session),true);
  assert.equal(requests.at(-1).path,'/weos-app/'+revision+'.js');
  assert.equal(drawCalls,1);assert.equal(costs,1);assert.equal(notice,'Drawing refreshed');
  headerFailure={httpStatus:404};assert.equal(await ctx.refreshWindowInPlace(revision,session),false);
  assert.equal(drawCalls,1);
  headerFailure=new Error('timeout');assert.equal(await ctx.refreshWindowInPlace(revision,session),true);
  assert.match(notice,/stays open/);
  headerFailure=null;busy='Save your edits';assert.equal(await ctx.refreshWindowInPlace(revision,session),true);
  assert.equal(drawCalls,1);assert.equal(notice,busy);
  assert(!src.includes('data-opening-sketch'));
  assert.match(src,/grid-area:1\/1;display:block/);
  const dialog = slice('<dialog id="cartContextDialog"','</dialog>');
  assert.equal((dialog.match(/id="btnCartApplyBillTo"/g)||[]).length,1);
  assert.match(dialog,/<header[\s\S]+id="cartContextClose"[\s\S]+id="btnCartApplyBillTo"[\s\S]+<\/header>/);
  console.log('PASS actual-engine startup, saved configurations, tenant-race guard, fast editor refresh, toolbar and sticky save anchors.');
}
run().catch(err=>{console.error(err);process.exitCode=1;});
