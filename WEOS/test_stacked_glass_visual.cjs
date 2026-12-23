const assert=require('node:assert/strict');
const {windowArt,scrub}=require('./website/cutlist-slide-demo.js');
function node(display){
 const a=new Map(display?[['display',display]]:[]);
 return {setAttribute(k,v){a.set(k,v)},removeAttribute(k){a.delete(k)},get(k){return a.get(k)}};
}
const layer=node('none'), closed=[node(),node(),node(),node()];
const svg={
 querySelector(s){return s==='[data-window-full-art]'?layer:null;},
 querySelectorAll(s){return s==='[data-window-closed-art]'?closed:[];},
 hasAttribute(s){return s==='data-sliding-demo';}
};
windowArt(svg,true);
assert.equal(layer.get('display'),undefined);
assert(closed.every(n=>n.get('display')==='none'));
windowArt(svg,false);
assert.equal(layer.get('display'),'none');
assert(closed.every(n=>n.get('display')===undefined));
windowArt(svg,true);scrub(svg);
assert.equal(layer.get('display'),'none');
assert(closed.every(n=>n.get('display')===undefined));
console.log('PASS: complete stack art shown; original labels hidden during motion, restored on close and reset.');
