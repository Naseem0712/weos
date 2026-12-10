const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const html = fs.readFileSync(path.join(__dirname, 'website/index.html'), 'utf8');
const start = html.indexOf('const pergolaRoles =');
const end = html.indexOf('function setSpecialProductToolMode(', start);
const fields = {};
const controls = [...html.slice(html.indexOf('<section id="pergolaTools"'), html.indexOf('</section>', html.indexOf('<section id="pergolaTools"')))
  .matchAll(/<(input|select)[^>]*data-pg="([^"]+)"[^>]*>/g)].map(([text,tag,key]) => ({
    dataset:{pg:key}, value:'', type:tag === 'select' ? 'select-one' : /type="number"/.test(text) ? 'number' : 'text',
    get valueAsNumber(){return Number(this.value);},
  }));
const control = key => controls.find(e => e.dataset.pg === key);
const call = {};
fields.pgLouverFields = {}; fields.pgSheetFields = {}; fields.pgReload = {}; fields.pgStatus = {};
fields.liveCost = {}; fields.pergolaTools = {querySelectorAll: () => controls, querySelector: () => control('roof'),
  addEventListener: (name, listener) => { call[name] = listener; }};
fields.pergolaSections = {set innerHTML(html) {
  this.markup = html;
  for(const [,k] of html.matchAll(/id="pgSection_([^"]+)"/g)) {
    const options = [...html.matchAll(/<option value="([^"]*)">/g)].map(([,value])=>({value}));
    fields['pgSection_'+k]={value:'',options,add(o){options.push(o);}};
    fields['pgRotate_'+k]={checked:false};
    fields['pgRow_'+k]={hidden:false};
  }
}};
const state = {pergolaPreview:'stale'};
let renders = 0;
const context = vm.createContext({
  $: id => fields[id], state, _previewGen:0, Option: class {constructor(text,value){Object.assign(this,{text,value});}},
  esc: s => String(s).replaceAll('<','&lt;'),
  api: async () => ({sections:[
    {sectionId:'MS',materialFamily:'iron',pickerLabel:'MS <100×100>'},
    {sectionId:'AL',materialFamily:'aluminium',pickerLabel:'Al 40×80'},
    {sectionId:'sheet',materialFamily:'aluminium',shape:'sheet'}
  ]}),
  setTimeout(fn){fn();},clearTimeout(){},designerWorld:()=> 'pergola',refreshPreview:()=>renders++
});
vm.runInContext(html.slice(start,end),context);
(async()=>{
  await context.loadPergolaSections();
  const old = {roof:'glass',postHeightMm:2700,coverRate:0,sections:{post:{id:'MS'},rafter:{id:'AL',rotate:true}}};
  context.restorePergolaConfig(old);
  const cfg = context.pergolaConfig();
  assert.equal(cfg.postHeightMm,2700);
  assert.equal(cfg.coverRate,0);
  assert.equal(cfg.sections.rafter.id,'AL');
  assert.equal(cfg.sections.rafter.rotate,true);
  assert.equal(fields.pgSheetFields.hidden,false);
  assert.equal(fields.pgRow_louver.hidden,true);
  assert.match(fields.pergolaSections.markup,/Iron \/ MS/);
  assert.doesNotMatch(fields.pergolaSections.markup,/value="sheet"/);
  control('roof').value = 'louvers';
  call.input();
  assert.equal(state.pergolaPreview,null);
  assert.equal(fields.pgSheetFields.hidden,true);
  assert.equal(fields.pgRow_louver.hidden,false);
  assert.equal(context._previewGen,1);
  assert.equal(renders,1);
  const field = (id, value='', digits=false) => fields[id] = {value,checked:false,
    options:[{value:'AL'},{value:'MS'}],add(option){this.options.push(option);},
    get valueAsNumber(){return digits && this.value !== '' ? Number(this.value) : NaN;}};
  fields.pgPostFields = {}; fields.pgSidesFields = {}; fields.pgGridFields = {}; fields.pgCrossFields = {};
  for (const k of ['xCount','zCount','insetLeftMm','insetRightMm','insetFrontMm','insetBackMm']) field('pgPost_'+k,'',true);
  field('pgCrossEnabled'); field('pgCrossSection'); field('pgCrossGap','',true);
  for (const edge of ['front','back','left','right']) {
    for (const prefix of ['pgEdgeMode_','pgEdgeDirection_','pgEdgeSection_','pgEdgeFields_']) field(prefix+edge);
    field('pgEdgeGap_'+edge,'',true);
  }
  const enhanced = {...old,posts:{xCount:3,zCount:2,insetLeftMm:150},
    roofGrid:{crossEnabled:true,crossSectionId:'AL',crossGapMm:120},
    sides:{front:{mode:'louvers',sectionId:'AL',direction:'vertical',gapMm:40},back:{mode:'wall'}}};
  context.restorePergolaConfig(enhanced);
  const next = context.pergolaConfig();
  assert.equal(next.posts.xCount,3);
  assert.equal(next.posts.insetLeftMm,150);
  assert.equal(next.roofGrid.crossGapMm,120);
  assert.equal(next.sides.front.sectionId,'AL');
  assert.equal(next.sides.front.gapMm,40);
  assert.equal(next.sides.back.mode,'wall');
  assert.equal(fields.pgEdgeFields_back.hidden,true);
  const countSet = {...enhanced,rafterDirection:'width',rafterLayoutMode:'count',rafterCount:0,
    roofGridLayoutMode:'count',roofGridCount:3};
  context.restorePergolaConfig(countSet);
  const counts = context.pergolaConfig();
  assert.equal(counts.rafterDirection,'width');
  assert.equal(counts.rafterCount,0);
  assert.equal(counts.rafterLayoutMode,'count');
  assert.equal(counts.roofGridLayoutMode,'count');
  assert.equal(counts.roofGridCount,3);
  assert.equal(counts.roofGridSpacingMm,undefined);
  fields.livePreview = {innerHTML:'', querySelector:()=>null};
  context.showPergolaFootprintPreview({width:4000,height:3000,options:{pergola:{postHeightMm:2500}}});
  assert.match(fields.livePreview.innerHTML,/data-preview-only="1"/);
  for (const v of [4000,3000,2500]) assert.match(fields.livePreview.innerHTML,new RegExp(v+' mm'));
  assert.doesNotMatch(fields.livePreview.innerHTML,/₹|catalogue|NaN/);
  assert.match(html, /options: ln\.system === 'pergola' \? ln\.options : null/);
  assert.match(html, /restorePergolaConfig\(ln\.options\?\.pergola\)/);
  console.log('Pergola catalogue, field restore, roof mode and live redraw wiring verified.');
})().catch(e=>{console.error(e);process.exitCode=1;});
