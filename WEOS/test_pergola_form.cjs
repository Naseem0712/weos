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
  assert.match(html, /options: ln\.system === 'pergola' \? ln\.options : null/);
  assert.match(html, /restorePergolaConfig\(ln\.options\?\.pergola\)/);
  console.log('Pergola catalogue, field restore, roof mode and live redraw wiring verified.');
})().catch(e=>{console.error(e);process.exitCode=1;});
