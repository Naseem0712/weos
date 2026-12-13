/* Installed CutList: short-lived encrypted cache of picker metadata only.
   Always authoritative: session verification, catalogue writes, full products,
   material/labour prices, customers, jobs, approvals, payments and exports. */
(() => {
  'use strict';
  const ttl = 3 * 60_000, maxEntryBytes = 512 * 1024, localBudget = 350;
  const allowed = new Map([['/api/sections','series'],['/api/finishes','options']]);
  const database = 'cutlist-catalogue-cache-v1', storeName = 'metadata', metaKey = '$scope';
  const utf8 = new TextEncoder(), decoder = new TextDecoder();
  let dbPromise, scope, invalidates = Promise.resolve();
  const bypassKey = 'cutlist.catalogue.refresh';
  const forceFresh = new Set();
  try {
    if (sessionStorage.getItem(bypassKey) === '1') {
      for (const path of allowed.keys()) forceFresh.add(path);
      sessionStorage.removeItem(bypassKey);
    }
  } catch (_) {}

  function bounded(promise) {
    let timer;
    return Promise.race([promise, new Promise(resolve => { timer = setTimeout(() => resolve(null), localBudget); })])
      .finally(() => clearTimeout(timer));
  }
  function installed() {
    return (navigator.standalone === true || window.matchMedia?.('(display-mode: standalone)')?.matches === true)
      && !!window.crypto?.subtle && !!window.indexedDB;
  }
  function db() {
    if (!dbPromise) dbPromise = new Promise((resolve, reject) => {
      const req = indexedDB.open(database, 1);
      req.onupgradeneeded = () => req.result.createObjectStore(storeName);
      req.onsuccess = () => {
        const handle = req.result;
        handle.onversionchange = () => { handle.close(); dbPromise = undefined; };
        resolve(handle);
      };
      req.onerror = req.onblocked = () => reject(req.error || new Error('Catalogue storage unavailable'));
    }).catch(error => { dbPromise = undefined; throw error; });
    return dbPromise;
  }
  async function transact(mode, operation) {
    const handle = await db();
    return new Promise((resolve, reject) => {
      const tx = handle.transaction(storeName, mode), store = tx.objectStore(storeName);
      let value;
      tx.oncomplete = () => resolve(value);
      tx.onabort = tx.onerror = () => reject(tx.error || new Error('Catalogue storage unavailable'));
      try { operation(store, result => { value = result; }); }
      catch (error) { reject(error); try { tx.abort(); } catch (_) {} }
    });
  }
  function randomEpoch() {
    return [...crypto.getRandomValues(new Uint8Array(12))].map(x => x.toString(16).padStart(2,'0')).join('');
  }
  async function keys(workspace, token) {
    const context = utf8.encode(JSON.stringify(['cutlist-catalogue-v1',location.origin,workspace]));
    const material = await crypto.subtle.importKey('raw', utf8.encode(token), 'HKDF', false, ['deriveKey','deriveBits']);
    const params = info => ({name:'HKDF',hash:'SHA-256',salt:context,info:utf8.encode(info)});
    const [key, rawId] = await Promise.all([
      crypto.subtle.deriveKey(params('encrypt'),material,{name:'AES-GCM',length:256},false,['encrypt','decrypt']),
      crypto.subtle.deriveBits(params('scope'),material,128),
    ]);
    return {key, id:[...new Uint8Array(rawId)].map(x => x.toString(16).padStart(2,'0')).join('')};
  }
  function active(workspace, token) {
    if (!installed() || !workspace || !token) return null;
    if (scope?.workspace === workspace && scope.token === token) return scope;
    if (scope) scope.generation++;
    const current = {workspace, token, generation:0, writers:0, inflight:new Map()};
    scope = current;
    current.ready = keys(workspace, token).then(async ids => {
      await invalidates;
      if (scope !== current) return null;
      return transact('readwrite', (store, done) => {
        const req = store.get(metaKey);
        req.onsuccess = () => {
          if (scope !== current) return;
          if (req.result?.id !== ids.id) {
            store.clear();
            store.put({id:ids.id,epoch:randomEpoch()}, metaKey);
          }
          done(ids);
        };
      });
    }).catch(() => null);
    return current;
  }
  function clear() {
    if (!installed()) return Promise.resolve();
    if (scope) scope.generation++;
    scope = undefined;
    invalidates = invalidates.then(() => transact('readwrite', store => store.clear())).catch(() => {});
    return bounded(invalidates);
  }
  function refresh() {
    if (installed()) {
      try { sessionStorage.setItem(bypassKey,'1'); } catch (_) {}
    }
    return clear();
  }
  function invalidate(current) {
    if (!current || current !== scope) return Promise.resolve();
    current.generation++;
    current.inflight.clear();
    return bounded(current.ready.then(ids => ids && transact('readwrite', (store) => {
      const req = store.get(metaKey);
      req.onsuccess = () => {
        if (scope !== current || req.result?.id !== ids.id) return;
        store.clear();
        store.put({id:ids.id,epoch:randomEpoch()},metaKey);
      };
    })).catch(() => {}));
  }
  function snapshot(ids, path) {
    return transact('readonly', (store, done) => {
      const meta = store.get(metaKey), req = store.get(path);
      req.onsuccess = () => {
        if (meta.result?.id === ids.id) done({epoch:meta.result.epoch,row:req.result});
      };
    }).catch(() => null);
  }
  function aad(ids, path, expiresAt, epoch) {
    return utf8.encode(JSON.stringify([ids.id,path,expiresAt,epoch]));
  }
  function acceptable(data, path) {
    return !!data && typeof data === 'object' && Array.isArray(data[allowed.get(path)]);
  }
  async function read(workspace, token, path, url, opts, network) {
    if (!allowed.has(path) || !installed() || !workspace || !token || !navigator.onLine ||
        opts.signal || opts.headers || opts.body || opts.skipWorkspaceAuth ||
        (opts.method && opts.method.toUpperCase() !== 'GET') ||
        (opts.cache && opts.cache !== 'default') ||
        (opts.credentials && opts.credentials !== 'same-origin')) return network();
    const target = new URL(url, location.href);
    if (target.origin !== location.origin || target.pathname !== path || target.search || target.hash) return network();
    const current = active(workspace, token);
    if (!current || current.writers) return network();
    const duplicate = current.inflight.get(path);
    if (duplicate) return JSON.parse(JSON.stringify(await duplicate));
    const generation = current.generation;
    const same = () => scope === current && generation === current.generation && !current.writers;
    const work = (async () => {
      const ids = await bounded(current.ready);
      const entry = ids && same() ? await bounded(snapshot(ids,path)) : null;
      const row = entry?.row;
      const now = Date.now();
      if (row && !forceFresh.has(path) && same() && row.epoch === entry.epoch && now < row.expiresAt && row.expiresAt - now <= ttl) {
        try {
          const cleartext = await bounded(crypto.subtle.decrypt({name:'AES-GCM',iv:row.iv,
            additionalData:aad(ids,path,row.expiresAt,row.epoch)},ids.key,row.data));
          const value = cleartext && JSON.parse(decoder.decode(cleartext));
          if (same() && Date.now() < row.expiresAt && acceptable(value,path)) return value;
        } catch (_) {}
      }
      const fresh = await network();
      if (same() && acceptable(fresh,path)) forceFresh.delete(path);
      if (ids && entry && same() && acceptable(fresh,path)) {
        // Persistence is opportunistic. Never delay the current network result.
        void (async () => {
          const bytes = utf8.encode(JSON.stringify(fresh));
          if (bytes.length > maxEntryBytes) return;
          const expiresAt=Date.now()+ttl, epoch=entry.epoch;
          const iv=crypto.getRandomValues(new Uint8Array(12));
          const data=await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:aad(ids,path,expiresAt,epoch)},ids.key,bytes);
          if (!same()) return;
          await transact('readwrite',(store) => {
            const req=store.get(metaKey);
            req.onsuccess=() => {
              if (same() && req.result?.id === ids.id && req.result.epoch === epoch) store.put({epoch,iv,data,expiresAt},path);
            };
          });
        })().catch(() => {});
      }
      return fresh;
    })();
    current.inflight.set(path,work);
    try { return await work; }
    finally { if (current.inflight.get(path) === work) current.inflight.delete(path); }
  }
  function beginWrite(workspace,token,path,opts) {
    const method=String(opts.method || 'GET').toUpperCase();
    if (!['POST','PUT','PATCH','DELETE'].includes(method) ||
        !/^\/api\/(?:admin\/products|sections|finishes|glass\/sync-products)(?:[/?]|$)/.test(path)) return () => Promise.resolve();
    const current=active(workspace,token);
    if (!current) return () => Promise.resolve();
    current.writers++;
    void invalidate(current);
    return async () => {
      await invalidate(current);
      current.writers=Math.max(0,current.writers-1);
    };
  }
  window.CutListCatalogueCache = {read,beginWrite,clear,refresh,scope:(workspace,token) => { void active(workspace,token); }};
})();
