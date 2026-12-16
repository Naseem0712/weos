'use strict';
const test=require('node:test'), assert=require('node:assert/strict'), fs=require('node:fs'), vm=require('node:vm');
const source=fs.readFileSync(__dirname+'/website/index.html','utf8');
test('drawing labels do not guess missing weight, and multiply known weight by quantity',()=>{
  const code=source.slice(source.indexOf('function drawingWeightText'),source.indexOf('function renderGateCanvasFacts'));
  const ctx=vm.createContext({});
  vm.runInContext(code,ctx);
  assert.equal(ctx.drawingWeightText({totalKg:17.275},3),'Unit weight: 17.27 kg · Total weight: 51.82 kg');
  assert.equal(ctx.drawingWeightText({knownSubtotalKg:17.278},3,'metal weight'),'Unit metal weight: ≥ 17.27 kg · Total metal weight: ≥ 51.83 kg');
  assert.equal(ctx.drawingWeightText({totalKg:null},3),'');
  assert.equal(ctx.drawingWeightText({totalKg:12},0),'');
});
test('gate size units round-trip and keep millimetres as the default',()=>{
  const code=source.slice(source.indexOf('function gateSizeUnit()'),source.indexOf('function syncGateUnitLabels'));
  const ctx=vm.createContext({$:()=>null});
  vm.runInContext(code,ctx);
  assert.equal(ctx.gateSizeUnit(),'mm');
  for (const unit of ['in','ft','mm']) {
    const transformed=Number((3962.4/ctx.gateToMm(1,unit)).toFixed(8));
    assert(Math.abs(ctx.gateToMm(transformed,unit)-3962.4)<0.00001);
  }
});
