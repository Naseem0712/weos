const assert=require('node:assert/strict'), fs=require('node:fs'), vm=require('node:vm');
const html=fs.readFileSync('WEOS/website/index.html','utf8');
for (const id of ['wmWindowGallery','wmTelescopicGallery','gtWoodenMaxGallery']) {
  const gallery=html.match(new RegExp('<details[^>]*id="'+id+'"[\\s\\S]*?</details>'))[0];
  if(id==='wmTelescopicGallery')assert.match(gallery,/data-wm-tel-card/);else assert.match(gallery,/<svg /);
  assert.doesNotMatch(gallery,/<img\b|<a\b|reference only/i);
}
const windowHandler=html.slice(html.indexOf("$('wmWindowGallery').onclick"),html.indexOf("$('lineProductFamily')?.addEventListener('focus'"));
const nodes={}, effects=[];
const $=key=>nodes[key] ||= {value:'',checked:false};
Object.assign($('lineTrack'),{options:[{value:'2'},{value:'3'}],dataset:{meshPreviousTrack:'2'}});
$('lineSystem').value='sliding';$('lineSellRate').value='2120';
const state={draftHandleOverrides:{old:1}};
let world='window';
const ctx={$,state,designerWorld:()=>world,window:{confirm:()=>{throw Error('unexpected confirmation')}},isIntrackMeshType:()=>true,
  currentMeshType:()=> 'standard',applyMeshTrackRules:()=>effects.push('mesh'),
  renderSlidingHandleList:()=>{},forceCanvasRebuild:()=>effects.push('drawing'),scheduleLivePrice:()=>effects.push('price')};
vm.runInNewContext(windowHandler,ctx);
const pick=n=>$('wmWindowGallery').onclick({target:{closest:()=>({dataset:{wmWindow:n}})}});
pick('3');
assert.equal($('lineTrack').value,'3');
assert.equal($('lineMeshShutters').value,'1');
assert.equal($('lineSellRate').value,'2120');
assert.deepEqual(effects,['mesh','drawing','price']);
world='gate';pick('2');assert.equal($('lineTrack').value,'3');
world='window';$('lineTrack').options=[{value:'3'}];pick('2');assert.match($('wmWindowStatus').textContent,/tracks set up/);
// Recompute both families and their configured tracks on every switch.
const supportedCards = ['2','3'].map(wmWindow=>({dataset:{wmWindow}}));
const gallery = $('wmWindowGallery');
gallery.querySelectorAll = () => supportedCards;
gallery.open = true;
let family = 'casement';
ctx.selectedProductMeta = () => ({id:'fixture'});
ctx.cartProductFamily = () => family;
ctx.syncEngineeringWindowLibrary = () => {};
const syncGallery=html.slice(html.indexOf('function syncSlidingWindowGallery()'), html.indexOf('function applySystemUiRules('));
vm.runInNewContext(syncGallery,ctx);
$('lineSystem').value='casement';
$('lineTrack').options=[{value:'2'},{value:'3'}];
ctx.syncSlidingWindowGallery();
assert.equal(gallery.hidden,true);
assert.equal(gallery.open,false);
assert.deepEqual(supportedCards.map(c=>c.disabled),[true,true]);
pick('2'); assert.equal($('lineTrack').value,'3');
family='sliding'; $('lineSystem').value='sliding';
$('lineTrack').options=[{value:'2'},{value:'3',disabled:true}];
ctx.syncSlidingWindowGallery();
assert.equal(gallery.hidden,false);
assert.deepEqual(supportedCards.map(c=>c.hidden),[false,true]);
$('lineTrack').options=[{value:'1'}];ctx.syncSlidingWindowGallery();assert.equal(gallery.hidden,true);
family='telescopic';$('lineTrack').options=[{value:'2'}];ctx.syncSlidingWindowGallery();assert.equal(gallery.hidden,true);
assert.match(html,/sel.disabled = !options.length;\s*syncSlidingWindowGallery/);
assert.match(html,/frameTie:'horizontal'.*ctx\)/);
for(const id of ['infillAbsW','infillAbsH','infillAbsX','infillAbsY','infillTie','infillFluteDirection']) assert.ok(html.includes('id="'+id+'"'));
console.log('PASS category drawing-only cards, scoped window use, unchanged price, capsule geometry controls.');
