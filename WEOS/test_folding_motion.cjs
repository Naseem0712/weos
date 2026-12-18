const assert=require('node:assert/strict');
const {foldingPose,foldingElevationMatrix}=require('./website/cutlist-slide-demo.js');
function fixture(l,r){
  return {l:0,r:(l+r)*100,moving:Array.from({length:l+r},(_,i)=>({a:i*100,b:(i+1)*100,bank:i<l?'L':'R'}))};
}
const compare=(a,b)=>assert(Math.abs(a-b)<1e-6);
for(const [l,r] of [[2,2],[3,1],[0,3],[3,0],[1,1],[1,2]]){
  const info=fixture(l,r), closed=foldingPose(info,0), mid=foldingPose(info,.5), open=foldingPose(info,1);
  compare(closed.leftEdge,closed.rightEdge);
  compare(open.leftEdge,l*10);
  compare(open.rightEdge,info.r-r*10);
  assert(open.rightEdge-open.leftEdge>mid.rightEdge-mid.leftEdge);
  for(const plan of open.plans) {
    for(let i=1;i<plan.length;i++) compare(Math.hypot(plan[i][0]-plan[i-1][0],plan[i][1]-plan[i-1][1]),100);
  }
  const sx=m=>75+m*.8, project=(m,x)=>[m[0]*x+m[4], m[1]*x+m[5]];
  closed.poses.forEach(p=>foldingElevationMatrix(p,75,.8).forEach((v,i)=>compare(v,[1,0,0,1,0,0][i])));
  for(const bank of ['L','R']){
    const group=open.poses.filter(p=>p.leaf.bank===bank).sort((a,b)=>a.leaf.a-b.leaf.a);
    for(const p of group) assert(Math.abs(foldingElevationMatrix(p,75,.8)[1])>.05);
    for(let i=1;i<group.length;i++){
      const p=group[i-1],q=group[i], u=project(foldingElevationMatrix(p,75,.8),sx(p.leaf.b)),
      v=project(foldingElevationMatrix(q,75,.8),sx(q.leaf.a));
      compare(u[0],v[0]); compare(u[1],v[1]);
    }
  }
  if(l) compare(open.plans[0][0][0],info.l);
  if(r) compare(open.plans.at(-1)[0][0],info.r);
}
console.log('PASS folding bank pivots, equal hinge distances and left/right travel.');
