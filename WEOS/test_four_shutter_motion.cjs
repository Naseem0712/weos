'use strict';
const assert=require('node:assert/strict');
const {windowMeetingSeams,selectMotionLeaves,gaps,scrub}=require('./website/cutlist-slide-demo.js');
const node={
  attrs:new Map([['data-motion-slide-meeting','w1 w2']]),
  getAttribute(k){return this.attrs.get(k);},
  setAttribute(k,v){this.attrs.set(k,v);},
  removeAttribute(k){this.attrs.delete(k);}
};
const svg={
  querySelector(){return null;},
  querySelectorAll(s){return s==='[data-motion-slide-meeting]'?[node]:[];},
  hasAttribute(k){return k==='data-sliding-demo';}
};
const status=()=>node.getAttribute('visibility');
const leaves=[{id:'w0',a:50,b:1056,travel:0,nodes:[{}]},
  {id:'w1',a:1044,b:2050,travel:-994,nodes:[{}]},
  {id:'w2',a:2050,b:3056,travel:994,nodes:[{}]},
  {id:'w3',a:3044,b:4050,travel:0,nodes:[{}]}];
const active=selectMotionLeaves({system:'window',leaves,moving:leaves.slice(1,3),meshMoving:[]});
assert.deepEqual(active.map(x=>x.id),['w1','w2']);
windowMeetingSeams(svg,new Map());assert.equal(status(),undefined);
for(const n of [.1,50,994]) {
 windowMeetingSeams(svg,new Map([['w1',-n],['w2',n]]));
 assert.equal(status(),'hidden');
}
const opening=gaps(leaves,new Map([['w1',-994],['w2',994]]),50,4050);
assert.deepEqual(opening,[[1056,3044]]);
windowMeetingSeams(svg,new Map([['w1',-10]]));assert.equal(status(),'hidden');
windowMeetingSeams(svg,new Map([['w1',0],['w2',0]]));assert.equal(status(),undefined);
windowMeetingSeams(svg,new Map([['m4',250]]));assert.equal(status(),undefined); // mesh is independent
windowMeetingSeams(svg,new Map([['w2',100]]));scrub(svg);assert.equal(status(),undefined);
console.log('PASS: exact centre pair, clear gap, seam hidden throughout opening, closed and scrub restored; mesh-only leaves centre untouched.');
const sideLeaves=[0,1,2,3].map(i=>({id:'w'+i,a:i*1000,b:i*1000+1000,travel:(3-i)*1000,nodes:[{}]}));
const sideMoving=sideLeaves.filter(x=>x.travel);
const allSide=selectMotionLeaves({system:'window',stackFour:true,leaves:sideLeaves,moving:sideMoving,meshMoving:[]});
assert.equal(allSide.length,3);
assert.deepEqual(gaps(sideLeaves,new Map(allSide.map(x=>[x.id,x.travel])),0,4000),[[0,3000]]);
console.log('PASS: four independent tracks stack all three moving leaves to the final bay (75% clear).');
