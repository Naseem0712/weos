'use strict';
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const listeners={}, pending=new Map(), pulses=[], animation=[];
let now=1000, ids=0, reduced=false, mobile=true, enabled=true;
const button={matches:()=>false,closest:s=>s.includes('aria-disabled')&&!enabled?button:null,
 animate:(frames,settings)=>animation.push(settings.duration)};
const base={closest:s=>s.startsWith('button')?button:null};
const document={hidden:false,addEventListener:(n,fn,o)=>{assert.equal(o?.passive??true,true);listeners[n]=fn}};
const navigator={maxTouchPoints:0,userActivation:{hasBeenActive:true},vibrate:ms=>pulses.push(ms)};
const window={matchMedia:x=>({get matches(){return x.includes('reduced')?reduced:mobile;}})};
vm.runInNewContext(fs.readFileSync(__dirname+'/website/cutlist-touch-feedback-v2.js','utf8'),{
 window,document,navigator,
 performance:{now:()=>now},setTimeout:fn=>{pending.set(++ids,fn);return ids;},clearTimeout:id=>pending.delete(id)
});
const click=(extra={})=>listeners.click({isTrusted:true,target:base,detail:1,pointerType:'touch',...extra});
const touch=(name,x,y)=>listeners[name]({isTrusted:true,target:base,touches:[{clientX:x,clientY:y}]});
function scrollSequence() {
 touch('touchstart',10,80);touch('touchmove',12,158);
 listeners.scroll({target:document});listeners.touchend({isTrusted:true});
 listeners.scroll({target:document});
 const timers=[...pending.values()]; pending.clear();timers.forEach(f=>f());
}
click();assert.deepEqual(pulses,[9]);assert.deepEqual(animation,[120]);
now+=150;click({isTrusted:false});click({pointerType:'mouse'});click({detail:0});
enabled=false;click();enabled=true;assert.deepEqual(pulses,[9]);
scrollSequence();assert.deepEqual(pulses,[9,6]);
now+=300;listeners.scroll({target:document});assert.deepEqual(pulses,[9,6]);
reduced=true;click();scrollSequence();assert.deepEqual(pulses,[9,6]);assert.deepEqual(animation,[120]);
reduced=false;mobile=false;click();assert.deepEqual(animation,[120]);
mobile=true;
const field={closest:selector=>selector.startsWith('textarea')?field:null};
const protectedField={closest:selector=>selector.startsWith('textarea')||selector.includes('one-time-code')?protectedField:null};
const input=(data={})=>listeners.input({isTrusted:true,inputType:'insertText',target:field,...data});
now+=300; input({target:protectedField}); input({isComposing:true}); input({inputType:'insertFromPaste'});
assert.deepEqual(pulses,[9,6]); input(); assert.deepEqual(pulses,[9,6,5]);
now+=160; window.CutListTouchFeedback.ready('pdf',1);assert.deepEqual(pulses,[9,6,5]);  // tap/typing just happened
now+=140; window.CutListTouchFeedback.ready('pdf',1);assert.deepEqual(pulses,[9,6,5,12]);
now+=250; window.CutListTouchFeedback.ready('pdf',1);assert.deepEqual(pulses,[9,6,5,12]);
now+=120001; window.CutListTouchFeedback.ready('pdf',2); assert.deepEqual(pulses,[9,6,5,12]);
delete navigator.vibrate;click();assert.deepEqual(pulses,[9,6,5,12]);assert.deepEqual(animation,[120,120]);
console.log('PASS: tactile only after trusted mobile input selection, one pulse per scroll, safe typing, delayed ready, no disabled/desktop/reduced-motion buzz, visual fallback.');
