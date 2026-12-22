import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

const html = fs.readFileSync(new URL('website/index.html', import.meta.url), 'utf8');
const source = html.slice(html.indexOf('function cgLayerValues()'), html.indexOf("if ($('btnRailNext'))", html.indexOf('function cgLayerValues()')));
assert.match(html, /id="cgGas"[^>]*><option value="air">Air<\/option><option value="argon">Argon<\/option>/);

const fields = {};
const messages = [];
const requests = [];
for (const id of ['cgMakeup', 'cgLayersRow', 'cgPvbWrap', 'cgGapWrap', 'cgGasWrap', 'cgG3Wrap', 'cgThk', 'cgG1', 'cgG2', 'cgGap', 'cgG3', 'cgPvb', 'cgRate', 'cgName', 'cgTuff', 'cgColour', 'cgGas', 'btnSaveGlass', 'customGlassBox']) {
  fields[id] = {value:'', style:{}, addEventListener(){}};
}
fields.cgMakeup.value = 'dgu';
fields.cgColour.value = 'clear';
fields.cgTuff.checked = true;
const context = vm.createContext({
  $: id => fields[id],
  toast: message => messages.push(message),
  api: async (route, {method,body}) => {
    requests.push(JSON.parse(JSON.stringify({route,method,body})));
    return {glass:{id:'glass_fixture',name:body.name}};
  },
  loadCartGlassOptions: async id => assert.equal(id,'glass_fixture'),
  refreshPreview(){},
});
vm.runInContext(source, context);
assert.equal(fields.cgGasWrap.style.display, '');
for (const [g1, gap, g2, gas, rate] of [
  [5,20,5,'air','340'], [5,18,5,'argon','410'], [6,16,6,'argon','410']
]) {
  fields.cgG1.value=String(g1);
  fields.cgGap.value=String(gap);
  fields.cgG2.value=String(g2);
  fields.cgGas.value=gas;
  fields.cgRate.value=rate;
  await fields.btnSaveGlass.onclick();
  const request = requests.at(-1);
  assert.equal(request.route,'/api/glass/library');
  assert.equal(request.method,'POST');
  assert.equal(request.body.overallMm,g1+gap+g2);
  assert.equal(request.body.fillGas,gas);
  assert.equal(request.body.argon,gas==='argon');
  assert.equal(request.body.glass1Mm,g1);
  assert.equal(request.body.glass2Mm,g2);
  assert.equal(request.body.airGapMm,gap);
  assert.equal(request.body.rate,Number(rate));
  assert.match(request.body.name,/DGU/);
}
fields.cgGap.value='';
await fields.btnSaveGlass.onclick();
assert.equal(requests.length,3);
assert.match(messages.at(-1),/Enter both glass thicknesses/);
fields.cgMakeup.value='single';
fields.cgRate.value='0';
vm.runInContext('syncCustomGlassLayersUi()',context);
assert.equal(fields.cgGasWrap.style.display,'none');
await fields.btnSaveGlass.onclick();
assert.equal(requests.length,3);
assert.match(messages.at(-1),/greater than zero/);
console.log('Custom DGU form PASS: exact layer and gas POST payloads, auto thickness, validation and conditional selector.');
