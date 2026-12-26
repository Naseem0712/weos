'use strict';
const assert=require('node:assert/strict');
const {isSliding,directionPath,selectMotionLeaves,hintDirection}=require('./website/cutlist-slide-demo.js');
for(const system of ['window','telescopic','gate'])assert(isSliding({system}));
for(const system of ['fold','pivot','fixed'])assert(!isSliding({system}));
assert(!isSliding(null));
assert.equal(directionPath(50,20,20,1),'M40 20H60M55 15L60 20L55 25');
assert.equal(directionPath(50,20,20,-1),'M60 20H40M45 15L40 20L45 25');
for(const travel of [-900,900]){
  const dir=Math.sign(travel);
  assert.equal(hintDirection(travel,false,false,false),dir);
  assert.equal(hintDirection(travel,true,true,true),dir);
  assert.equal(hintDirection(travel,true,true,false),-dir);
  assert.equal(hintDirection(travel,true,false,true),-dir);
  assert.equal(hintDirection(travel,true,false,false),dir);
  assert.equal(hintDirection(travel,false,true,true),dir);
}
const p={id:'w1',travel:-900}, q={id:'w2',travel:900}, mesh={id:'m3',travel:-900};
const info={system:'window',leaves:[{},p,q,{}],moving:[p,q],meshMoving:[mesh]};
assert.deepEqual(selectMotionLeaves(info),[p,q]);
assert.deepEqual(selectMotionLeaves(info,'m3'),[mesh]);
const fs=require('node:fs'),path=require('node:path');
const room=fs.readFileSync(path.join(__dirname,'website','room-view.js'),'utf8');
const index=fs.readFileSync(path.join(__dirname,'website','index.html'),'utf8');
const cad=fs.readFileSync(path.join(__dirname,'website','cutlist-slide-demo.js'),'utf8');
assert(!cad.includes('g.append(bg,path)'));
assert(!room.includes("hint.append(S('rect'"));
for(const src of [cad,room]){
  assert(src.includes("transform 240ms ease-in-out"));
  assert(src.includes("scaleX(-1)"));
}
assert(room.includes("travelDirection=Math.sign(end-progress)"));
assert(room.includes("travelDirection=0;updateDirectionHints()"));
assert(room.includes("svg.addEventListener('click',toggleDoors)"));
assert(room.includes("svg.addEventListener('keydown'"));
assert(!room.includes("data-room-play"));
assert(room.includes("title,desc,[data-room-slide-hint],[data-motion-direction]"));
assert(index.includes("[data-motion-direction],[data-room-slide-hint],.cad-profile-hit"));
console.log('PASS: directional glyph reverses, room direct/keyboard control, presentation-only cues excluded from exports, independent mesh retained.');
