/* CutList notification worker. No fetch handler, caches or offline customer data. */
const target = '/?notifications=1';
const type = 'cutlist-open-notifications';
async function updateBadge(count) {
  if (!Number.isInteger(count) || count < 0) return;
  try {
    if (!count) await self.navigator.clearAppBadge?.();
    else await self.navigator.setAppBadge?.(count);
  } catch (_) {}
}
self.addEventListener('push', event => {
  let data = {};
  try { data = event.data?.json() || {}; } catch (_) {}
  if (data.type !== 'new-customer-proposal') return;
  event.waitUntil(Promise.all([
    updateBadge(data.count),
    self.registration.showNotification('CutList · Customer price request', {
      body: 'A customer requested a revised amount. Open CutList to review it.',
      icon: '/static/cutlist-icon-192.png',
      tag: 'cutlist-proposal',
    }),
  ]));
});
self.addEventListener('notificationclick', event => {
  event.notification.close();
  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({type:'window', includeUncontrolled:true});
    const app = windows.find(window => {
      const url = new URL(window.url); return url.origin === self.location.origin && url.pathname === '/';
    });
    if (app) {
      try { await app.focus(); app.postMessage({type}); }
      catch (_) { await self.clients.openWindow(target); }
    } else {
      await self.clients.openWindow(target);
    }
  })());
});
