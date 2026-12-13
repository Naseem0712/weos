(() => {
  'use strict';
  const KEY = 'cutlist.offline.encrypted.v1';
  const GST = 'weos.activeCompanyGst', TOKEN = 'weos.workspaceSession', CART = 'weos.cart.v1';
  const AAD = new TextEncoder().encode('cutlist-offline-draft-v1');
  const LIFE = 24 * 60 * 60 * 1000;
  const $ = id => document.getElementById(id);
  let verified = null, parked = null, generation = 0, jobs = Promise.resolve(), captureRound = 0, recoveryBlocked = false;
  const equal = (a, b) => !!(a && b && a.gst === b.gst && a.token === b.token);
  const id = value => /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/.test(String(value || '')) ? String(value) : '';
  const number = v => Number.isFinite(Number(v)) ? Number(v) : 0;
  const validSize = v => Number(v) >= 1 && Number(v) <= 100000;
  const validQty = v => Number.isInteger(Number(v)) && Number(v) >= 1 && Number(v) <= 10000;
  const text = v => String(v || '').slice(0, 120);
  const localContext = () => {
    try {
      const gst = localStorage.getItem(GST) || '', token = localStorage.getItem(TOKEN) || '';
      const tabGst = sessionStorage.getItem(GST) || gst, tabToken = sessionStorage.getItem(TOKEN) || token;
      if (tabGst !== gst || tabToken !== token || !/^[A-Z0-9]{15}$/.test(gst) ||
          !/^(?:w2_[A-Za-z0-9_-]{43}|[A-Za-z0-9_-]{32})$/.test(token)) return null;
      return {gst, token};
    } catch (_) { return null; }
  };
  const encode = bytes => {
    let binary = '';
    for (const byte of bytes) binary += String.fromCharCode(byte);
    return btoa(binary);
  };
  const decode = value => Uint8Array.from(atob(value), c => c.charCodeAt(0));
  async function keyFor(ctx) {
    const bits = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(
      'cutlist-private-offline-v1:' + ctx.gst + ':' + ctx.token));
    return crypto.subtle.importKey('raw', bits, 'AES-GCM', false, ['encrypt', 'decrypt']);
  }
  async function readFor(ctx, verifiedRecovery = false) {
    if (!ctx || !crypto.subtle) return null;
    try {
      const raw = localStorage.getItem(KEY);
      if (!raw || raw.length > 1600000) return null;
      const stored = JSON.parse(raw);
      const key = await keyFor(ctx);
      const plain = await crypto.subtle.decrypt({
        name:'AES-GCM', iv:decode(stored.iv), additionalData:AAD,
      }, key, decode(stored.body));
      const draft = JSON.parse(new TextDecoder().decode(plain));
      if (!Number.isFinite(draft.verifiedAt) || draft.verifiedAt > Date.now() + 60000 ||
          (!verifiedRecovery && Date.now() - draft.verifiedAt > LIFE) || draft.workspace !== ctx.gst ||
          !Array.isArray(draft.lines) || !Array.isArray(draft.catalogue)) return null;
      return draft;
    } catch (_) { return null; }
  }
  async function writeFor(ctx, draft, allowed) {
    if (!ctx || !allowed() || !crypto.subtle) return false;
    const payload = new TextEncoder().encode(JSON.stringify(draft));
    if (payload.length > 1000000) return false;
    try {
      const key = await keyFor(ctx);
      const iv = crypto.getRandomValues(new Uint8Array(12));
      const body = new Uint8Array(await crypto.subtle.encrypt({name:'AES-GCM', iv, additionalData:AAD}, key, payload));
      if (!allowed() || !equal(localContext(), ctx)) return false;
      localStorage.setItem(KEY, JSON.stringify({iv:encode(iv), body:encode(body)}));
      return true;
    } catch (_) { return false; }
  }
  function clear() {
    generation++; captureRound++; verified = null; parked = null; recoveryBlocked = false;
    try { localStorage.removeItem(KEY); } catch (_) {}
  }
  function park() {
    parked = localContext() || parked;
    generation++; captureRound++; verified = null;
  }
  function queue(fn) {
    const task = jobs.then(fn);
    jobs = task.catch(() => {});
    return task;
  }
  function bindVerified(previous, next) {
    const actual = localContext();
    const prior = equal(previous, actual) && previous.gst === next.gst ? previous :
      (parked?.gst === next.gst ? parked : null);
    if ((previous?.gst && previous.gst !== next.gst) || (parked?.gst && parked.gst !== next.gst)) clear();
    parked = null;
    const tokenRound = ++generation;
    verified = {...next, at:Date.now()};
    // The caller verified the workspace on the server and then installs its
    // credential synchronously. Retain a pending draft across same-GST rotation.
    return queue(async () => {
      if (tokenRound !== generation || !equal(localContext(), next)) return;
      const priorDraft = await readFor(prior || next, true);
      if (tokenRound !== generation) return;
      // Only a newly server-verified same-workspace binding may recover an
      // expired encrypted draft. Never clobber unreadable ciphertext.
      if (!priorDraft) {
        recoveryBlocked = !!localStorage.getItem(KEY);
        return;
      }
      const unlocked = await writeFor(next, {...priorDraft, verifiedAt:verified.at}, () => tokenRound === generation);
      recoveryBlocked = !unlocked;
    });
  }
  function options(rows) {
    const result = new Map();
    for (const item of (Array.isArray(rows) ? rows : []).slice(0, 45)) {
      const key = id(typeof item === 'string' ? item : item?.id ?? item?.value);
      if (key && !result.has(key)) result.set(key, text(item?.label || item?.name || item?.display_label || key));
    }
    return [...result].map(([id, label]) => ({id,label}));
  }
  function design(line) {
    return {
      width:number(line.width), height:number(line.height), qty:number(line.qty ?? 1),
      glass:id(line.glass), colour:id(line.colour),
    };
  }
  function offlineCatalogue(products) {
    return products.slice(0, 300).flatMap((p) => {
      const product = id(p.id), system = id(p.system);
      if (!product || !['sliding','casement','fixed'].includes(system)) return [];
      return [{
        product, label:text(p.label || product), system, sectionSeries:id(p.sectionSeries),
        glassOptions:options(p.glassOptions), colourOptions:options(p.colourOptions),
      }];
    });
  }
  function capture({projectId, revision, lines, products, selectedLine}) {
    const ctx = localContext(), confirmed = verified;
    if (!equal(ctx, confirmed)) return Promise.resolve(false);
    const round = ++captureRound, turn = generation;
    const op = () => round === captureRound && turn === generation && equal(verified, ctx);
    const catalogue = offlineCatalogue(Array.isArray(products) ? products : []);
    const known = new Map(catalogue.map(p => [p.product,p]));
    const slim = (Array.isArray(lines) ? lines : []).slice(0, 500).flatMap((obj) => {
      if (!obj || obj.cancelled) return [];
      const lineId = id(obj.lineId), product = id(obj.product || obj.productId), base = design(obj);
      if (!lineId || !product || !validSize(base.width) || !validSize(base.height) || !validQty(base.qty)) return [];
      return [{
        lineId, product, system:id(obj.system), label:text(known.get(product)?.label || obj.displayName || product),
        base, values:{...base}, isNew:false,
      }];
    });
    const currentLine = id(lines?.[selectedLine]?.lineId);
    return queue(async () => {
      if (!op() || recoveryBlocked) return false;
      const old = await readFor(ctx);
      if (old?.dirty || !op() || (!old && localStorage.getItem(KEY))) return !!old;
      const saved = {
        workspace:ctx.gst, verifiedAt:confirmed.at, savedAt:Date.now(), dirty:false,
        projectId:id(projectId), revision:text(revision), lines:slim, catalogue, currentLine,
      };
      return writeFor(ctx, saved, op);
    });
  }
  async function read() {
    await jobs;
    const ctx = localContext();
    const data = await readFor(ctx);
    return equal(ctx, localContext()) ? data : null;
  }
  async function syncPayload(draft) {
    if (!draft?.dirty) return null;
    const creating = !draft.projectId;
    if (creating ? !(draft.offlineDraftId && draft.projectName) : !draft.revision) return null;
    const changes = draft.lines.filter(row => creating || row.isNew || JSON.stringify(row.values) !== JSON.stringify(row.base))
      .map(({lineId,product,isNew,base,values}) => ({lineId,product,isNew,base,values}));
    if (!changes.length) return null;
    const data = creating ? [draft.offlineDraftId,draft.projectName] : [draft.projectId,draft.revision];
    const digest = new Uint8Array(await crypto.subtle.digest('SHA-256',
      new TextEncoder().encode(JSON.stringify([draft.workspace,...data,changes]))));
    const hex = Array.from(digest.slice(0,16), n => n.toString(16).padStart(2,'0')).join('');
    const operationId = hex.replace(/^(........)(....)(....)(....)(............)$/, '$1-$2-$3-$4-$5');
    return creating ? {operationId,creating:true,offlineDraftId:draft.offlineDraftId,projectName:draft.projectName,changes}
                    : {operationId,baseRevision:draft.revision,changes};
  }
  async function consumeOperation(expected) {
    const ctx = localContext();
    const before = localStorage.getItem(KEY);
    const draft = await read();
    const payload = await syncPayload(draft);
    if (!equal(localContext(),ctx) || before !== localStorage.getItem(KEY) ||
        before == null || payload?.operationId !== expected) return false;
    captureRound++;
    localStorage.removeItem(KEY);
    return true;
  }
  async function serverReachable() {
    if (!navigator.onLine) return false;
    const ctrl = new AbortController(), timer = setTimeout(() => ctrl.abort(),3500);
    try {
      const result = await fetch('/health',{credentials:'omit',cache:'no-store',redirect:'error',signal:ctrl.signal});
      return result.ok && (await result.json()).status === 'ok';
    } catch (_) { return false; }
    finally {clearTimeout(timer);}
  }
  async function ready() {
    if (!navigator.serviceWorker || !window.isSecureContext) return false;
    try {
      const reg = await navigator.serviceWorker.register('/cutlist-push-sw.js', {scope:'/', updateViaCache:'none'});
      const active = reg.active || (await Promise.race([
        navigator.serviceWorker.ready, new Promise(resolve => setTimeout(() => resolve(null), 5000)),
      ]))?.active;
      if (!active) return false;
      return await new Promise(resolve => {
        const channel = new MessageChannel();
        const timer = setTimeout(() => { channel.port1.close(); resolve(false); }, 4500);
        channel.port1.onmessage = event => {
          clearTimeout(timer); channel.port1.close(); resolve(event.data?.ready === true);
        };
        active.postMessage({type:'cutlist-offline-ready'}, [channel.port2]);
      });
    } catch (_) { return false; }
  }

  window.CutListOffline = {clear, park, bindVerified, capture, read, isRecoveryBlocked:()=>recoveryBlocked, syncPayload, consumeOperation, serverReachable, ready, design};
  if (!document.documentElement.hasAttribute('data-cutlist-offline')) return;
  const fmt = new Intl.NumberFormat(undefined, {maximumFractionDigits:3});
  function paintArea() {
    const output = $('offlineArea');
    const w = Number($('offlineWidth').value), h = Number($('offlineHeight').value), q = Number($('offlineQty').value);
    if (!active || !validSize(w) || !validSize(h) || !validQty(q)) { output.textContent = ''; return; }
    const unit = w*h/92903.04;
    output.textContent = 'Rectangular area: ' + fmt.format(unit) + ' sq ft per unit · ' +
      fmt.format(unit*q) + ' sq ft for ' + q + '. Not a glass or cutting size.';
  }
  for (const id of ['offlineWidth', 'offlineHeight', 'offlineQty'])
    $(id).addEventListener('input', paintArea);
  const notice = $('offlineNotice'), form = $('offlineForm'), select = $('offlineRows'), productSelect = $('offlineProducts');
  let opened, openedContext, active, pending = false, testingConnection = false, launched = false;
  const say = message => { notice.textContent = message; };
  function removeDeviceDraft() {
    clear();
    history.replaceState({}, '', location.href);
    for (const store of [localStorage, sessionStorage]) {
      for (const key of [TOKEN,GST,CART,'cutlist.push.opted-in']) { try { store.removeItem(key); } catch (_) {} }
    }
    void navigator.clearAppBadge?.().catch(() => {});
    void navigator.serviceWorker?.getRegistration('/')
      .then(reg => reg?.pushManager?.getSubscription())
      .then(sub => sub?.unsubscribe())
      .catch(() => {}); // Offline device cleanup is best-effort; server grant isn't revoked here.
    opened = null;
    active = null;
    $('offlineWork').hidden = true;
    say('Signed out on this device and removed the local draft. Connect to sign in again.');
  }
  $('offlineClearDevice').onclick = () => {
    if (confirm('Sign out and remove the draft saved on this device?')) removeDeviceDraft();
  };
  window.addEventListener('storage', event => {
    if (![GST,TOKEN,KEY,null].includes(event.key)) return;
    if (!equal(openedContext, localContext())) {
      opened = null; active = null; $('offlineWork').hidden = true;
      say('The workspace on this device changed. Connect and open the correct workspace.');
    }
  });
  function formValues() {
    return {width:number($('offlineWidth').value), height:number($('offlineHeight').value),
      qty:number($('offlineQty').value), glass:id($('offlineGlass').value), colour:id($('offlineColour').value)};
  }
  const nameInput = $('offlineProjectName');
  const namedInputChanged = () => !!opened && !opened.projectId &&
    nameInput.value.trim() !== (opened.projectName || '');
  const isUnsaved = () => namedInputChanged() || (!!active && JSON.stringify(formValues()) !== JSON.stringify(active.values));
  const leaveOkay = () => !pending && (!isUnsaved() || confirm(
    'This item has unsaved changes. Leave without keeping them on this device?'));
  form.addEventListener('input', () => {
    if (isUnsaved()) say('Unsaved edits. Choose Keep edits on this device before leaving this item.');
  });
  nameInput.addEventListener('input', () => say('Keep a specific project name to create this new draft when connected.'));
  $('offlineReview').addEventListener('click', event => { if (!leaveOkay()) event.preventDefault(); });
  async function returnWhenConnected() {
    if (testingConnection || launched || !navigator.onLine ||
        new URL(location.href).searchParams.has('offlineHold')) return;
    testingConnection = true;
    try {
      if (!(await serverReachable()) || pending) return;
      if (isUnsaved()) {
        say('Connection restored. Keep the edits you are typing to return and sync automatically.'); return;
      }
      launched = true;
      location.replace('/?offlineDraft=1');
    } finally { testingConnection = false; }
  }
  window.addEventListener('online', returnWhenConnected);
  window.addEventListener('focus', returnWhenConnected);
  setInterval(returnWhenConnected, 12000);
  window.addEventListener('beforeunload', event => {
    if (isUnsaved() && !pending) { event.preventDefault(); event.returnValue = ''; }
  });
  function syncPosition() {
    const index = active ? opened?.lines.indexOf(active) : 0;
    history.replaceState({cutlistOfflineRow:Math.max(0,index),cutlistOfflineY:Math.round(window.scrollY)}, '', location.href);
  }
  window.addEventListener('pagehide', syncPosition);
  function choice(select, choices, current) {
    const all = current && !choices.some(x => x.id === current) ? [{id:current,label:current},...choices] : choices;
    select.replaceChildren(new Option('Keep existing / choose online', ''), ...all.map(x => new Option(x.label,x.id)));
    select.value = current || '';
  }
  function render(preferred = '') {
    if (!opened) return;
    $('offlineWork').hidden = false;
    $('offlineNameBox').hidden = !!opened.projectId;
    nameInput.value = opened.projectName || '';
    select.replaceChildren(...opened.lines.map((line,i) => new Option(`${i+1}. ${line.label}${line.isNew ? ' (new local)' : ''}`,line.lineId)));
    const cat = opened.catalogue;
    productSelect.replaceChildren(...cat.map(x => new Option(x.label,x.product)));
    $('offlineAddArea').hidden = !cat.length;
    active = opened.lines.find(row => row.lineId === preferred) || opened.lines[0];
    form.hidden = !active;
    if (!active) return;
    select.value = active.lineId;
    $('offlineItemName').textContent = active.label;
    $('offlineWidth').value = String(active.values.width || '');
    $('offlineHeight').value = String(active.values.height || '');
    $('offlineQty').value = String(active.values.qty || 1);
    const product = cat.find(row => row.product === active.product);
    choice($('offlineGlass'), product?.glassOptions || [], active.values.glass);
    choice($('offlineColour'), product?.colourOptions || [], active.values.colour);
    $('offlineGlassRow').hidden = !(product?.glassOptions.length > 1);
    $('offlineColourRow').hidden = !(product?.colourOptions.length > 1);
    $('offlineRemove').hidden = !active.isNew;
    paintArea();
  }
  select.onchange = () => {
    if (!leaveOkay()) { if (active) select.value = active.lineId; return; }
    render(select.value); syncPosition();
  };
  let scrollTimer;
  window.addEventListener('scroll', () => {
    clearTimeout(scrollTimer); scrollTimer = setTimeout(syncPosition, 100);
  }, {passive:true});
  async function persist(after) {
    if (!opened || pending) return;
    pending = true;
    const copy = JSON.parse(JSON.stringify(opened));
    after(copy);
    copy.dirty = !!(!copy.projectId && copy.offlineDraftId && copy.projectName && copy.lines.length)
      || copy.lines.some(line => line.isNew || JSON.stringify(line.values) !== JSON.stringify(line.base));
    copy.savedAt = Date.now();
    const ok = await writeFor(openedContext, copy, () => !!opened && equal(openedContext,localContext()));
    pending = false;
    if (!ok) {
      say('Could not save on this device. Your prior draft was kept. Check storage or sign in online.');
      return false;
    }
    opened = copy;
    say('Offline draft saved on this device. Saved quotes sync automatically when connected.');
    setTimeout(returnWhenConnected, 0);
    return true;
  }
  form.onsubmit = async event => {
    event.preventDefault();
    if (!active || !form.reportValidity()) return;
    const lineId = active.lineId, newValues = formValues();
    if (!validSize(newValues.width) || !validSize(newValues.height) || !validQty(newValues.qty)) return;
    if (await persist(copy => { copy.lines.find(row => row.lineId === lineId).values = newValues; })) render(lineId);
  };
  $('offlineNameForm').onsubmit = async event => {
    event.preventDefault();
    if (!opened || opened.projectId || pending || !nameInput.reportValidity()) return;
    const name = nameInput.value.trim().replace(/\s+/g, ' ');
    if (name.length < 3 || /^(untitled|new quote|new draft|cutlist project|untitled project)$/i.test(name)) {
      say('Enter a specific project name for this draft.'); return;
    }
    if (active && JSON.stringify(formValues()) !== JSON.stringify(active.values)) {
      say('Keep the current item edits before naming the draft.'); return;
    }
    const activeIndex = active ? opened.lines.indexOf(active) : 0;
    if (await persist(copy => {
      copy.offlineDraftId ||= crypto.randomUUID();
      copy.projectName = name;
      copy.lines = copy.lines.map(row => row.isNew ? row :
        {...row,lineId:'offline-' + crypto.randomUUID(),isNew:true,base:null});
    })) render(opened.lines[activeIndex]?.lineId);
  };
  $('offlineAdd').onclick = async () => {
    if (!opened || opened.lines.length >= 500 || !leaveOkay()) return;
    const product = opened.catalogue.find(row => row.product === productSelect.value);
    if (!product) return;
    const lineId = 'offline-' + crypto.randomUUID();
    const values = {width:1200,height:1200,qty:1,glass:'',colour:''};
    if (await persist(copy => copy.lines.push({
      lineId, product:product.product, system:product.system, sectionSeries:product.sectionSeries,
      label:product.label, isNew:true, base:null, values,
    }))) {render(lineId); syncPosition();}
  };
  $('offlineRemove').onclick = async () => {
    if (!active?.isNew || !leaveOkay()) return;
    const lineId = active.lineId;
    if (await persist(copy => { copy.lines = copy.lines.filter(row => row.lineId !== lineId); })) render();
  };
  (async () => {
    openedContext = localContext();
    opened = await read();
    if (!opened) {
      say('No usable offline draft on this device. Connect, sign in, and open a draft in CutList before going offline.');
      void returnWhenConnected();
      return;
    }
    say(opened.dirty ? 'Your local edits are safe. A saved draft syncs when the connection returns.' : 'This draft was prepared in your last verified workspace.');
    const previousState = history.state || {};
    render(opened.lines[previousState.cutlistOfflineRow]?.lineId || opened.currentLine);
    requestAnimationFrame(() => window.scrollTo(0, Number(previousState.cutlistOfflineY) || 0));
    setTimeout(returnWhenConnected, 1500);
  })();
})();
