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
const makeSelect = (initial='') => ({
  value:initial,options:[],parentElement:{insertBefore(){}},
  add(option){this.options.push(option);},
  replaceChildren(...children){this.options=children;this.value=children[0]?.value || '';},
});
const mockDocument = {
  createElement(){
    const widgets={material:makeSelect(),shape:makeSelect(),search:{value:''},result:{}};
    return {style:{},querySelector(selector){
      return selector === '[data-pg-result]' ? widgets.result : widgets[selector.match(/="(\w+)"/)?.[1]];
    }};
  },
};
fields.pergolaSections = {set innerHTML(html) {
  this.markup = html;
  for(const [,k] of html.matchAll(/id="pgSection_([^"]+)"/g)) {
    const options = [...html.matchAll(/<option value="([^"]*)">/g)].map(([,value])=>({value}));
    fields['pgSection_'+k]=makeSelect();
    fields['pgRotate_'+k]={checked:false};
    fields['pgRow_'+k]={hidden:false};
  }
}};
const state = {pergolaPreview:'stale'};
let renders = 0;
const context = vm.createContext({
  $: id => fields[id], state, document:mockDocument, _previewGen:0, Option: class {constructor(text,value){Object.assign(this,{text,value});}},
  esc: s => String(s).replaceAll('<','&lt;'),
  api: async () => ({sections:[
    {sectionId:'MS',materialFamily:'iron',shape:'hollow_sq',shapeLabel:'Square hollow',widthMm:100,heightMm:100,thicknessMm:3,pickerLabel:'MS <100×100×3>'},
    {sectionId:'MSXL',materialFamily:'iron',shape:'hollow_rect',widthMm:100,heightMm:1000,pickerLabel:'MS 100×1000'},
    {sectionId:'MSC',materialFamily:'iron',shape:'c_channel',widthMm:100,heightMm:50,pickerLabel:'MS C 100×50'},
    {sectionId:'AL',materialFamily:'aluminium',shape:'hollow_rect',widthMm:40,heightMm:80,pickerLabel:'Al 40×80'},
    {sectionId:'ALSQ',materialFamily:'aluminium',shape:'hollow_sq',widthMm:100,heightMm:100,pickerLabel:'Al 100×100'},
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
  assert.doesNotMatch(fields.pergolaSections.markup,/value="MS"|value="AL"|value="sheet"/);
  const pillar = fields.pgSection_post;
  const controlsFor = pillar._pergolaFilters;
  const material = controlsFor.querySelector('[data-pg-filter="material"]');
  const shape = controlsFor.querySelector('[data-pg-filter="shape"]');
  const size = controlsFor.querySelector('[data-pg-filter="search"]');
  assert.equal(material.value,'iron');
  assert.equal(shape.value,'hollow_sq');
  assert.deepEqual(pillar.options.map(o=>o.value),['','MS']);
  size.value = '100 x 100 x 3'; size.oninput();
  assert.deepEqual(pillar.options.map(o=>o.value),['','MS']);
  material.value='aluminium'; material.onchange();
  assert.equal(shape.value,'');
  size.value='100x100'; size.oninput();
  assert.deepEqual(pillar.options.filter(o=>!o.hidden).map(o=>o.value),['','ALSQ']);
  assert.equal(context.pergolaConfig().sections.post.id,'MS');
  pillar.value='ALSQ'; pillar.onchange();
  assert.equal(context.pergolaConfig().sections.post.id,'ALSQ');
  material.value='iron'; material.onchange();
  size.value='100×100'; size.oninput();
  assert.deepEqual(pillar.options.filter(o=>!o.hidden).map(o=>o.value),['','MS']);
  shape.value='c_channel'; shape.onchange();
  size.value='50x100'; size.oninput();
  assert.deepEqual(pillar.options.filter(o=>!o.hidden).map(o=>o.value),['','MSC']);
  call.input({target:{dataset:{pgFilter:'search'}}});
  assert.equal(renders,0);
  control('roof').value = 'louvers';
  call.input();
  assert.equal(state.pergolaPreview,null);
  assert.equal(fields.pgSheetFields.hidden,true);
  assert.equal(fields.pgRow_louver.hidden,false);
  assert.equal(context._previewGen,1);
  assert.equal(renders,1);
  const field = (id, value='', digits=false) => fields[id] = {value,checked:false,
    ...makeSelect(value),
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
