const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync(__dirname + '/website/index.html', 'utf8');
const a = html.indexOf('let ongoingProductLoad;');
const b = html.indexOf('/** Populate #lineGlass', a);
const start = html.slice(a,b);
let gst = 'START', token = 'ONE';
let events = [];
let hold = [];
const state = {lines:[], selectedLine:0};
const context = vm.createContext({
  savedCompanyGst:()=>gst, savedSessionToken:()=>token, state, $:()=>null,
  loadWindowServiceRates: async x=>{events.push(['rates',x]);},
  api:path=>new Promise(resolve=>{events.push([path,gst]);hold.push([path,gst,resolve]);}),
  renderCartSeriesOptions(){}, console,
});
vm.runInContext(start,context);
function supply(id) {
  const ready = hold.filter(([,g])=>g===id);
  hold=hold.filter(([,g])=>g!==id);
  for (const [path,g,resolve] of ready) resolve(path==='/api/products'?{products:[{id:g}]}:{series:[{id:g}]});
}
(async()=>{
  const first = context.loadProducts(), repeated = context.loadProducts();
  assert.equal(first,repeated);
  assert.deepEqual(events,[['/api/sections','START'],['/api/products','START'],['rates','START']]);
  gst='NEXT'; token='TWO';
  const takeover = context.loadProducts();
  assert.notEqual(takeover,first);
  supply('NEXT'); await takeover;
  supply('START'); await first;
  assert.deepEqual(state.products,[{id:'NEXT'}]);
  assert.deepEqual(state.series,[{id:'NEXT'}]);
  const nextRetry = context.loadProducts();
  assert.notEqual(nextRetry,takeover);
  supply('NEXT'); await nextRetry;
  assert.ok(html.includes('restoreCompanyWorkspace({loadCatalogue:false})'));
  console.log('Parallel product reads; one catalogue request per workspace at a time; stale sessions ignored.');
})().catch(e=>{console.error(e);process.exitCode=1;});
