'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(__dirname+'/website/index.html','utf8');
const start = source.indexOf('function bindSellingRateEntry(input)');
const end = source.indexOf("bindSellingRateEntry($('lineSellRate'));", start);
assert.ok(start >= 0 && end > start);
const document = {activeElement:null};
const handlers = new Map();
const input = {
  value:'944.2', selectionStart:5, selectionEnd:5,
  addEventListener(name, fn) { handlers.set(name, fn); },
  select() { this.selectionStart = 0; this.selectionEnd = this.value.length; }
};
const ctx = vm.createContext({document, input});
vm.runInContext(source.slice(start,end)+'\nbindSellingRateEntry(input);',ctx);
const fire = (name, options={}) => {
  const event={...options, prevented:false, stopped:false,
    preventDefault(){this.prevented=true;},stopImmediatePropagation(){this.stopped=true;}};
  handlers.get(name)?.(event);
  return event;
};
// Opening the field preserves the calculated rate. The first actual
// typing replaces all digits, but later touches may place the caret.
fire('pointerdown');
document.activeElement=input;
fire('focus');
assert.equal(input.value,'944.2');
assert.deepEqual([input.selectionStart,input.selectionEnd],[0,5]);
input.selectionStart=input.selectionEnd=3; // mobile click's default caret placement
fire('click');
assert.deepEqual([input.selectionStart,input.selectionEnd],[0,5]);
assert.equal(fire('beforeinput',{inputType:'insertText',data:'8'}).prevented,false);
input.value='8'; input.selectionStart=input.selectionEnd=1;fire('input');
fire('pointerdown');fire('click');
assert.deepEqual([input.selectionStart,input.selectionEnd],[1,1]);
assert.equal(fire('beforeinput',{inputType:'insertText',data:'.'}).prevented,false);
input.value='8.'; input.selectionStart=input.selectionEnd=2;fire('input');
assert.equal(fire('beforeinput',{inputType:'insertText',data:'5'}).prevented,false);
input.value='8.5'; input.selectionStart=input.selectionEnd=3;fire('input');
assert.equal(input.value,'8.5');
assert.equal(fire('beforeinput',{inputType:'insertText',data:'x'}).prevented,true);
input.value='8.5xyz';assert.equal(fire('input').stopped,true);assert.equal(input.value,'8.5');
document.activeElement=null;fire('blur');
input.value='1234';input.selectionStart=input.selectionEnd=4;fire('focus');
assert.deepEqual([input.selectionStart,input.selectionEnd],[0,4]);
assert.match(source, /id="lineSellRate" type="text" inputmode="decimal"/);
assert.match(source, /if \(id === 'lineSellRate' && \$\('lineProfitPct'\)\) \$\('lineProfitPct'\).value = ''/);
console.log('PASS: computed rate preserved, first touch replaces, second touch edits, decimal and invalid entry safe');
