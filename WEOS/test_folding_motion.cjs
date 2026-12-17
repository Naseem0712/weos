const assert=require('node:assert/strict');
const {foldingPose}=require('./website/cutlist-slide-demo.js');
function fixture(l,r){
  return {l:0,r:(l+r)*100,moving:Array.from({length:l+r},(_,i)=>({a:i*100,b:(i+1)*100,bank:i<l?'L':'R'}))};
}
const compare=(a,b)=>assert(Math.abs(a-b)<1e-6);
for(const [l,r] of [[2,2],[3,1],[0,3],[3,0]]){
  const info=fixture(l,r), closed=foldingPose(info,0), mid=foldingPose(info,.5), open=foldingPose(info,1);
  compare(closed.leftEdge,closed.rightEdge);
  compare(open.leftEdge,l*10);
  compare(open.rightEdge,info.r-r*10);
  assert(open.rightEdge-open.leftEdge>mid.rightEdge-mid.leftEdge);
  for(const plan of open.plans) {
    for(let i=1;i<plan.length;i++) compare(Math.hypot(plan[i][0]-plan[i-1][0],plan[i][1]-plan[i-1][1]),100);
  }
  if(l) compare(open.plans[0][0][0],info.l);
  if(r) compare(open.plans.at(-1)[0][0],info.r);
}
console.log('PASS folding bank pivots, equal hinge distances and left/right travel.');
