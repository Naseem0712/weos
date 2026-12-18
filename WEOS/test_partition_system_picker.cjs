const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, 'website/index.html'), 'utf8');

const select = 'id="shPartition"';
assert.equal(source.split(select).length, 2, 'the System select must exist once');
const row = source.slice(source.indexOf('for="lineProductFamily"'), source.indexOf('id="wmWindowGallery"'));
assert.ok(row.indexOf('partitionSystemPicker') >= 0 && row.includes(select), 'System belongs next to Product family');
assert.ok(row.includes('for="shPartition">System</label>'), 'System keeps an accessible label');
assert.match(source, /#partitionSystemPicker\[hidden\]\{display:none!important\}/);
const showerPanel = source.slice(source.indexOf('id="showerTools"'), source.indexOf('id="shPartitionSetup"'));
assert.ok(!showerPanel.includes(select), 'do not show a second System picker in partition setup');

const el = {
  gateProductPicker: {}, partitionSystemPicker: {},
  lineProduct: { options: ['shower_partition'] }, wmWindowGallery: {}, partitionCanvasTools: {},
};
let world = 'shower';
const context = vm.createContext({
  $: id => el[id],
  selectedProductMeta: () => ({ id: 'demo' }),
  productWorldOf: () => world,
  syncFabricatedQuoteFields() {}, renderCartSeriesOptions() {}, syncPreviewRoomy() {},
  renderWindowUnitWeight() {}, savedSessionToken() {},
  state: {}, pendingWorkspacePrices: new Map(),
});
const start = source.indexOf('function applyProductWorld(');
const finish = source.indexOf('  const win =', start);
vm.runInContext(source.slice(start, finish) + '}', context);
function check(which, count, productHidden, systemHidden) {
  world = which;
  el.lineProduct.options = Array(count).fill('demo');
  context.applyProductWorld();
  assert.equal(el.gateProductPicker.hidden, productHidden, which);
  assert.equal(el.partitionSystemPicker.hidden, systemHidden, which);
}
check('shower', 1, true, false);
check('shower', 2, true, false);
check('window', 1, false, true);
check('gate', 1, true, true);
check('gate', 2, false, true);
check('railing', 1, false, true);
console.log('Glass Partition System replaces Product, with existing behavior preserved for other worlds.');
