const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const vm = require('node:vm');
const source = readFileSync(require('node:path').join(__dirname, 'website/index.html'), 'utf8');
const ids = {
  lineMesh: { checked: false }, lineSystem: { value: 'sliding' },
  lineMeshShutters: { value: '0' }, meshHint: { textContent: '' },
  lineTrack: { value: '2', options: ['2','2.5','3','4'].map(value=>({value})), dataset: {} }
};
let mode = 'standard';
const c = vm.createContext({
  $: id => ids[id], currentMeshType: () => mode,
  isAddonMeshType: type=>['rolling','collapsible'].includes(type),
  applyMeshAddonVisibility: () => {},
});
vm.runInContext(source.slice(source.indexOf('function applyMeshTrackRules() {'), source.indexOf('function parseNumList(')), c);
const apply = ()=>c.applyMeshTrackRules();
apply(); assert.equal(ids.lineTrack.value,'2'); // stale count alone cannot enable the UI
ids.lineMesh.checked = true;
apply(); assert.equal(ids.lineTrack.value,'3'); assert.equal(ids.lineMeshShutters.value,'1');
ids.lineMeshShutters.value='2';apply();assert.equal(ids.lineMeshShutters.value,'2');
ids.lineMesh.checked=false;apply(); assert.equal(ids.lineTrack.value,'2');
ids.lineMesh.checked=true;apply();assert.equal(ids.lineTrack.value,'3');
mode='rolling';apply();assert.equal(ids.lineTrack.value,'2');
ids.lineTrack.value='4';mode='standard';apply();ids.lineMesh.checked=false;apply();assert.equal(ids.lineTrack.value,'4');
ids.lineTrack.value='2';ids.lineTrack.options=[{value:'2'}];ids.lineMesh.checked=true;apply();
assert.equal(ids.lineTrack.value,'2');assert.match(ids.meshHint.textContent,/No mesh track/);
console.log('Existing V1 mesh checkbox and track controls passed.');
