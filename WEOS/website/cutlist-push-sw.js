/* CutList notifications and public offline shell. Private data never enters Cache Storage. */
const offlineCache = 'cutlist-public-offline-v3';
const offlineShell = '/static/cutlist-offline-v3.html';
const offlineScript = '/static/cutlist-offline-v3.js';
const feedbackScript = '/static/cutlist-touch-feedback-v2.js';
const publicAssets = new Map([[offlineShell, /text\/html/i], [offlineScript, /(?:java|ecma)script/i],
  [feedbackScript, /(?:java|ecma)script/i]]);
const publicAsset = path => new Request(new URL(path, self.location.origin), {
  credentials: 'omit', redirect: 'error', cache: 'reload',
});
async function preparePublicShell() {
  const responses = await Promise.all([...publicAssets].map(async ([path, mime]) => {
    const req = publicAsset(path);
    const response = await fetch(req);
    const headers = response.headers;
    if (!response.ok || new URL(response.url).origin !== self.location.origin ||
        !mime.test(headers.get('Content-Type') || '') ||
        /private|no-store/i.test(headers.get('Cache-Control') || '') ||
        /cookie|authorization/i.test(headers.get('Vary') || '')) throw new Error('Offline shell is unavailable');
    return [req, response];
  }));
  const cache = await caches.open(offlineCache);
  // Commit the entry page last so it is not advertised before its script is ready.
  for (const [req, response] of responses.reverse()) await cache.put(req, response);
  await cache.delete('/static/cutlist-touch-feedback.js');
}
async function publicShellReady() {
  const cache = await caches.open(offlineCache);
  return !!(await cache.match(offlineShell) && await cache.match(offlineScript) && await cache.match(feedbackScript));
}
self.addEventListener('install', event => {
  // If a release is partial, leave the prior worker (and its working shell) active.
  event.waitUntil(preparePublicShell().then(() => self.skipWaiting()));
});
self.addEventListener('activate', event => {
  event.waitUntil(self.clients.claim());
  // Older working shell/cache is retained if this install was only partial.
});
self.addEventListener('message', event => {
  if (event.data?.type !== 'cutlist-offline-ready' || !event.ports?.length) return;
  event.waitUntil((async () => {
    let ready = await publicShellReady().catch(() => false);
    if (!ready) {
      await preparePublicShell().catch(() => {});
      ready = await publicShellReady().catch(() => false);
    }
    event.ports[0].postMessage({ready});
  })());
});
self.addEventListener('fetch', event => {
  const request = event.request, url = new URL(request.url);
  if (request.method !== 'GET' || url.origin !== self.location.origin) return;
  if (url.pathname === '/' && request.mode === 'navigate') {
    // Network first. An available public fallback also bounds a stuck navigation.
    event.respondWith((async () => {
      const cache = await caches.open(offlineCache);
      const fallback = (await cache.match(offlineScript)) ? await cache.match(offlineShell) : null;
      if (!fallback) return fetch(request);
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 5500);
      try { return await fetch(request,{signal:controller.signal}); }
      catch (_) { return fallback; }
      finally { clearTimeout(timer); }
    })());
    return;
  }
  if (url.search || !publicAssets.has(url.pathname)) return;
  event.respondWith((async () => {
    const cache = await caches.open(offlineCache);
    return await cache.match(url.pathname) || fetch(publicAsset(url.pathname));
  })());
});
const target = '/?notifications=1';
const noticeId = id => typeof id === 'string' && /^[0-9a-f]{32}$/.test(id) ? id : '';
const type = 'cutlist-open-notifications';
async function updateBadge(count) {
  if (!Number.isInteger(count) || count < 0) return;
  try {
    if (!count) await self.navigator.clearAppBadge?.();
    else await self.navigator.setAppBadge?.(count);
  } catch (_) {}
}
function isVendorAppWindow(client) {
  const url = new URL(client.url);
  return url.origin === self.location.origin && url.pathname === '/' && !url.searchParams.has('scan');
}
async function signalUnreadChange() {
  try {
    const windows = await self.clients.matchAll({type:'window', includeUncontrolled:true});
    for (const client of windows.filter(isVendorAppWindow)) {
      // No customer or workspace data in the message. Each tab fetches its
      // own read count with its current session.
      client.postMessage({type:'cutlist-notifications-changed'});
    }
  } catch (_) {}
}
self.addEventListener('push', event => {
  let data = {};
  try { data = event.data?.json() || {}; } catch (_) {}
  if (data.type !== 'new-customer-proposal') return;
  const alerts = {
    approved: ['Quote approved','A customer approved a quote. Open CutList to view the order.','cutlist-approved'],
    'amount-question': ['Order question','A customer asked about an order. Open CutList to reply.','cutlist-order-request'],
    'missing-payment': ['Payment question','A customer reported a missing payment. Open CutList to review it.','cutlist-order-request'],
    test: ['Test notification','Device alerts are working on this device.','cutlist-test'],
  };
  const [title, body, tag] = Object.hasOwn(alerts,data.event) ? alerts[data.event] :
    ['Customer price request','A customer requested a revised amount. Open CutList to review it.','cutlist-proposal'];
  event.waitUntil(Promise.all([
    updateBadge(data.count),
    data.event === 'test' ? Promise.resolve() : signalUnreadChange(),
    self.registration.showNotification('CutList · ' + title, {body, icon:'/static/cutlist-icon-192.png',tag, data:{noticeId:noticeId(data.noticeId)}}),
  ]));
});
self.addEventListener('notificationclick', event => {
  const id = noticeId(event.notification.data?.noticeId);
  const destination = id ? target + '&notice=' + encodeURIComponent(id) : target;
  event.notification.close();
  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({type:'window', includeUncontrolled:true});
    const app = windows.find(isVendorAppWindow);
    if (app) {
      try { await app.focus(); app.postMessage({type, ...(id ? {noticeId:id} : {})}); }
      catch (_) { await self.clients.openWindow(destination); }
    } else {
      await self.clients.openWindow(destination);
    }
  })());
});
