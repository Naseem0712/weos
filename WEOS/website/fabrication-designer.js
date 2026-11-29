'use strict';

const el = id => document.getElementById(id);
const project = new URLSearchParams(location.search).get('project');
const base = '/api/projects/' + encodeURIComponent(project || '') + '/fabrication';
const field = (root, name) => root.querySelector('[name="' + name + '"]');
const value = (root, name) => field(root, name).value;
const set = (root, name, val) => { field(root, name).value = val ?? ''; };
const list = (root, selector) => [...root.querySelectorAll(selector)];
let busy = false;
let dirty = false;
let previewTimer;
let previewPending = false;

function profileInput(name, required = true) {
  return '<input name="' + name + '" list="profiles" autocomplete="off"' + (required ? ' required' : '') + '>';
}
function numberInput(name, extra = '') {
  return '<input name="' + name + '" type="number" step="any" ' + extra + '>';
}
function button(label, cls) {
  return '<button type="button" class="' + cls + '">' + label + '</button>';
}
function jointSelector(name) {
  return '<select name="' + name + '"><option value="butt">90° butt</option><option value="mitre">45° mitre</option></select>';
}
function setStatus(message, isError = false) {
  el('status').textContent = message;
  el('status').classList.toggle('error', isError);
}

async function request(path, method = 'GET', payload) {
  const token = sessionStorage.getItem('weos.workspaceSession') || localStorage.getItem('weos.workspaceSession') || '';
  const headers = {'X-WEOS-Session': token};
  if (payload) headers['Content-Type'] = 'application/json';
  const response = await fetch(path, {method, headers, body: payload ? JSON.stringify(payload) : undefined});
  const result = await response.json();
  if (!response.ok) {
    const detail = Array.isArray(result.detail) ? (result.detail[0] || {}).msg : result.detail;
    throw new Error(detail || 'The fabrication request failed.');
  }
  return result;
}

function removeRow(row, minimum) {
  if (row.parentElement.children.length <= minimum) {
    setStatus('Keep at least one row here.', true);
    return;
  }
  row.remove();
  markDirty();
}
function markDirty() {
  dirty = true;
  el('drawings').replaceChildren();
  el('warnings').replaceChildren();
  el('report').hidden = true;
  setStatus('Measurements changed. Updating the canvas when inputs are complete.');
  clearTimeout(previewTimer);
  previewTimer = setTimeout(() => {
    if (busy) previewPending = true;
    else if (el('designer').checkValidity()) calculate(false);
  }, 650);
}

function addSlot(host, values = {}) {
  const slot = document.createElement('div');
  slot.className = 'fields slot';
  slot.innerHTML = '<label class="wide">Louver profile' + profileInput('profile') + '</label>' +
      '<label>Gap after (mm)' + numberInput('gap', 'required min="0" max="1000"') + '</label>' +
      button('Remove', 'remove');
  set(slot, 'profile', values.profile);
  set(slot, 'gap', values.gap ?? 25);
  slot.querySelector('.remove').onclick = () => removeRow(slot, 1);
  host.append(slot);
}
function addPanel(host, values = {}) {
  const panel = document.createElement('fieldset');
  panel.className = 'pane panel';
  panel.innerHTML = '<legend>Compartment</legend><div class="fields">' +
      '<label>Clear height (mm)' + numberInput('panelHeight', 'min="0.01" placeholder="Auto"') + '</label>' +
      '<label>Direction<select name="direction"><option value="vertical">Vertical</option><option value="horizontal">Horizontal</option><option value="diagonal">Diagonal 45°</option></select></label>' +
      '<label>Gap rule<select name="spacing"><option value="equal">Equal, fixed edges</option><option value="proportional">Proportional, fixed edges</option><option value="fixed">Fixed target gaps</option></select></label>' +
      button('Remove compartment', 'remove') + '</div><div class="slots"></div>' + button('Add pattern profile','add-slot');
  set(panel, 'panelHeight', values.height);
  set(panel, 'direction', values.direction || 'vertical');
  set(panel, 'spacing', values.spacing || 'equal');
  const slots = panel.querySelector('.slots');
  (values.slots || [{}]).forEach(slot => addSlot(slots, slot));
  panel.querySelector('.remove').onclick = () => removeRow(panel, 1);
  panel.querySelector('.add-slot').onclick = () => { addSlot(slots); markDirty(); };
  host.append(panel);
}
function addProduct(values = {}) {
  const card = document.createElement('section');
  card.className = 'card product';
  card.innerHTML = '<div class="top"><h2>Measured product</h2>' + button('Remove product','remove-product') + '</div>' +
      '<div class="fields"><label class="wide">Product name<input name="productName" maxlength="100" placeholder="e.g. Folding gate"></label>' +
      '<label>Width' + numberInput('width', 'min="0.001" required') + '</label><label>Height' + numberInput('height', 'min="0.001" required') + '</label>' +
      '<label>Unit<select name="unit"><option value="mm">Millimetres</option><option value="in">Inches</option><option value="ft">Feet</option></select></label>' +
      '<label>Quantity<input name="qty" type="number" step="1" min="1" max="500" required></label></div>' +
      '<fieldset class="pane"><legend>Chokhat and frame</legend><div class="fields">' +
      '<label class="wide">Chokhat profile (optional)' + profileInput('chokhat', false) + '</label><label>Chokhat joints' + jointSelector('chokhatJoint') + '</label>' +
      '<label>Fit clearance per side (mm)' + numberInput('clearance', 'min="0" max="100"') + '</label></div>' +
      '<div class="fields"><label class="wide">Outer frame profile' + profileInput('frame') + '</label><label>Frame joints' + jointSelector('frameJoint') + '</label>' +
      '<label class="wide">Horizontal divider profile' + profileInput('divider', false) + '</label></div></fieldset>' +
      '<div class="fields"><label>Finish<input name="finish" maxlength="80"></label><label>Colour<input name="colour" maxlength="80"></label></div>' +
      '<p class="muted">Compartments are ordered top to bottom. Leave one height blank to use the remaining clear space.</p>' +
      '<div class="panels"></div>' + button('Add compartment','add-panel');
  set(card, 'productName', values.name);
  set(card, 'width', values.width);
  set(card, 'height', values.height);
  set(card, 'qty', values.qty ?? 1);
  set(card, 'clearance', values.fitClearance ?? 0);
  set(card, 'chokhat', values.chokhat?.profile);
  set(card, 'chokhatJoint', values.chokhat?.joint || 'butt');
  set(card, 'frame', values.frame?.profile);
  set(card, 'frameJoint', values.frame?.joint || 'butt');
  set(card, 'divider', values.divider);
  set(card, 'finish', values.finish);
  set(card, 'colour', values.colour);
  const panels = card.querySelector('.panels');
  (values.panels || [{}]).forEach(panel => addPanel(panels, panel));
  card.querySelector('.remove-product').onclick = () => removeRow(card, 1);
  card.querySelector('.add-panel').onclick = () => { addPanel(panels); markDirty(); };
  el('products').append(card);
}
function addStock(profile = '', lengths = []) {
  const row = document.createElement('div');
  row.className = 'fields slot stock-row';
  row.innerHTML = '<label class="wide">Profile' + profileInput('stockProfile') + '</label>' +
      '<label class="wide">Stock lengths (mm)<input name="lengths" placeholder="3657.6, 4876.8, 6096" required></label>' +
      button('Remove', 'remove');
  set(row, 'stockProfile', profile);
  set(row, 'lengths', lengths.join(', '));
  row.querySelector('.remove').onclick = () => removeRow(row, 0);
  el('stock').append(row);
}
function collect() {
  const supplierStock = Object.create(null);
  list(el('stock'), '.stock-row').forEach(row => {
    const profile = value(row, 'stockProfile').trim();
    const lengths = value(row, 'lengths').split(',').map(part => Number(part.trim()));
    if (!profile || lengths.some(length => !Number.isFinite(length) || length <= 0)) {
      throw new Error('Enter valid supplier stock lengths in millimetres.');
    }
    if (Object.hasOwn(supplierStock, profile)) throw new Error('Enter stock lengths once per profile.');
    supplierStock[profile] = lengths;
  });
  const products = list(el('products'), '.product').map(card => {
    const factor = {mm: 1, in: 25.4, ft: 304.8}[value(card, 'unit')];
    return {
      name: value(card,'productName'), width: Number(value(card,'width')) * factor,
      height: Number(value(card,'height')) * factor, qty: Number(value(card,'qty')),
      finish: value(card,'finish').trim(), colour: value(card,'colour').trim(),
      chokhat: value(card,'chokhat').trim() ? {profile:value(card,'chokhat').trim(), joint:value(card,'chokhatJoint')} : null,
      frame: {profile: value(card,'frame').trim(), joint:value(card,'frameJoint')},
      fitClearance: Number(value(card,'clearance')), divider: value(card,'divider').trim(),
      panels: list(card,'.panel').map(panel => ({
        height: value(panel,'panelHeight') ? Number(value(panel,'panelHeight')) : null,
        direction: value(panel,'direction'), spacing: value(panel,'spacing'),
        slots: list(panel,'.slot').map(slot => ({profile:value(slot,'profile').trim(), gap:Number(value(slot,'gap'))})),
      })),
    };
  });
  return {products, supplierStock, kerf:Number(el('kerf').value), trim:Number(el('trim').value)};
}
async function calculate(save) {
  if (busy || !project || !el('designer').reportValidity()) return;
  clearTimeout(previewTimer);
  busy = true;
  el('preview').disabled = el('save').disabled = true;
  setStatus(save ? 'Saving measured design…' : 'Updating canvas…');
  try {
    const payload = collect();
    const result = await request(base + (save ? '/design' : '/design/preview'), save ? 'PUT' : 'POST', payload);
    if (JSON.stringify(collect()) !== JSON.stringify(payload)) {
      markDirty();
      return;
    }
    el('drawings').innerHTML = result.drawings.join('');
    el('warnings').replaceChildren(...result.warnings.map(message => {
      const li = document.createElement('li');
      li.textContent = message;
      return li;
    }));
    setStatus((save ? 'Measured design saved' : 'Preview') + ' · ' + result.cutCount + ' cuts · ' + result.barCount + ' stock bars · ' + result.offcutCount + ' warehouse offcuts proposed');
    if (save) { dirty = false; el('report').hidden = false; }
  } catch (error) {
    setStatus(error.message, true);
  } finally {
    busy = false;
    el('preview').disabled = el('save').disabled = false;
    if (previewPending) {
      previewPending = false;
      if (el('designer').checkValidity()) calculate(false);
    }
  }
}

async function setup() {
  el('report').href = base;
  if (!project) {
    setStatus('Open a project from the WeOS cart first.', true);
    el('addProduct').disabled = el('preview').disabled = el('save').disabled = true;
    return;
  }
  try {
    const [catalogue, job] = await Promise.all([request('/api/structural/sections'), request(base + '/design')]);
    el('profiles').replaceChildren(...catalogue.sections.map(profile => {
      const option = document.createElement('option');
      option.value = profile.sectionId;
      option.label = [profile.name, profile.code, profile.material].filter(Boolean).join(' · ');
      return option;
    }));
    el('job').textContent = (job.project || project) + ' · Workshop measurements separate from quotation';
    const saved = job.design;
    (saved?.products || [{}]).forEach(addProduct);
    Object.entries(saved?.supplierStock || {}).forEach(([profile, lengths]) => addStock(profile, lengths));
    if (saved) {
      el('kerf').value = saved.kerf;
      el('trim').value = saved.trim;
      el('report').hidden = false;
      setStatus('Saved measurements loaded. Preview to refresh the canvas.');
    }
  } catch (error) {
    setStatus(error.message, true);
  }
}
el('offcut').onsubmit = async event => {
  event.preventDefault();
  if (!project) return;
  const form = event.currentTarget;
  const submit = form.querySelector('button');
  submit.disabled = true;
  try {
    const payload = Object.fromEntries(new FormData(form));
    payload.length = Number(payload.length);
    await request(base + '/offcuts', 'POST', payload);
    form.reset();
    setStatus('Offcut recorded. Save an unapproved design to include matching stock in its plan.');
  } catch (error) {
    setStatus(error.message, true);
  } finally {
    submit.disabled = false;
  }
};
el('designer').onsubmit = event => { event.preventDefault(); calculate(false); };
el('designer').oninput = markDirty;
el('save').onclick = () => calculate(true);
el('addProduct').onclick = () => { addProduct(); markDirty(); };
el('addStock').onclick = () => { addStock(); markDirty(); };
window.addEventListener('beforeunload', event => {
  if (dirty) { event.preventDefault(); event.returnValue = ''; }
});
setup();
