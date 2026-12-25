'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'website','room-view.js'),'utf8');
const a=source.indexOf('function roomOpeningBounds'), b=source.indexOf('async function exportPhoto');
const {roomOpeningBounds,roomPhotoLayout}=vm.runInNewContext(source.slice(a,b)+'\n({roomOpeningBounds,roomPhotoLayout})');
const measure=(text,size,bold)=>[...text].length*size*(bold?.63:.58);
const meta={title:'Telescopic 1+1',qty:3,areaSqft:25.833385,
 configuration:'1 fixed + 1 sliding',profile:'16 × 45 mm aluminium',glass:'8 mm clear toughened + 8 mm brown fluted glass on individually selected panes',
 finish:'Matt Black',hardware:'2 tracks · Top roller sliding kit · D-type pull handle',weight:'Unit weight: ≈ 58.99 kg · Total weight: ≈ 176.97 kg',
 visualNote:'Cloud hammered glass · extra clear · pattern zone A / Metalam Bronze woven sample · Pattern zone B (actual quote selections unchanged)'+ 'Z'.repeat(150)};
for(const [w,h] of [[1200,2000],[2000,2000],[7000,2100],[3200,2130],[1000,3048],[2438,2438]]){
 const s=Math.min(575/w,335/h),r=roomOpeningBounds(42,22,w*s,h*s);
 assert(r.x<42&&r.y<22&&r.x+r.width>42+w*s&&r.y+r.height>22+h*s);
 const p=roomPhotoLayout(r.width/r.height,w,h,'kitchen',1,meta,measure);
 assert.equal(p.photoX,p.paperW-p.photoX-p.width);
 assert(p.photoX>=p.pad && p.photoX/p.paperW>=.06-1/p.paperW);
 assert(p.photoX*p.factor>=60);
 assert(p.photoY>p.pad&&p.footerY>=p.photoY+p.height+p.pad);
 assert(Math.ceil(p.paperW*p.factor)<=4800&&Math.ceil(p.paperH*p.factor)<=4800);
 assert(Math.ceil(p.paperW*p.factor)*Math.ceil(p.paperH*p.factor)<15*1024*1024);
 assert(p.width/p.height-r.width/r.height<.01);
 for(const row of p.rows)for(const line of row.lines)assert(measure(line,p.font,false)<=p.valueWidth+1);
 assert(p.rows.some(x=>x.label==='Area and quantity'&&x.lines.join(' ').includes('77.5 sq.ft total')));
 assert(p.rows.some(x=>x.label==='Preview-only comparison'&&x.lines.join(' ').includes('actual quote selections unchanged')));
 assert(p.rows.some(x=>x.label==='Weight'));
 assert(p.summary.join(' ').includes('Qty 3'));
 const lastY=p.footerY+p.sectionHeight+p.rows.reduce((sum,row)=>sum+row.lines.length*p.rowHeight+p.rowGap,0)+p.note.length*p.rowHeight;
 assert(lastY<=p.paperH-p.pad+1);
 console.log(w+'×'+h+' => '+Math.ceil(p.paperW*p.factor)+'×'+Math.ceil(p.paperH*p.factor)+' px; product '+Math.round(p.width*p.factor)+'×'+Math.round(p.height*p.factor));
}
console.log('6 photo layout cases passed');
