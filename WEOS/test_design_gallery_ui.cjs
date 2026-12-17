const assert=require('node:assert/strict'), fs=require('node:fs'), vm=require('node:vm');
const html=fs.readFileSync('WEOS/website/index.html','utf8');
for (const id of ['wmWindowGallery','wmTelescopicGallery','gtWoodenMaxGallery']) {
  const gallery=html.match(new RegExp('<details[^>]*id="'+id+'"[\\s\\S]*?</details>'))[0];
  assert.match(gallery,/<svg /);
  assert.doesNotMatch(gallery,/<img\b|<a\b|reference only/i);
}
const windowHandler=html.slice(html.indexOf("$('wmWindowGallery').onclick"),html.indexOf("$('lineProductFamily')?.addEventListener('focus'"));
const nodes={}, effects=[];
const $=key=>nodes[key] ||= {value:'',checked:false};
Object.assign($('lineTrack'),{options:[{value:'2'},{value:'3'}],dataset:{meshPreviousTrack:'2'}});
$('lineSystem').value='sliding';$('lineSellRate').value='2120';
const state={draftHandleOverrides:{old:1}};
let world='window';
const ctx={$,state,designerWorld:()=>world,window:{confirm:()=>true},isIntrackMeshType:()=>true,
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
assert.match(html,/frameTie:'horizontal'.*ctx\)/);
for(const id of ['infillAbsW','infillAbsH','infillAbsX','infillAbsY','infillTie','infillFluteDirection']) assert.ok(html.includes('id="'+id+'"'));
console.log('PASS category drawing-only cards, scoped window use, unchanged price, capsule geometry controls.');
