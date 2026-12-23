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
test('manual gate rates convert units without changing the line amount',()=>{
  const block=source.slice(source.indexOf('function changeGateSaleUnit'),source.indexOf('function fabricatedSaleUnitLabel'));
  const ctx=vm.createContext({});
  vm.runInContext(block,ctx);
  const q={qty:2,areaSft:20,commercial:{saleUnit:'opening',unitWeightKg:50}};
  assert.equal(ctx.changeGateSaleUnit(q,'kg','3000'),'60');
  assert.equal(ctx.changeGateSaleUnit(q,'sqft','60','kg'),'150');
  assert.equal(ctx.changeGateSaleUnit(q,'opening','150','sqft'),'3000');
  assert.equal(ctx.changeGateSaleUnit(q,'kg',''),'');
});

test('export freezes current canvas and keeps white background and current pose',()=>{
  assert.match(source,/cleanCanvasSvg\(svg,dims,true,true\)/);
  assert.match(source,/if \(!preservePose\) window.CutListSlideDemo\?\.scrub\(svg\)/);
  assert.match(source,/const snapshot=designImageSnapshot/);
  assert.match(source,/alpha:false/);
  assert.match(source,/ctx.fillStyle='#fff';ctx.fillRect\(0,0,canvas.width,canvas.height\)/);
  assert.match(source,/make\('rect',\{width,height:outH,fill:'#fff'\}\)/);
  assert.doesNotMatch(source,/quoteMoreDesign',\['btnPowderPalette','btnPrevDownload'/);
});
